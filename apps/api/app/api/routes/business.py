"""Operations, Finance, Projects (time and reports) and Support."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_active_user
from app.api.routes.autopilot import Enqueue, get_autopilot_enqueue
from app.api.routes.kiko import call
from app.api.serialize import row, rows
from app.autonomy.common import actor_for
from app.business.finance import FinanceService
from app.business.operations import OperationsService
from app.business.projects import ProjectsService
from app.business.support import SupportService
from app.db.session import get_db
from app.models.user import User

router = APIRouter(tags=["business"])
DB = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_active_user)]
Queue = Annotated[Enqueue, Depends(get_autopilot_enqueue)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- operations -------------------------------------------------------------------------


class MonitorInput(_In):
    name: str = Field(min_length=2, max_length=120)
    kind: Literal["http", "ssl", "domain", "backup", "nodera"]
    target: str = Field(min_length=3, max_length=1024)
    interval_minutes: int = Field(default=15, ge=5, le=1440)
    warn_days: int = Field(default=21, ge=1, le=120)
    expires_on: date | None = None
    enabled: bool = True


class MonitorUpdate(_In):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    interval_minutes: int | None = Field(default=None, ge=5, le=1440)
    warn_days: int | None = Field(default=None, ge=1, le=120)
    expires_on: date | None = None
    enabled: bool | None = None


@router.get("/ops/overview")
def ops_overview(db: DB, user: CurrentUser):
    service = OperationsService(db)
    actor = call(lambda: actor_for(db, user))
    return {
        "monitors": rows(service.list_monitors(actor)),
        "incidents": rows(service.incidents(actor)),
        "can_manage": actor.manages,
    }


@router.post("/ops/monitors", status_code=status.HTTP_201_CREATED)
def create_monitor(value: MonitorInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: OperationsService(db).create_monitor(actor, value.model_dump())))


@router.patch("/ops/monitors/{monitor_id}")
def update_monitor(monitor_id: UUID, value: MonitorUpdate, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(
        call(
            lambda: OperationsService(db).update_monitor(
                actor, monitor_id, value.model_dump(exclude_unset=True)
            )
        )
    )


@router.delete("/ops/monitors/{monitor_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_monitor(monitor_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    call(lambda: OperationsService(db).delete_monitor(actor, monitor_id))


@router.post("/ops/monitors/{monitor_id}/check")
def check_monitor(monitor_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: OperationsService(db).check_now(actor, monitor_id)))


@router.get("/ops/monitors/{monitor_id}/checks")
def monitor_checks(monitor_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return rows(call(lambda: OperationsService(db).checks(actor, monitor_id)))


@router.get("/ops/incidents")
def incidents(db: DB, user: CurrentUser, include_resolved: bool = False):
    actor = call(lambda: actor_for(db, user))
    return rows(OperationsService(db).incidents(actor, include_resolved))


# --- finance ----------------------------------------------------------------------------


class InvoiceInput(_In):
    client_id: UUID
    description: str = Field(default="", max_length=2_000)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    tax_rate: Decimal = Field(default=Decimal(23), ge=0, le=100)
    due_on: date | None = None
    provider: Literal["manual", "simulation", "invoicexpress", "moloni", "vendus"] = "manual"


class InvoiceUpdate(_In):
    description: str | None = Field(default=None, max_length=2_000)
    amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100)
    due_on: date | None = None
    provider: Literal["manual", "simulation", "invoicexpress", "moloni", "vendus"] | None = None


class FromProposal(_In):
    proposal_id: UUID
    due_days: int = Field(default=30, ge=0, le=180)


class PaidInput(_In):
    paid_on: date | None = None


class ExpenseInput(_In):
    description: str = Field(min_length=2, max_length=255)
    category: str = Field(default="geral", max_length=64)
    supplier: str = Field(default="", max_length=160)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    spent_on: date
    recurrence: Literal["none", "monthly", "yearly"] = "none"


@router.get("/finance/overview")
def finance_overview(db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return FinanceService(db).overview(actor) | {"can_manage": actor.manages}


@router.get("/finance/invoices")
def list_invoices(db: DB, user: CurrentUser, state: str | None = None):
    actor = call(lambda: actor_for(db, user))
    return rows(FinanceService(db).list_invoices(actor, state))


@router.post("/finance/invoices", status_code=status.HTTP_201_CREATED)
def create_invoice(value: InvoiceInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: FinanceService(db).create_invoice(actor, value.model_dump())))


@router.post("/finance/invoices/from-proposal", status_code=status.HTTP_201_CREATED)
def invoice_from_proposal(value: FromProposal, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(
        call(lambda: FinanceService(db).from_proposal(actor, value.proposal_id, value.due_days))
    )


@router.patch("/finance/invoices/{invoice_id}")
def update_invoice(invoice_id: UUID, value: InvoiceUpdate, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(
        call(
            lambda: FinanceService(db).update_invoice(
                actor, invoice_id, value.model_dump(exclude_unset=True)
            )
        )
    )


@router.post("/finance/invoices/{invoice_id}/issue")
def issue_invoice(invoice_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: FinanceService(db).issue(actor, invoice_id)))


@router.post("/finance/invoices/{invoice_id}/paid")
def invoice_paid(invoice_id: UUID, value: PaidInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: FinanceService(db).mark_paid(actor, invoice_id, value.paid_on)))


@router.post("/finance/invoices/{invoice_id}/cancel")
def cancel_invoice(invoice_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: FinanceService(db).cancel(actor, invoice_id)))


@router.get("/finance/expenses")
def list_expenses(db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return rows(FinanceService(db).list_expenses(actor))


@router.post("/finance/expenses", status_code=status.HTTP_201_CREATED)
def add_expense(value: ExpenseInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: FinanceService(db).add_expense(actor, value.model_dump())))


@router.delete("/finance/expenses/{expense_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_expense(expense_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    call(lambda: FinanceService(db).delete_expense(actor, expense_id))


# --- projects: time and reports -----------------------------------------------------------


class TimeInput(_In):
    minutes: int = Field(ge=5, le=24 * 60)
    spent_on: date
    description: str = Field(default="", max_length=500)
    billable: bool = True


@router.get("/project-work/{project_id}")
def project_work(project_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    service = ProjectsService(db)
    summary = call(lambda: service.summary(actor, project_id))
    return {
        "summary": summary,
        "time_entries": rows(service.time_entries(actor, project_id)),
        "reports": rows(service.reports(actor, project_id)),
    }


@router.post("/project-work/{project_id}/time", status_code=status.HTTP_201_CREATED)
def add_time(project_id: UUID, value: TimeInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: ProjectsService(db).add_time(actor, project_id, value.model_dump())))


@router.delete("/project-work/time/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_time(entry_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    call(lambda: ProjectsService(db).delete_time(actor, entry_id))


@router.post("/project-work/{project_id}/reports", status_code=status.HTTP_201_CREATED)
def project_report(project_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: ProjectsService(db).generate_report(actor, project_id)))


@router.post("/project-work/{project_id}/reports/ai", status_code=status.HTTP_202_ACCEPTED)
def project_ai_report(project_id: UUID, db: DB, user: CurrentUser, enqueue: Queue):
    actor = call(lambda: actor_for(db, user))
    job = call(lambda: ProjectsService(db).start_ai_report(actor, project_id))
    enqueue(str(job.id))
    return {"job_id": str(job.id)}


# --- support ------------------------------------------------------------------------------


class TicketInput(_In):
    subject: str = Field(min_length=3, max_length=500)
    body: str = Field(min_length=1, max_length=20_000)
    priority: Literal["urgent", "high", "normal", "low"] = "normal"
    requester: str = Field(default="", max_length=320)
    client_id: UUID | None = None
    channel: Literal["manual", "phone", "web", "email"] = "manual"


class TicketUpdate(_In):
    status: Literal["new", "open", "waiting", "resolved", "closed"] | None = None
    priority: Literal["urgent", "high", "normal", "low"] | None = None
    client_id: UUID | None = None
    assignee_user_id: UUID | None = None


class ReplyInput(_In):
    body: str = Field(min_length=1, max_length=20_000)
    internal: bool = False


class FromEmail(_In):
    triage_id: UUID


@router.get("/support/tickets")
def list_tickets(db: DB, user: CurrentUser, state: str | None = "active"):
    actor = call(lambda: actor_for(db, user))
    service = SupportService(db)
    return {"tickets": rows(service.list_tickets(actor, state)), "stats": service.stats(actor)}


@router.post("/support/tickets", status_code=status.HTTP_201_CREATED)
def create_ticket(value: TicketInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: SupportService(db).create(actor, value.model_dump())))


@router.post("/support/tickets/from-email", status_code=status.HTTP_201_CREATED)
def ticket_from_email(value: FromEmail, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: SupportService(db).from_email(actor, value.triage_id)))


@router.get("/support/tickets/{ticket_id}")
def get_ticket(ticket_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    service = SupportService(db)
    ticket = call(lambda: service.ticket(actor, ticket_id))
    return row(ticket, extra={"messages": rows(service.messages(ticket.id))})


@router.patch("/support/tickets/{ticket_id}")
def update_ticket(ticket_id: UUID, value: TicketUpdate, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(
        call(
            lambda: SupportService(db).update(
                actor, ticket_id, value.model_dump(exclude_unset=True)
            )
        )
    )


@router.post("/support/tickets/{ticket_id}/replies", status_code=status.HTTP_201_CREATED)
def reply_ticket(ticket_id: UUID, value: ReplyInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: SupportService(db).reply(actor, ticket_id, value.body, value.internal)))


@router.post("/support/tickets/{ticket_id}/suggest", status_code=status.HTTP_202_ACCEPTED)
def suggest_reply(ticket_id: UUID, db: DB, user: CurrentUser, enqueue: Queue):
    actor = call(lambda: actor_for(db, user))
    job = call(lambda: SupportService(db).start_suggestion(actor, ticket_id))
    enqueue(str(job.id))
    return {"job_id": str(job.id)}
