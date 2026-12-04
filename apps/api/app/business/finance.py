"""Finance agent: invoices (from accepted proposals), collections, expenses and a cash forecast.
It prepares and records; it never moves money. Issuing through a Portuguese invoicing
provider (InvoiceXpress, Moloni, Vendus) goes through `app.connectors.invoicing`."""

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.autonomy.common import (
    Actor,
    AutopilotConflict,
    AutopilotNotFound,
    require_editor,
    require_manager,
)
from app.core.time import utc_now
from app.models.business import Expense, Invoice
from app.models.client_management import CrmClient
from app.models.productivity import CrmProposal
from app.workspaces.security_service import record_audit

CENT = Decimal("0.01")


def _monthly(expense: Expense) -> Decimal:
    if expense.recurrence == "monthly":
        return expense.amount
    if expense.recurrence == "yearly":
        return (expense.amount / 12).quantize(CENT)
    return Decimal(0)


class FinanceService:
    def __init__(self, session: Session) -> None:
        self.session = session

    # --- invoices ----------------------------------------------------------------------

    def list_invoices(self, actor: Actor, status: str | None = None) -> list[Invoice]:
        query = select(Invoice).where(Invoice.workspace_id == actor.workspace_id)
        if status == "overdue":
            query = query.where(Invoice.status == "issued", Invoice.due_on < date.today())
        elif status:
            query = query.where(Invoice.status == status)
        return list(self.session.scalars(query.order_by(Invoice.created_at.desc()).limit(300)))

    def invoice(self, actor: Actor, invoice_id: UUID) -> Invoice:
        item = self.session.scalar(
            select(Invoice).where(
                Invoice.id == invoice_id, Invoice.workspace_id == actor.workspace_id
            )
        )
        if item is None:
            raise AutopilotNotFound("Invoice was not found")
        return item

    def _next_number(self, workspace_id: UUID) -> str:
        year = date.today().year
        count = self.session.scalar(
            select(func.count(Invoice.id)).where(
                Invoice.workspace_id == workspace_id, Invoice.number.like(f"KIKO-{year}/%")
            )
        )
        return f"KIKO-{year}/{int(count or 0) + 1:04d}"

    def create_invoice(self, actor: Actor, values: dict[str, object]) -> Invoice:
        require_editor(actor)
        client = self.session.scalar(
            select(CrmClient).where(
                CrmClient.id == values["client_id"], CrmClient.workspace_id == actor.workspace_id
            )
        )
        if client is None:
            raise AutopilotNotFound("Client was not found")
        item = Invoice(
            workspace_id=actor.workspace_id,
            number=self._next_number(actor.workspace_id),
            created_by_user_id=actor.user_id,
            **values,
        )
        self.session.add(item)
        self.session.commit()
        return item

    def from_proposal(self, actor: Actor, proposal_id: UUID, due_days: int = 30) -> Invoice:
        require_editor(actor)
        proposal = self.session.scalar(
            select(CrmProposal).where(
                CrmProposal.id == proposal_id, CrmProposal.workspace_id == actor.workspace_id
            )
        )
        if proposal is None:
            raise AutopilotNotFound("Proposal was not found")
        if proposal.status != "accepted":
            raise AutopilotConflict("Only accepted proposals can be invoiced")
        existing = self.session.scalar(select(Invoice).where(Invoice.proposal_id == proposal.id))
        if existing is not None:
            return existing
        return self.create_invoice(
            actor,
            {
                "client_id": proposal.client_id,
                "proposal_id": proposal.id,
                "description": f"{proposal.title} ({proposal.reference or 'proposta'})",
                "amount": proposal.amount,
                "currency": proposal.currency,
                "due_on": date.today() + timedelta(days=due_days),
            },
        )

    def update_invoice(self, actor: Actor, invoice_id: UUID, values: dict[str, object]) -> Invoice:
        require_editor(actor)
        item = self.invoice(actor, invoice_id)
        if item.status != "draft":
            raise AutopilotConflict("Only drafts can be changed")
        for key, value in values.items():
            setattr(item, key, value)
        self.session.commit()
        return item

    def issue(self, actor: Actor, invoice_id: UUID) -> Invoice:
        """Manager-only and audited: an issued invoice is a fiscal document."""
        require_manager(actor)
        item = self.invoice(actor, invoice_id)
        if item.status != "draft":
            raise AutopilotConflict("Only drafts can be issued")
        from app.connectors.invoicing import issue_invoice  # noqa: PLC0415

        issue_invoice(self.session, item)
        item.status = "issued"
        item.issued_on = date.today()
        if item.due_on is None:
            item.due_on = date.today() + timedelta(days=30)
        record_audit(
            self.session,
            actor.user_id,
            "invoice_issued",
            "invoice",
            item.id,
            {
                "workspace_id": str(actor.workspace_id),
                "invoice_id": str(item.id),
                "number": item.number,
                "provider": item.provider,
            },
        )
        from app.ecosystem.events import emit  # noqa: PLC0415

        emit(
            self.session,
            actor.workspace_id,
            "invoice.issued",
            f"Fatura {item.number} emitida ({item.amount} {item.currency})",
            {
                "invoice_id": str(item.id),
                "number": item.number,
                "amount": str(item.amount),
                "client_id": str(item.client_id),
            },
        )
        self.session.commit()
        return item

    def mark_paid(self, actor: Actor, invoice_id: UUID, paid_on: date | None) -> Invoice:
        require_manager(actor)
        item = self.invoice(actor, invoice_id)
        if item.status != "issued":
            raise AutopilotConflict("Only issued invoices can be marked as paid")
        item.status = "paid"
        item.paid_on = paid_on or date.today()
        record_audit(
            self.session,
            actor.user_id,
            "invoice_paid",
            "invoice",
            item.id,
            {
                "workspace_id": str(actor.workspace_id),
                "invoice_id": str(item.id),
                "number": item.number,
            },
        )
        from app.ecosystem.events import emit  # noqa: PLC0415

        emit(
            self.session,
            actor.workspace_id,
            "invoice.paid",
            f"Fatura {item.number} paga",
            {
                "invoice_id": str(item.id),
                "number": item.number,
                "amount": str(item.amount),
                "client_id": str(item.client_id),
            },
        )
        self.session.commit()
        return item

    def cancel(self, actor: Actor, invoice_id: UUID) -> Invoice:
        require_manager(actor)
        item = self.invoice(actor, invoice_id)
        if item.status == "paid":
            raise AutopilotConflict("Paid invoices cannot be cancelled here")
        item.status = "cancelled"
        record_audit(
            self.session,
            actor.user_id,
            "invoice_cancelled",
            "invoice",
            item.id,
            {
                "workspace_id": str(actor.workspace_id),
                "invoice_id": str(item.id),
                "number": item.number,
            },
        )
        self.session.commit()
        return item

    # --- expenses ----------------------------------------------------------------------

    def list_expenses(self, actor: Actor) -> list[Expense]:
        return list(
            self.session.scalars(
                select(Expense)
                .where(Expense.workspace_id == actor.workspace_id)
                .order_by(Expense.spent_on.desc())
                .limit(500)
            )
        )

    def add_expense(self, actor: Actor, values: dict[str, object]) -> Expense:
        require_editor(actor)
        item = Expense(workspace_id=actor.workspace_id, **values)
        self.session.add(item)
        self.session.commit()
        return item

    def delete_expense(self, actor: Actor, expense_id: UUID) -> None:
        require_editor(actor)
        item = self.session.scalar(
            select(Expense).where(
                Expense.id == expense_id, Expense.workspace_id == actor.workspace_id
            )
        )
        if item is None:
            raise AutopilotNotFound("Expense was not found")
        self.session.delete(item)
        self.session.commit()

    # --- overview and forecast ---------------------------------------------------------

    def overview(self, actor: Actor, horizon_days: int = 90) -> dict[str, object]:
        today = date.today()
        month_start = today.replace(day=1)
        invoices = self.session.scalars(
            select(Invoice).where(
                Invoice.workspace_id == actor.workspace_id, Invoice.status.in_(("issued", "paid"))
            )
        ).all()
        expenses = self.session.scalars(
            select(Expense).where(Expense.workspace_id == actor.workspace_id)
        ).all()
        receivable = [i for i in invoices if i.status == "issued"]
        overdue = [i for i in receivable if i.due_on and i.due_on < today]
        paid_month = sum(
            (
                i.amount
                for i in invoices
                if i.status == "paid" and i.paid_on and i.paid_on >= month_start
            ),
            Decimal(0),
        )
        spent_month = sum((e.amount for e in expenses if e.spent_on >= month_start), Decimal(0))
        monthly_fixed = sum((_monthly(e) for e in expenses), Decimal(0))
        weeks: list[dict[str, object]] = []
        balance = Decimal(0)
        for week in range(horizon_days // 7):
            start = today + timedelta(days=7 * week)
            end = start + timedelta(days=7)
            incoming = sum(
                (
                    i.amount
                    for i in receivable
                    if i.due_on and (start <= i.due_on < end or (week == 0 and i.due_on < start))
                ),
                Decimal(0),
            )
            outgoing = (monthly_fixed * 12 / 52).quantize(CENT)
            balance += incoming - outgoing
            weeks.append(
                {
                    "week_start": start.isoformat(),
                    "incoming": float(incoming),
                    "outgoing": float(outgoing),
                    "cumulative": float(balance),
                }
            )
        return {
            "receivable": float(sum((i.amount for i in receivable), Decimal(0))),
            "receivable_count": len(receivable),
            "overdue": float(sum((i.amount for i in overdue), Decimal(0))),
            "overdue_count": len(overdue),
            "paid_this_month": float(paid_month),
            "spent_this_month": float(spent_month),
            "monthly_fixed_costs": float(monthly_fixed),
            "drafts": sum(
                1
                for _ in self.session.scalars(
                    select(Invoice.id).where(
                        Invoice.workspace_id == actor.workspace_id, Invoice.status == "draft"
                    )
                )
            ),
            "forecast": weeks,
            "generated_at": utc_now().isoformat(),
        }
