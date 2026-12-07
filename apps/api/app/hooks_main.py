"""The smallest public surface of Kiko: only the inbound webhook endpoints (WhatsApp).

kiko-local.sh serves this app on its own port and puts the temporary Cloudflare tunnel in
front of it, so the internet reaches the webhooks and nothing else (no sign-in, no API, no
web app). Each webhook still checks its own signature and verify token."""

from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute

from app.api.routes import public_hooks

PUBLIC_PREFIXES = ("/hooks/",)

router = APIRouter()
for route in public_hooks.router.routes:
    if isinstance(route, APIRoute) and route.path.startswith(PUBLIC_PREFIXES):
        router.routes.append(route)

app = FastAPI(title="Kiko webhooks", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(router, prefix="/api/v1")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
