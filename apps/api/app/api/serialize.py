"""Plain JSON views of ORM rows for the 0.7 routes. Secrets are never returned."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import inspect

HIDDEN = frozenset(
    {
        "encrypted_credentials",
        "secret_encrypted",
        "client_secret_hash",
        "code_hash",
        "audio_path",
        "dedupe_key",
    }
)


def _value(value: object) -> object:
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, list):
        return [_value(v) for v in value]
    if isinstance(value, dict):
        return {k: _value(v) for k, v in value.items()}
    return getattr(value, "value", value)


def row(
    item: object, *, extra: dict[str, object] | None = None, hide: frozenset[str] = frozenset()
) -> dict[str, object]:
    data = {
        column.key: _value(getattr(item, column.key))
        for column in inspect(item).mapper.column_attrs
        if column.key not in HIDDEN and column.key not in hide
    }
    if extra:
        data.update({k: _value(v) for k, v in extra.items()})
    return data


def rows(items, **kwargs) -> list[dict[str, object]]:
    return [row(item, **kwargs) for item in items]
