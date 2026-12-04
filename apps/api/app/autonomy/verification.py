"""Result verification: after a tool reports success, read the effect back with the matching
read-only tool. A write is never retried automatically (it could send an email twice); a
failed check notifies the owner and becomes a suggestion to review the action."""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from app.execution.context import ExecutionContext
from app.execution.registry import ToolRegistry

logger = logging.getLogger(__name__)

Payload = dict[str, object]


@dataclass(frozen=True)
class Verdict:
    status: str  # verified | failed | skipped
    detail: str


def _email(inp: Payload, out: Payload) -> Payload:
    return {"account_id": inp["account_id"], "message_id": out["message_id"]}


def _event(inp: Payload, out: Payload) -> Payload:
    return {
        "account_id": inp["account_id"],
        "calendar_id": out["calendar_id"],
        "event_id": out["event_id"],
    }


def _issue(inp: Payload, out: Payload) -> Payload:
    return {"repository": inp["repository"], "number": out["number"]}


# tool → (read-back tool, build its input, check the read-back output)
READ_BACK: dict[str, tuple[str, Callable[[Payload, Payload], Payload]]] = {
    "email.send": ("email.get_message", _email),
    "email.reply": ("email.get_message", _email),
    "calendar.create_event": ("calendar.get_event", _event),
    "calendar.update_event": ("calendar.get_event", _event),
    "github.create_issue": ("github.get_issue", _issue),
}
FAILED_STATES = frozenset({"failed", "error", "rejected", "unknown_delivery"})


def verify_execution(
    registry: ToolRegistry,
    context: ExecutionContext,
    tool_name: str,
    input_payload: Payload,
    output: Payload,
) -> Verdict:
    status = str(output.get("status", "")).lower()
    if status in FAILED_STATES:
        return Verdict("failed", f"A ferramenta respondeu com o estado «{status}».")
    rule = READ_BACK.get(tool_name)
    if rule is None:
        return Verdict("skipped", "Sem verificação específica para esta ação.")
    read_tool, build = rule
    try:
        definition = next(d for d in registry.definitions() if d.name == read_tool)
    except StopIteration:
        return Verdict("skipped", f"A ferramenta de leitura {read_tool} não está disponível.")
    try:
        payload = definition.input_schema.model_validate(build(input_payload, output))
        definition.handler.execute(context, payload)
    except Exception as error:  # the effect could not be read back
        logger.info("action_verification_failed", extra={"tool": tool_name})
        return Verdict(
            "failed",
            f"Não foi possível confirmar o resultado com {read_tool}: {error.__class__.__name__}.",
        )
    return Verdict("verified", f"Confirmado com {read_tool}.")
