from app.agents.prompts.operations_v1 import PROMPT_VERSION, SYSTEM_PROMPT
from app.agents.specialists.common import PromptSpecializedAgent

AGENT = PromptSpecializedAgent(
    agent_id="operations",
    name="Operations",
    description="Watches sites, certificates, domains, backups and hosting; explains incidents.",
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
            "ops.list_monitors",
            "ops.list_incidents",
            "woocommerce.list_orders",
            "woocommerce.low_stock",
            "woocommerce.update_stock",
            "crm.list_clients",
            "crm.get_client_360",
            "crm.list_projects",
            "calendar.list_events",
            "calendar.create_event",
        }
    ),
)
