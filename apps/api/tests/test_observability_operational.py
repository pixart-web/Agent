import logging

from app.core.config import get_settings
from app.observability import operational
from app.observability.redaction import RedactingFilter, redact


def test_redaction_masks_credentials_and_personal_data() -> None:
    samples = {
        "Authorization: Bearer abcdefghijklmnop": "[redacted]",
        "token=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.c2lnbmF0dXJlLXZhbHVl": "[redacted]",
        "password='hunter22'": "[redacted]",
        "postgresql+psycopg://kiko:s3cret@db:5432/kiko": "kiko:[redacted]@",
        "user ana.silva@example.com signed in": "a***@example.com",
        "payload gAAAAABlZkF0ZXN0X2Zlcm5ldF90b2tlbl92YWx1ZQ==": "[fernet]",
    }
    for raw, expected in samples.items():
        cleaned = redact(raw)
        assert expected in cleaned, (raw, cleaned)
    for secret in ("abcdefghijklmnop", "hunter22", "s3cret", "ana.silva"):
        assert all(secret not in redact(raw) for raw in samples)
    # Celery node names are machine identifiers, not emails (the local readiness check greps them).
    assert redact("kiko@Mac-mini.local ready.") == "kiko@Mac-mini.local ready."
    assert redact("ai@worker-1.internal ready.") == "ai@worker-1.internal ready."


def test_log_records_are_redacted_before_formatting(caplog) -> None:
    logger = logging.getLogger("kiko.test.redaction")
    logger.addFilter(RedactingFilter())
    with caplog.at_level(logging.INFO, logger="kiko.test.redaction"):
        logger.info("calling %s with Bearer %s", "api", "tok_1234567890abcdef")
    assert "tok_1234567890abcdef" not in caplog.text
    assert "Bearer [redacted]" in caplog.text


def test_metrics_include_operational_gauges(client, db_session, monkeypatch) -> None:
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(operational, "SessionLocal", sessionmaker(bind=db_session.get_bind()))
    monkeypatch.setattr(operational, "_cache", {"at": 0.0, "lines": []})
    monkeypatch.setattr(operational, "_ai_runtime", lambda: (1.0, [('model="m"', 9.0e9)]))
    monkeypatch.setattr(operational, "_queue_lengths", lambda: [('queue="ai"', 2.0)])
    token = get_settings().observability_metrics_token
    headers = {"Authorization": f"Bearer {token.get_secret_value()}"} if token else {}
    body = client.get("/metrics", headers=headers).text
    for name in (
        "kiko_http_requests_total",
        "kiko_database_up",
        "kiko_redis_up",
        "kiko_ai_runtime_up 1.0",
        'kiko_ai_model_memory_bytes{model="m"}',
        'kiko_queue_length{queue="ai"} 2.0',
        "kiko_ai_runs_running",
        "kiko_disk_free_ratio",
    ):
        assert name in body, name
    # Never content: no emails or prompts in metric labels.
    assert "@" not in body
