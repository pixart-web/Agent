"""Microsoft Graph providers that implement Kiko's email and calendar provider protocols, so
Outlook accounts work with the same tools, approvals and audit as Gmail and Google Calendar."""

import re
from datetime import UTC, datetime
from html import unescape
from urllib.parse import quote

import httpx

from app.integrations.calendar.base import CalendarEventPage, CalendarPage
from app.integrations.calendar.errors import CalendarNotFoundError, CalendarTransientError
from app.integrations.calendar.schemas import (
    CalendarAttendee,
    CalendarAvailability,
    CalendarAvailabilityInput,
    CalendarBusyPeriod,
    CalendarCancelEventInput,
    CalendarCreateEventInput,
    CalendarEvent,
    CalendarEventTime,
    CalendarInfo,
    CalendarUpdateEventInput,
    CalendarWriteOutput,
)
from app.integrations.email.base import EmailPage
from app.integrations.email.errors import (
    EmailAuthenticationError,
    EmailNotFoundError,
    EmailTransientError,
)
from app.integrations.email.schemas import (
    EmailAddress,
    EmailMessage,
    EmailMessageSummary,
    EmailThread,
    EmailWriteOutput,
)

GRAPH = "https://graph.microsoft.com/v1.0"
FIELDS = (
    "id,conversationId,subject,from,toRecipients,ccRecipients,replyTo,sentDateTime,"
    "receivedDateTime,bodyPreview,isRead,hasAttachments"
)


def _text(html: str) -> str:
    return unescape(re.sub(r"<[^>]+>", " ", html or "")).strip()


def _address(value: dict | None) -> EmailAddress:
    inner = (value or {}).get("emailAddress") or {}
    address = inner.get("address") or "unknown@invalid.example"
    try:
        return EmailAddress(address=address, name=inner.get("name") or None)
    except ValueError:
        return EmailAddress(address="unknown@invalid.example", name=inner.get("name") or None)


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class _Graph:
    def __init__(
        self, token: str, timeout: float, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.client = httpx.Client(
            base_url=GRAPH,
            timeout=timeout,
            transport=transport,
            headers={
                "Authorization": f"Bearer {token}",
                "Prefer": 'outlook.body-content-type="text"',
            },
        )

    def request(
        self,
        method: str,
        path: str,
        *,
        not_found=EmailNotFoundError,
        transient=EmailTransientError,
        **kwargs,
    ) -> dict:
        try:
            response = self.client.request(method, path, **kwargs)
        except httpx.HTTPError as error:
            raise transient("Microsoft Graph is unavailable") from error
        if response.status_code == 401:
            raise EmailAuthenticationError("Microsoft session expired; reconnect the account")
        if response.status_code == 404:
            raise not_found("Item was not found in Microsoft 365")
        if response.status_code >= 400:
            raise transient(f"Microsoft Graph refused the request ({response.status_code})")
        if not response.content:
            return {}
        body = response.json()
        return body if isinstance(body, dict) else {}

    def close(self) -> None:
        self.client.close()


class GraphMailProvider(_Graph):
    def __init__(
        self,
        token: str,
        timeout: float,
        max_body_chars: int,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(token, timeout, transport)
        self.max_body_chars = max_body_chars

    def profile(self) -> dict:
        return self.request("GET", "/me?$select=mail,userPrincipalName,displayName")

    def _summary(self, item: dict) -> EmailMessageSummary:
        return EmailMessageSummary(
            id=item["id"],
            thread_id=item.get("conversationId") or item["id"],
            subject=item.get("subject") or "",
            sender=_address(item.get("from")),
            recipients=[_address(r) for r in item.get("toRecipients") or []],
            sent_at=_when(item.get("receivedDateTime") or item.get("sentDateTime")),
            snippet=(item.get("bodyPreview") or "")[:500],
            unread=not item.get("isRead", True),
            has_attachments=bool(item.get("hasAttachments")),
        )

    def _page(self, body: dict) -> EmailPage:
        link = body.get("@odata.nextLink")
        return EmailPage(
            messages=[self._summary(item) for item in body.get("value") or []],
            next_page_token=link.removeprefix(GRAPH) if isinstance(link, str) else None,
        )

    def list_messages(self, limit: int, page_token: str | None = None) -> EmailPage:
        path = (
            page_token
            or f"/me/mailFolders/inbox/messages?$top={limit}&$select={FIELDS}"
            "&$orderby=receivedDateTime desc"
        )
        return self._page(self.request("GET", path))

    def search(self, query: str, limit: int, page_token: str | None = None) -> EmailPage:
        escaped = query.replace('"', "")
        path = (
            page_token or f'/me/messages?$top={limit}&$select={FIELDS}&$search="{quote(escaped)}"'
        )
        return self._page(self.request("GET", path, headers={"ConsistencyLevel": "eventual"}))

    def get_message(self, message_id: str) -> EmailMessage:
        item = self.request(
            "GET", f"/me/messages/{quote(message_id, safe='')}?$select={FIELDS},body"
        )
        body = item.get("body") or {}
        text = body.get("content") or ""
        if body.get("contentType") == "html":
            text = _text(text)
        summary = self._summary(item)
        return EmailMessage(
            **summary.model_dump(),
            cc=[_address(r) for r in item.get("ccRecipients") or []],
            reply_to=[_address(r) for r in item.get("replyTo") or []],
            text_body=text[: self.max_body_chars],
            body_truncated=len(text) > self.max_body_chars,
        )

    def get_thread(self, thread_id: str) -> EmailThread:
        safe = thread_id.replace("'", "''")
        body = self.request(
            "GET", f"/me/messages?$filter=conversationId eq '{safe}'&$select=id&$top=50"
        )
        messages = [self.get_message(item["id"]) for item in body.get("value") or []]
        if not messages:
            raise EmailNotFoundError("Thread was not found")
        return EmailThread(id=thread_id, messages=messages)

    def send(
        self,
        *,
        sender: str,
        to: list[str],
        cc: list[str],
        bcc: list[str],
        subject: str,
        body: str,
        idempotency_key: str,
    ) -> EmailWriteOutput:
        def people(values: list[str]) -> list[dict]:
            return [{"emailAddress": {"address": v}} for v in values]

        draft = self.request(
            "POST",
            "/me/messages",
            json={
                "subject": subject,
                "body": {"contentType": "Text", "content": body},
                "toRecipients": people(to),
                "ccRecipients": people(cc),
                "bccRecipients": people(bcc),
                "singleValueExtendedProperties": [
                    {
                        "id": (
                            "String {00020386-0000-0000-C000-000000000046} Name X-Kiko-Idempotency"
                        ),
                        "value": idempotency_key,
                    }
                ],
            },
        )
        self.request("POST", f"/me/messages/{quote(draft['id'], safe='')}/send")
        return EmailWriteOutput(
            message_id=draft["id"], thread_id=draft.get("conversationId"), status="sent"
        )

    def reply(
        self, *, sender: str, original: EmailMessage, body: str, idempotency_key: str
    ) -> EmailWriteOutput:
        draft = self.request("POST", f"/me/messages/{quote(original.id, safe='')}/createReply")
        self.request(
            "PATCH",
            f"/me/messages/{quote(draft['id'], safe='')}",
            json={"body": {"contentType": "Text", "content": body}},
        )
        self.request("POST", f"/me/messages/{quote(draft['id'], safe='')}/send")
        return EmailWriteOutput(message_id=draft["id"], thread_id=original.thread_id, status="sent")

    def mark_read(self, message_id: str, read: bool) -> None:
        self.request("PATCH", f"/me/messages/{quote(message_id, safe='')}", json={"isRead": read})


def _event_time(value: dict | None, all_day: bool) -> CalendarEventTime:
    value = value or {}
    zone = value.get("timeZone") or "UTC"
    raw = value.get("dateTime") or ""
    if all_day:
        return CalendarEventTime(date=datetime.fromisoformat(raw[:19]).date())
    moment = datetime.fromisoformat(raw[:26])
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return CalendarEventTime(date_time=moment, time_zone="UTC" if zone.upper() == "UTC" else None)


def _graph_time(value: CalendarEventTime) -> dict:
    if value.date is not None:
        return {"dateTime": f"{value.date.isoformat()}T00:00:00", "timeZone": "UTC"}
    return {
        "dateTime": value.date_time.replace(tzinfo=None).isoformat(),
        "timeZone": value.time_zone or "UTC",
    }


class GraphCalendarProvider(_Graph):
    def __init__(
        self, token: str, timeout: float, transport: httpx.BaseTransport | None = None
    ) -> None:
        super().__init__(token, timeout, transport)

    def _req(self, method: str, path: str, **kwargs) -> dict:
        return self.request(
            method,
            path,
            not_found=CalendarNotFoundError,
            transient=CalendarTransientError,
            **kwargs,
        )

    def list_calendars(self, limit: int, page_token: str | None = None) -> CalendarPage:
        body = self._req("GET", page_token or f"/me/calendars?$top={limit}")
        return CalendarPage(
            calendars=[
                CalendarInfo(
                    id=item["id"],
                    summary=item.get("name") or "",
                    time_zone="UTC",
                    primary=bool(item.get("isDefaultCalendar")),
                    access_role="owner" if item.get("canEdit") else "reader",
                )
                for item in body.get("value") or []
            ]
        )

    def _event(self, calendar_id: str, item: dict) -> CalendarEvent:
        all_day = bool(item.get("isAllDay"))
        attendees = []
        for person in item.get("attendees") or []:
            address = (person.get("emailAddress") or {}).get("address")
            if address:
                try:
                    attendees.append(
                        CalendarAttendee(
                            email=address,
                            display_name=(person.get("emailAddress") or {}).get("name"),
                            response_status=(person.get("status") or {}).get("response"),
                            optional=person.get("type") == "optional",
                        )
                    )
                except ValueError:
                    continue
        organizer = (item.get("organizer") or {}).get("emailAddress", {}).get("address")
        return CalendarEvent(
            id=item["id"],
            calendar_id=calendar_id,
            title=item.get("subject") or "",
            description=(item.get("bodyPreview") or "")[:5_000],
            location=(item.get("location") or {}).get("displayName") or "",
            start=_event_time(item.get("start"), all_day),
            end=_event_time(item.get("end"), all_day),
            status="cancelled" if item.get("isCancelled") else "confirmed",
            attendees=attendees,
            conference_url=(item.get("onlineMeeting") or {}).get("joinUrl"),
            html_link=item.get("webLink"),
            organizer_email=organizer if organizer and "@" in organizer else None,
            updated_at=_when(item.get("lastModifiedDateTime")),
        )

    def list_events(
        self,
        calendar_id: str,
        time_min,
        time_max,
        limit: int,
        page_token: str | None = None,
        query: str | None = None,
    ) -> CalendarEventPage:
        path = page_token or (
            f"/me/calendars/{quote(calendar_id, safe='')}/calendarView?"
            f"startDateTime={time_min.astimezone(UTC).isoformat()}&endDateTime={time_max.astimezone(UTC).isoformat()}&$top={limit}"
        )
        body = self._req("GET", path, headers={"Prefer": 'outlook.timezone="UTC"'})
        events = [self._event(calendar_id, item) for item in body.get("value") or []]
        if query:
            needle = query.lower()
            events = [
                e for e in events if needle in f"{e.title} {e.description} {e.location}".lower()
            ]
        link = body.get("@odata.nextLink")
        return CalendarEventPage(
            events=events,
            next_page_token=link.removeprefix(GRAPH) if isinstance(link, str) else None,
        )

    def get_event(self, calendar_id: str, event_id: str) -> CalendarEvent:
        item = self._req(
            "GET",
            f"/me/events/{quote(event_id, safe='')}",
            headers={"Prefer": 'outlook.timezone="UTC"'},
        )
        return self._event(calendar_id, item)

    def get_availability(self, value: CalendarAvailabilityInput) -> list[CalendarAvailability]:
        result = []
        for calendar_id in value.calendar_ids:
            page = self.list_events(calendar_id, value.time_min, value.time_max, 250)
            busy = [
                CalendarBusyPeriod(start=e.start.date_time, end=e.end.date_time)
                for e in page.events
                if e.start.date_time and e.end.date_time and e.status != "cancelled"
            ]
            result.append(CalendarAvailability(calendar_id=calendar_id, busy=busy))
        return result

    def _payload(self, value: CalendarCreateEventInput) -> dict:
        return {
            "subject": value.title,
            "body": {"contentType": "Text", "content": value.description},
            "start": _graph_time(value.start),
            "end": _graph_time(value.end),
            "isAllDay": value.start.date is not None,
            "location": {"displayName": value.location},
            "attendees": [
                {"emailAddress": {"address": a}, "type": "required"} for a in value.attendees
            ],
            "isOnlineMeeting": value.add_conference,
            "transactionId": None,
        }

    def create_event(
        self, value: CalendarCreateEventInput, idempotency_key: str
    ) -> CalendarWriteOutput:
        payload = {**self._payload(value), "transactionId": idempotency_key[:64]}
        item = self._req(
            "POST", f"/me/calendars/{quote(value.calendar_id, safe='')}/events", json=payload
        )
        return CalendarWriteOutput(
            event_id=item["id"],
            calendar_id=value.calendar_id,
            status="created",
            html_link=item.get("webLink"),
        )

    def update_event(
        self, value: CalendarUpdateEventInput, idempotency_key: str
    ) -> CalendarWriteOutput:
        payload = self._payload(value)
        payload.pop("transactionId")
        item = self._req("PATCH", f"/me/events/{quote(value.event_id, safe='')}", json=payload)
        return CalendarWriteOutput(
            event_id=value.event_id,
            calendar_id=value.calendar_id,
            status="updated",
            html_link=item.get("webLink"),
        )

    def cancel_event(
        self, value: CalendarCancelEventInput, idempotency_key: str
    ) -> CalendarWriteOutput:
        self._req(
            "POST", f"/me/events/{quote(value.event_id, safe='')}/cancel", json={"comment": ""}
        )
        return CalendarWriteOutput(
            event_id=value.event_id, calendar_id=value.calendar_id, status="cancelled"
        )
