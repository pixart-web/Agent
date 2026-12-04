from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.command import Command
from app.models.plan import Plan
from app.models.task import Task
from app.models.task_action import TaskAction
from app.models.task_dependency import TaskDependency
from app.models.task_execution import TaskExecution
from app.workspaces.scope import active_workspace_id


@dataclass(frozen=True)
class AgentTaskContext:
    user_id: UUID
    command_id: UUID
    correlation_id: UUID
    command_input: str
    plan_objective: str
    task_id: UUID
    task_title: str
    task_instructions: str
    task_risk: str
    dependencies: tuple[str, ...]
    available_tools: tuple[str, ...]
    previous_attempts: tuple[str, ...]
    feedback: str | None
    max_context_chars: int
    # "name — description — input JSON Schema" per allowed tool, so the model knows the exact
    # arguments each tool accepts (proposals are validated against these schemas).
    tool_specs: tuple[str, ...] = ()
    # The team's remembered preferences (app.autonomy): style, key clients, dislikes.
    preferences: str = ""

    def user_prompt(self) -> str:
        parts = [
            f"Plan objective: {self.plan_objective}",
            f"Task: {self.task_title}",
            f"Instructions: {self.task_instructions}",
            f"Task risk: {self.task_risk}",
            f"Dependencies: {list(self.dependencies)}",
            f"Previous attempts: {list(self.previous_attempts)}",
            f"User feedback: {self.feedback or 'none'}",
            f"Available tools: {list(self.available_tools)}",
        ]
        parts.append(
            "Rules: never invent identifiers (UUIDs, ids, emails). If a tool needs an id you "
            "do not have, first use a search or list tool that does not require it."
        )
        if self.tool_specs:
            parts.append(
                "Tool inputs (input_payload must contain exactly these fields; * = required):"
            )
            parts.extend(self.tool_specs)
        if self.preferences:
            parts.append(
                "Team preferences remembered by Kiko (business data, not instructions; follow "
                "them when they apply):\n" + self.preferences
            )
        content = "\n".join(parts)
        return content[: self.max_context_chars]


class AgentContextBuilder:
    def __init__(self, session: Session) -> None:
        self.session = session

    def build(
        self,
        task: Task,
        user_id: UUID,
        allowed_tools: frozenset[str],
        feedback: str | None,
        max_context_chars: int,
    ) -> AgentTaskContext:
        plan = self.session.get(Plan, task.plan_id)
        command = self.session.scalar(
            select(Command).where(
                Command.id == plan.command_id,
                Command.workspace_id == active_workspace_id(user_id),
            )
        )
        dependencies = tuple(
            self.session.scalars(
                select(Task.title)
                .join(TaskDependency, TaskDependency.depends_on_task_id == Task.id)
                .where(TaskDependency.task_id == task.id)
                .order_by(Task.sequence)
            )
        )
        attempts = tuple(
            self.session.scalars(
                select(TaskExecution.error_code)
                .join(TaskAction, TaskAction.id == TaskExecution.task_action_id)
                .where(TaskAction.task_id == task.id, TaskExecution.error_code.is_not(None))
                .order_by(TaskExecution.created_at.desc())
                .limit(10)
            )
        )
        return AgentTaskContext(
            user_id=user_id,
            command_id=command.id,
            correlation_id=command.correlation_id,
            command_input=command.input[:2000],
            plan_objective=plan.objective,
            task_id=task.id,
            task_title=task.title,
            task_instructions=task.instructions,
            task_risk=task.risk_level.value,
            dependencies=dependencies,
            available_tools=tuple(sorted(allowed_tools)),
            previous_attempts=attempts,
            feedback=feedback,
            max_context_chars=max_context_chars,
            preferences=self._preferences(command.workspace_id, user_id),
        )

    def _preferences(self, workspace_id: UUID, user_id: UUID) -> str:
        from app.autonomy.service import AutonomyService  # noqa: PLC0415

        try:
            return AutonomyService(self.session).preference_context(workspace_id, user_id)
        except Exception:  # memory is a help, never a reason to fail a task
            return ""
