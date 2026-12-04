from app.agents.prompts.finance_v1 import PROMPT_VERSION, SYSTEM_PROMPT
from app.agents.specialists.common import PromptSpecializedAgent

AGENT = PromptSpecializedAgent(
    agent_id="finance",
    name="Finance",
    description="Invoices, expenses, payment reminders and cash forecast (never issues or pays).",
    prompt_version=PROMPT_VERSION,
    system_prompt=SYSTEM_PROMPT,
    allowed_tools=frozenset(
        {
            "internal.echo",
            "internal.summarize",
            "internal.create_note",
            "knowledge.search",
            "kiko.handoff",
            "kiko.remember",
            "finance.overview",
            "finance.list_invoices",
            "finance.draft_invoice",
            "crm.list_clients",
            "crm.get_client_360",
            "crm.list_opportunities",
            "email.list_messages",
            "email.get_message",
            "email.search",
            "email.send",
            "email.reply",
        }
    ),
)
