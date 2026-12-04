"""Autonomy: long-term goals, proactive suggestions, progressive trust, preference memory,
result verification and hand-offs between agents."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.productivity import _created, _updated


class AgentGoal(Base):
    """An objective Kiko pursues over weeks: decomposed into steps, measured and reviewed."""

    __tablename__ = "agent_goals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('planning', 'active', 'paused', 'completed', 'cancelled')",
            name="ck_agent_goal_status",
        ),
        Index("ix_agent_goals_review", "status", "next_review_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    metric: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    unit: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    baseline: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    target: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    current: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    due_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="planning")
    review_every_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    plan_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_review: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_review_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class GoalStep(Base):
    __tablename__ = "goal_steps"
    __table_args__ = (
        CheckConstraint(
            "status IN ('planned', 'in_progress', 'done', 'skipped', 'failed')",
            name="ck_goal_step_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    goal_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_goals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    agent_id: Mapped[str] = mapped_column(String(32), nullable=False, default="supervisor")
    due_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="planned")
    command_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("commands.id", ondelete="SET NULL"), index=True
    )
    outcome: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class GoalCheckIn(Base):
    __tablename__ = "goal_check_ins"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    goal_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_goals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    value: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    created_at: Mapped[datetime] = _created()


class Suggestion(Base):
    """Something Kiko noticed and proposes to do. Accepting runs the attached action; an
    `auto` autonomy policy for the kind lets Kiko run it alone, within its limits."""

    __tablename__ = "suggestions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'accepted', 'dismissed', 'auto_executed', 'expired', 'failed')",
            name="ck_suggestion_status",
        ),
        CheckConstraint("priority IN ('high', 'normal', 'low')", name="ck_suggestion_priority"),
        UniqueConstraint("workspace_id", "dedupe_key", name="uq_suggestion_dedupe"),
        Index("ix_suggestions_workspace_status", "workspace_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    dedupe_key: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    action: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    priority: Mapped[str] = mapped_column(String(8), nullable=False, default="normal")
    related_type: Mapped[str | None] = mapped_column(String(32))
    related_id: Mapped[UUID | None] = mapped_column()
    href: Mapped[str | None] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    decided_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    result: Mapped[dict[str, object] | None] = mapped_column(JSON)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()


class AutonomyPolicy(Base):
    """Per workspace and action kind: ask first (default) or act alone within limits."""

    __tablename__ = "autonomy_policies"
    __table_args__ = (
        CheckConstraint("mode IN ('ask', 'auto')", name="ck_autonomy_policy_mode"),
        CheckConstraint(
            "active_from_hour BETWEEN 0 AND 23 AND active_to_hour BETWEEN 1 AND 24",
            name="ck_autonomy_policy_hours",
        ),
        UniqueConstraint("workspace_id", "action_kind", name="uq_autonomy_policy_kind"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action_kind: Mapped[str] = mapped_column(String(48), nullable=False)
    mode: Mapped[str] = mapped_column(String(8), nullable=False, default="ask")
    max_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    active_from_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    active_to_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    max_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    updated_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class PreferenceMemory(Base):
    """What Kiko knows about how the team works: style, key clients, dislikes, decisions."""

    __tablename__ = "preference_memories"
    __table_args__ = (
        CheckConstraint(
            "category IN ('writing_style', 'client', 'dislike', 'decision', 'process', 'other')",
            name="ck_preference_memory_category",
        ),
        CheckConstraint(
            "source IN ('manual', 'learned_rejection', 'learned_approval', 'agent')",
            name="ck_preference_memory_source",
        ),
        Index("ix_preference_memories_workspace_active", "workspace_id", "active"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    category: Mapped[str] = mapped_column(String(16), nullable=False, default="other")
    subject: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    uses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class ActionVerification(Base):
    """After a tool reports success, Kiko checks the effect really happened."""

    __tablename__ = "action_verifications"
    __table_args__ = (
        CheckConstraint(
            "status IN ('verified', 'failed', 'skipped')", name="ck_action_verification_status"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    execution_id: Mapped[UUID] = mapped_column(
        ForeignKey("task_executions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = _created()


class AgentHandoff(Base):
    """One agent passes work to another with the context it needs."""

    __tablename__ = "agent_handoffs"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_agent: Mapped[str] = mapped_column(String(32), nullable=False)
    target_agent: Mapped[str] = mapped_column(String(32), nullable=False)
    trigger: Mapped[str] = mapped_column(String(64), nullable=False)
    dedupe_key: Mapped[str | None] = mapped_column(String(255), unique=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    context: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    source_command_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("commands.id", ondelete="SET NULL")
    )
    command_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("commands.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = _created()
