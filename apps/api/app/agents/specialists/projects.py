from app.agents.prompts.projects_v1 import PROMPT_VERSION, SYSTEM_PROMPT
from app.agents.specialists.common import PromptSpecializedAgent

AGENT = PromptSpecializedAgent(
    agent_id="projects",
    name="Projects",
    description="Client projects: status, milestones, time, weekly reports and kick-offs.",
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
            "projects.summary",
            "projects.log_time",
            "projects.weekly_report",
            "crm.list_clients",
            "crm.get_client_360",
            "crm.list_projects",
            "crm.update_project",
            "crm.link_task",
            "calendar.list_events",
            "calendar.get_availability",
            "calendar.create_event",
            "email.list_messages",
            "email.get_message",
            "email.reply",
        }
    ),
)
