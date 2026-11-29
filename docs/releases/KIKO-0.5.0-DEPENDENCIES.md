# Kiko 0.5.0 — Dependency inventory

Direct dependencies with the versions resolved for this release (lockfiles are the source of truth: `pnpm-lock.yaml`, `apps/desktop/src-tauri/Cargo.lock`; Python versions as installed in the test environment from `apps/api/pyproject.toml`).

## API (Python 3.15 in images, 3.12+ supported)

| Package           | Constraint              | Installed |
| ----------------- | ----------------------- | --------- |
| alembic           | `>=1.14,<2.0`           | 1.20.0    |
| celery            | `[redis]>=5.4,<6.0`     | 5.6.3     |
| cryptography      | `>=50.0.2,<51`          | 50.0.2    |
| argon2-cffi       | `>=23.1,<26.0`          | 25.1.0    |
| email-validator   | `>=2.2,<3.0`            | 2.3.0     |
| fastapi           | `>=0.143.1,<0.144`      | 0.143.1   |
| httpx             | `>=0.28.1,<0.29`        | 0.28.1    |
| PyJWT             | `>=2.9,<3.0`            | 2.15.1    |
| pypdf             | `>=6.1,<7.0`            | 6.20.0    |
| psycopg           | `[binary]>=3.3.5,<4.0`  | 3.3.6     |
| pydantic-settings | `>=2.15.0,<3.0`         | 2.15.0    |
| python-multipart  | `>=0.0.20,<1.0`         | 0.0.32    |
| python-docx       | `>=1.2,<2.0`            | 1.2.0     |
| redis             | `>=5.2,<6.0`            | 5.3.1     |
| sqlalchemy        | `>=2.0.36,<2.1`         | 2.0.54    |
| starlette         | `>=1.8,<1.9`            | 1.8.0     |
| uvicorn           | `[standard]>=0.32,<1.0` | 0.54.0    |
| pytest            | `>=9.1.1,<10.0`         | 9.1.1     |
| ruff              | `>=0.16.8,<1.0`         | 0.17.0    |

## Web (Node 26, Next.js 16)

| Package              | Range         | Installed | Kind            |
| -------------------- | ------------- | --------- | --------------- |
| @agent/shared        | `workspace:*` | 0.1.0     | dependencies    |
| @tauri-apps/api      | `2.12.4`      | 2.12.4    | dependencies    |
| next                 | `^16.3.5`     | 16.3.5    | dependencies    |
| qrcode-generator     | `1.4.4`       | 1.4.4     | dependencies    |
| react                | `^19.3.1`     | 19.3.1    | dependencies    |
| react-dom            | `^19.3.1`     | 19.3.1    | dependencies    |
| @axe-core/playwright | `^4.14.0`     | 4.14.0    | devDependencies |
| @playwright/test     | `^1.65.1`     | 1.65.1    | devDependencies |
| @types/node          | `^26.6.11`    | 26.6.11   | devDependencies |
| @types/react         | `^19.3.0`     | 19.3.0    | devDependencies |
| @types/react-dom     | `^19.3.0`     | 19.3.0    | devDependencies |
| eslint               | `^9.39.5`     | 9.39.5    | devDependencies |
| eslint-config-next   | `^16.3.5`     | 16.3.5    | devDependencies |
| typescript           | `^5.9.3`      | 5.9.3     | devDependencies |
| vitest               | `^4.1.12`     | 4.1.12    | devDependencies |

## Desktop tooling

| Package         | Range    | Installed | Kind            |
| --------------- | -------- | --------- | --------------- |
| @tauri-apps/cli | `2.12.4` | 2.12.4    | devDependencies |

## Desktop shell (Rust)

| Crate                        | Requirement | Locked  |
| ---------------------------- | ----------- | ------- |
| tauri                        | `2`         | 2.12.5  |
| tauri-plugin-dialog          | `2`         | 2.8.4   |
| tauri-plugin-notification    | `2`         | 2.8.1   |
| tauri-plugin-window-state    | `2`         | 2.5.0   |
| tauri-plugin-deep-link       | `2`         | 2.6.3   |
| tauri-plugin-opener          | `2`         | 2.7.3   |
| tauri-plugin-single-instance | `2`         | 2.5.5   |
| serde                        | `1`         | 1.0.229 |
| serde_json                   | `1`         | 1.0.154 |
| reqwest                      | `0.12`      | 0.12.28 |
| tokio                        | `1`         | 1.54.1  |
| keyring                      | `3`         | 3.6.3   |
| base64                       | `0.22`      | 0.21.7  |
| url                          | `2`         | 2.5.8   |
| percent-encoding             | `2`         | 2.3.2   |
| thiserror                    | `2`         | 1.0.69  |
| log                          | `0.4`       | 0.4.35  |

## Runtime services

| Component                 | Version                                    |
| ------------------------- | ------------------------------------------ |
| PostgreSQL                | 16                                         |
| Redis                     | 7                                          |
| Ollama (local AI runtime) | 0.40.16 (test machine)                     |
| Model                     | gemma4:12b-it-qat (Q4_0, sha256 38044be4…) |
| Caddy (staging proxy)     | 2.10                                       |
