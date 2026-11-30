"""Validate a deployment env file with the application's own fail-fast checks, without starting
the service or contacting anything.

    python -m app.scripts.validate_environment --env-file /secure/kiko-staging.env

Checks: no unreplaced placeholders, the Settings model (including APP_ENV=production rules)
accepts the file (it already refuses public AI endpoints), AI is Ollama, and Codex stays off.
Exit code 0 = valid. Secret values are never printed.
"""

import argparse
import sys
from pathlib import Path

from app.core.config import Settings


def parse(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", required=True)
    args = parser.parse_args()
    values = parse(Path(args.env_file))
    problems = [
        f"{key} still has a placeholder" for key, value in values.items() if "REPLACE" in value
    ]
    try:
        settings = Settings(_env_file=None, **{key.lower(): value for key, value in values.items()})
    except Exception as error:  # pydantic ValidationError or the production fail-fast checks
        message = str(error).splitlines()
        problems.append("settings rejected: " + " ".join(message[:6])[:600])
        settings = None
    if settings is not None:
        if settings.ai_provider != "ollama":
            problems.append("AI_PROVIDER must be ollama (local AI only)")
        if settings.codex_integration_enabled:
            problems.append("CODEX_INTEGRATION_ENABLED must be false (external AI)")
    for problem in problems:
        print(f"FAIL {problem}")
    if not problems:
        model = values.get("AI_LOCAL_MODEL")
        print(f"PASS {args.env_file}: APP_ENV={values.get('APP_ENV')} AI={model}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
