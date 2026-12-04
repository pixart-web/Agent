"""Agency mode: monthly (or any period) client reports with the client's or Pixart's branding —
projects, hours, invoices, support and meetings for one client. Rendered as a self-contained
HTML page that the desktop app prints to PDF. Built from records only (no AI), so every number
can be traced back."""

from datetime import date
from decimal import Decimal
from html import escape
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
from app.models.business import Invoice, SupportTicket, TimeEntry
from app.models.client_management import CrmClient
from app.models.connectors import Meeting
from app.models.crm import CrmOrganization
from app.models.ecosystem import AgencyReport, ClientBranding
from app.models.project import Project

COLOR = r"^#[0-9a-fA-F]{6}$"
PROJECT_STATUS = {
    "planned": "Planeado",
    "active": "Em curso",
    "blocked": "Bloqueado",
    "completed": "Concluído",
    "cancelled": "Cancelado",
}


def _euros(value: Decimal) -> str:
    return f"{value:,.2f} €".replace(",", " ").replace(".", ",")


class AgencyService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _client(self, actor: Actor, client_id: UUID) -> tuple[CrmClient, str]:
        row = self.session.execute(
            select(CrmClient, CrmOrganization.name)
            .join(CrmOrganization, CrmOrganization.id == CrmClient.organization_id)
            .where(CrmClient.id == client_id, CrmClient.workspace_id == actor.workspace_id)
        ).first()
        if row is None:
            raise AutopilotNotFound("Client was not found")
        return row[0], row[1]

    # --- branding -----------------------------------------------------------------------

    def brandings(self, actor: Actor) -> list[ClientBranding]:
        return list(
            self.session.scalars(
                select(ClientBranding).where(ClientBranding.workspace_id == actor.workspace_id)
            )
        )

    def branding_for(self, workspace_id: UUID, client_id: UUID | None) -> ClientBranding | None:
        specific = None
        if client_id:
            specific = self.session.scalar(
                select(ClientBranding).where(
                    ClientBranding.workspace_id == workspace_id,
                    ClientBranding.client_id == client_id,
                )
            )
        return specific or self.session.scalar(
            select(ClientBranding).where(
                ClientBranding.workspace_id == workspace_id, ClientBranding.client_id.is_(None)
            )
        )

    def save_branding(
        self, actor: Actor, client_id: UUID | None, values: dict[str, object]
    ) -> ClientBranding:
        require_manager(actor)
        if client_id:
            self._client(actor, client_id)
        logo = str(values.get("logo_url") or "")
        if logo and not logo.startswith(("https://", "data:image/")):
            raise AutopilotConflict("The logo must be an https address or an embedded image")
        item = self.session.scalar(
            select(ClientBranding).where(
                ClientBranding.workspace_id == actor.workspace_id,
                ClientBranding.client_id == client_id
                if client_id
                else ClientBranding.client_id.is_(None),
            )
        )
        if item is None:
            item = ClientBranding(
                workspace_id=actor.workspace_id, client_id=client_id, display_name=""
            )
            self.session.add(item)
        for key, value in values.items():
            setattr(item, key, value)
        self.session.commit()
        return item

    # --- reports ------------------------------------------------------------------------

    def facts(self, actor: Actor, client_id: UUID, start: date, end: date) -> dict[str, object]:
        _, name = self._client(actor, client_id)
        projects = self.session.scalars(
            select(Project).where(
                Project.workspace_id == actor.workspace_id, Project.client_id == client_id
            )
        ).all()
        project_ids = [p.id for p in projects]
        minutes = (
            dict(
                self.session.execute(
                    select(TimeEntry.project_id, func.coalesce(func.sum(TimeEntry.minutes), 0))
                    .where(
                        TimeEntry.project_id.in_(project_ids),
                        TimeEntry.spent_on.between(start, end),
                    )
                    .group_by(TimeEntry.project_id)
                ).all()
            )
            if project_ids
            else {}
        )
        invoices = self.session.scalars(
            select(Invoice).where(
                Invoice.workspace_id == actor.workspace_id,
                Invoice.client_id == client_id,
                Invoice.status.in_(("issued", "paid")),
                Invoice.issued_on.between(start, end),
            )
        ).all()
        tickets = self.session.scalars(
            select(SupportTicket).where(
                SupportTicket.workspace_id == actor.workspace_id,
                SupportTicket.client_id == client_id,
                func.date(SupportTicket.created_at).between(start, end),
            )
        ).all()
        meetings = self.session.scalars(
            select(Meeting).where(
                Meeting.workspace_id == actor.workspace_id,
                Meeting.client_id == client_id,
                Meeting.status == "completed",
                func.date(Meeting.created_at).between(start, end),
            )
        ).all()
        return {
            "client": name,
            "period": [start.isoformat(), end.isoformat()],
            "projects": [
                {
                    "name": p.name,
                    "status": PROJECT_STATUS.get(p.status, p.status),
                    "hours": round(int(minutes.get(p.id, 0)) / 60, 1),
                    "due_on": p.due_on.isoformat() if p.due_on else None,
                }
                for p in projects
            ],
            "hours_total": round(sum(int(v) for v in minutes.values()) / 60, 1),
            "invoices": [
                {
                    "number": i.number,
                    "amount": str(i.amount),
                    "status": i.status,
                    "issued_on": i.issued_on.isoformat() if i.issued_on else None,
                }
                for i in invoices
            ],
            "invoiced_total": str(sum((i.amount for i in invoices), Decimal(0))),
            "tickets_opened": len(tickets),
            "tickets_resolved": sum(1 for t in tickets if t.status in ("resolved", "closed")),
            "meetings": [{"title": m.title, "summary": m.summary[:600]} for m in meetings],
        }

    def render(
        self, facts: dict[str, object], branding: ClientBranding | None, title: str, notes: str = ""
    ) -> str:
        primary = branding.primary_color if branding else "#111827"
        accent = branding.accent_color if branding else "#2563eb"
        agency = escape(branding.display_name) if branding and branding.display_name else "Pixart"
        logo = (
            f'<img src="{escape(branding.logo_url)}" alt="{agency}" style="max-height:48px">'
            if branding and branding.logo_url
            else f"<strong>{agency}</strong>"
        )
        start, end = facts["period"]  # type: ignore[misc]
        rows = (
            "".join(
                f"<tr><td>{escape(p['name'])}</td><td>{escape(p['status'])}</td><td class=n>{p['hours']}</td>"
                f"<td>{escape(p['due_on'] or '—')}</td></tr>"
                for p in facts["projects"]  # type: ignore[union-attr]
            )
            or "<tr><td colspan=4>Sem projetos registados.</td></tr>"
        )
        invoices = (
            "".join(
                f"<tr><td>{escape(i['number'])}</td><td>{escape(i['issued_on'] or '')}</td>"
                f"<td>{'Paga' if i['status'] == 'paid' else 'Emitida'}</td><td class=n>{_euros(Decimal(i['amount']))}</td></tr>"
                for i in facts["invoices"]  # type: ignore[union-attr]
            )
            or "<tr><td colspan=4>Sem faturas no período.</td></tr>"
        )
        meetings = (
            "".join(
                f"<li><strong>{escape(m['title'])}</strong> — {escape(m['summary'])}</li>"
                for m in facts["meetings"]  # type: ignore[union-attr]
            )
            or "<li>Sem reuniões registadas.</li>"
        )
        footer = (
            escape(branding.footer)
            if branding and branding.footer
            else f"Relatório preparado por {agency}."
        )
        return f"""<!DOCTYPE html><html lang="pt-PT"><head><meta charset="utf-8"><title>{escape(title)}</title>
<style>
body{{font:15px/1.5 system-ui,-apple-system,sans-serif;color:#1f2937;margin:0;padding:40px;max-width:900px}}
header{{display:flex;justify-content:space-between;align-items:center;border-bottom:3px solid {accent};padding-bottom:16px}}
h1{{color:{primary};font-size:26px;margin:24px 0 4px}} h2{{color:{primary};font-size:18px;margin-top:32px}}
.kpis{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-top:20px}}
.kpi{{border:1px solid #e5e7eb;border-radius:8px;padding:12px}} .kpi b{{display:block;font-size:22px;color:{accent}}}
table{{width:100%;border-collapse:collapse}} th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid #e5e7eb}}
th{{color:#6b7280;font-weight:600;font-size:13px}} .n{{text-align:right;font-variant-numeric:tabular-nums}}
footer{{margin-top:40px;color:#6b7280;font-size:13px;border-top:1px solid #e5e7eb;padding-top:12px}}
@media print{{body{{padding:0}}}}
</style></head><body>
<header>{logo}<span>{escape(start)} a {escape(end)}</span></header>
<h1>{escape(title)}</h1><p>Cliente: <strong>{escape(str(facts["client"]))}</strong></p>
<div class="kpis"><div class="kpi"><b>{facts["hours_total"]}</b>horas de trabalho</div>
<div class="kpi"><b>{len(facts["projects"])}</b>projetos</div>
<div class="kpi"><b>{_euros(Decimal(str(facts["invoiced_total"])))}</b>faturado</div>
<div class="kpi"><b>{facts["tickets_resolved"]}/{facts["tickets_opened"]}</b>pedidos resolvidos</div></div>
{f"<h2>Notas</h2><p>{escape(notes)}</p>" if notes else ""}
<h2>Projetos</h2><table><tr><th>Projeto</th><th>Estado</th><th class=n>Horas</th><th>Prazo</th></tr>{rows}</table>
<h2>Faturação</h2><table><tr><th>Número</th><th>Data</th><th>Estado</th><th class=n>Valor (s/ IVA)</th></tr>{invoices}</table>
<h2>Reuniões</h2><ul>{meetings}</ul>
<footer>{footer}</footer></body></html>"""

    def create_report(
        self, actor: Actor, client_id: UUID, start: date, end: date, notes: str = ""
    ) -> AgencyReport:
        require_editor(actor)
        if end < start or (end - start).days > 366:
            raise AutopilotConflict("Choose a period of up to one year")
        facts = self.facts(actor, client_id, start, end)
        title = f"Relatório {facts['client']} — {start.strftime('%m/%Y') if start.month == end.month else f'{start:%d/%m/%Y} a {end:%d/%m/%Y}'}"
        report = AgencyReport(
            workspace_id=actor.workspace_id,
            client_id=client_id,
            title=title[:255],
            period_start=start,
            period_end=end,
            facts=facts,
            html=self.render(facts, self.branding_for(actor.workspace_id, client_id), title, notes),
            created_by_user_id=actor.user_id,
        )
        self.session.add(report)
        self.session.commit()
        return report

    def reports(self, actor: Actor, client_id: UUID | None = None) -> list[AgencyReport]:
        query = select(AgencyReport).where(AgencyReport.workspace_id == actor.workspace_id)
        if client_id:
            query = query.where(AgencyReport.client_id == client_id)
        return list(self.session.scalars(query.order_by(AgencyReport.created_at.desc()).limit(100)))

    def report(self, actor: Actor, report_id: UUID) -> AgencyReport:
        item = self.session.get(AgencyReport, report_id)
        if item is None or item.workspace_id != actor.workspace_id:
            raise AutopilotNotFound("Report was not found")
        return item

    def delete_report(self, actor: Actor, report_id: UUID) -> None:
        require_editor(actor)
        self.session.delete(self.report(actor, report_id))
        self.session.commit()
