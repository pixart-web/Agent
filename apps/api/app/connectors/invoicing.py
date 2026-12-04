"""Issue invoices through a Portuguese certified invoicing provider.

- `manual`: Kiko keeps its own number; the fiscal document is issued elsewhere by a person.
- `simulation`: nothing leaves the computer (local test runs).
- `invoicexpress` / `moloni` / `vendus`: the workspace's connected account in live mode.
Only managers can issue (FinanceService.issue), and every issue is audited."""

from datetime import date
from decimal import Decimal

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.autonomy.common import AutopilotConflict
from app.connectors.accounts import ConnectorService, secrets
from app.models.business import Invoice
from app.models.client_management import CrmClient
from app.models.connectors import ConnectorAccount
from app.models.crm import CrmOrganization

TIMEOUT = 30
TRANSPORT: httpx.BaseTransport | None = None  # tests inject a mock transport


class InvoicingError(AutopilotConflict):
    pass


def _client_name(session: Session, invoice: Invoice) -> str:
    return (
        session.scalar(
            select(CrmOrganization.name)
            .join(CrmClient, CrmClient.organization_id == CrmOrganization.id)
            .where(CrmClient.id == invoice.client_id)
        )
        or "Cliente"
    )


def _check(response: httpx.Response, provider: str) -> dict:
    if response.status_code >= 400:
        raise InvoicingError(
            f"{provider} refused the invoice ({response.status_code}): {response.text[:200]}"
        )
    if not response.content:
        return {}
    data = response.json()
    return data if isinstance(data, dict) else {"items": data}


def _invoicexpress(
    account: ConnectorAccount, invoice: Invoice, client: str
) -> tuple[str, str, str]:
    credentials = secrets(account)
    base = account.base_url or f"https://{account.settings['account_name']}.app.invoicexpress.com"
    params = {"api_key": credentials["api_key"]}
    body = {
        "invoice": {
            "date": date.today().strftime("%d/%m/%Y"),
            "due_date": (invoice.due_on or date.today()).strftime("%d/%m/%Y"),
            "client": {"name": client, "code": str(invoice.client_id)[:20]},
            "items": [
                {
                    "name": invoice.description[:200] or invoice.number,
                    "unit_price": str(invoice.amount),
                    "quantity": "1",
                    "tax": {"name": f"IVA{int(invoice.tax_rate)}"},
                }
            ],
            "reference": invoice.number,
        }
    }
    with httpx.Client(timeout=TIMEOUT, transport=TRANSPORT) as http:
        created = _check(
            http.post(f"{base}/invoices.json", params=params, json=body), "InvoiceXpress"
        )
        external = str((created.get("invoice") or {}).get("id") or "")
        if not external:
            raise InvoicingError("InvoiceXpress did not return the invoice id")
        final = _check(
            http.put(
                f"{base}/invoices/{external}/change-state.json",
                params=params,
                json={"invoice": {"state": "finalized"}},
            ),
            "InvoiceXpress",
        )
    data = final.get("invoice") or {}
    number = str(
        data.get("inverted_sequence_number") or data.get("sequence_number") or invoice.number
    )
    return external, number, str(data.get("permalink") or "")


def _moloni(account: ConnectorAccount, invoice: Invoice, client: str) -> tuple[str, str, str]:
    credentials = secrets(account)
    settings = account.settings
    base = (account.base_url or "https://api.moloni.pt/v1").rstrip("/")
    with httpx.Client(timeout=TIMEOUT, transport=TRANSPORT) as http:
        grant = _check(
            http.get(
                f"{base}/grant/",
                params={
                    "grant_type": "password",
                    "client_id": credentials["client_id"],
                    "client_secret": credentials["client_secret"],
                    "username": credentials["username"],
                    "password": credentials["password"],
                },
            ),
            "Moloni",
        )
        token = grant.get("access_token")
        if not token:
            raise InvoicingError("Moloni did not grant access")
        customer_id = settings.get("customer_id")
        if not customer_id:
            raise InvoicingError(
                "Set the Moloni customer id for this client in the connector settings"
            )
        created = _check(
            http.post(
                f"{base}/invoices/insert/",
                params={"access_token": token},
                data={
                    "company_id": settings["company_id"],
                    "date": date.today().isoformat(),
                    "expiration_date": (invoice.due_on or date.today()).isoformat(),
                    "document_set_id": settings["document_set_id"],
                    "customer_id": customer_id,
                    "our_reference": invoice.number,
                    "products[0][product_id]": settings["product_id"],
                    "products[0][name]": invoice.description[:200] or client,
                    "products[0][qty]": "1",
                    "products[0][price]": str(invoice.amount),
                    "status": "1",
                },
            ),
            "Moloni",
        )
    external = str(created.get("document_id") or "")
    if not created.get("valid") or not external:
        raise InvoicingError("Moloni did not create the invoice")
    return external, invoice.number, ""


def _vendus(account: ConnectorAccount, invoice: Invoice, client: str) -> tuple[str, str, str]:
    credentials = secrets(account)
    base = (account.base_url or "https://www.vendus.pt/ws/v1.1").rstrip("/")
    gross = (invoice.amount * (1 + invoice.tax_rate / Decimal(100))).quantize(Decimal("0.01"))
    with httpx.Client(timeout=TIMEOUT, transport=TRANSPORT) as http:
        created = _check(
            http.post(
                f"{base}/documents/",
                auth=(str(credentials["api_key"]), ""),
                json={
                    "type": "FT",
                    "date": date.today().isoformat(),
                    "date_due": (invoice.due_on or date.today()).isoformat(),
                    "external_reference": invoice.number,
                    "client": {"name": client},
                    "items": [
                        {
                            "title": invoice.description[:200] or client,
                            "qty": 1,
                            "gross_price": str(gross),
                        }
                    ],
                },
            ),
            "Vendus",
        )
    external = str(created.get("id") or "")
    if not external:
        raise InvoicingError("Vendus did not create the invoice")
    return external, str(created.get("number") or invoice.number), str(created.get("output") or "")


LIVE = {"invoicexpress": _invoicexpress, "moloni": _moloni, "vendus": _vendus}


def issue_invoice(session: Session, invoice: Invoice) -> None:
    if invoice.provider == "manual":
        return
    if invoice.provider == "simulation":
        invoice.external_id = f"sim-{invoice.id.hex[:12]}"
        return
    account = ConnectorService(session).first(invoice.workspace_id, invoice.provider)
    if account is None:
        raise InvoicingError(f"No {invoice.provider} account is connected")
    if account.mode != "live":
        invoice.external_id = f"sim-{invoice.provider}-{invoice.id.hex[:8]}"
        return
    try:
        external, number, url = LIVE[invoice.provider](
            account, invoice, _client_name(session, invoice)
        )
    except httpx.HTTPError as error:
        raise InvoicingError(f"{invoice.provider} is unavailable") from error
    invoice.external_id = external[:128]
    invoice.number = number[:64]
    invoice.document_url = url[:1024]
