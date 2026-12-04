"""WordPress and WooCommerce sites (Pixart builds many): content, orders, stock and SEO checks
through the official REST APIs with an Application Password. Kiko writes drafts only;
publishing stays with a person, and stock changes need approval."""

import re
from base64 import b64encode
from html import unescape

import httpx

from app.autonomy.common import AutopilotConflict
from app.connectors.accounts import secrets
from app.models.connectors import ConnectorAccount

TIMEOUT = 30


class WordPressError(AutopilotConflict):
    pass


def _plain(html: str) -> str:
    return unescape(re.sub(r"<[^>]+>", "", html or "")).strip()


class WordPressClient:
    def __init__(
        self, account: ConnectorAccount, transport: httpx.BaseTransport | None = None
    ) -> None:
        if account.mode != "live":
            raise WordPressError("This site is in simulation mode; connect it live to use it")
        credentials = secrets(account)
        token = b64encode(
            f"{credentials['username']}:{credentials['application_password']}".encode()
        ).decode()
        self.client = httpx.Client(
            base_url=account.base_url.rstrip("/") + "/wp-json",
            timeout=TIMEOUT,
            transport=transport,
            headers={"Authorization": f"Basic {token}", "User-Agent": "Kiko/1.0"},
        )

    def _call(self, method: str, path: str, **kwargs) -> object:
        try:
            response = self.client.request(method, path, **kwargs)
        except httpx.HTTPError as error:
            raise WordPressError("The site is unreachable") from error
        if response.status_code == 401:
            raise WordPressError("The site refused the credentials")
        if response.status_code >= 400:
            raise WordPressError(f"The site refused the request ({response.status_code})")
        return response.json() if response.content else {}

    def close(self) -> None:
        self.client.close()

    # --- content ---------------------------------------------------------------------

    def posts(self, status: str = "any", search: str | None = None, limit: int = 20) -> list[dict]:
        params: dict[str, object] = {"per_page": limit, "status": status, "context": "edit"}
        if search:
            params["search"] = search
        items = self._call("GET", "/wp/v2/posts", params=params)
        return [
            {
                "id": p["id"],
                "title": _plain(
                    (p.get("title") or {}).get("raw") or (p.get("title") or {}).get("rendered", "")
                ),
                "status": p.get("status"),
                "link": p.get("link"),
                "modified": p.get("modified"),
            }
            for p in items  # type: ignore[union-attr]
        ]

    def create_draft(self, title: str, content: str, excerpt: str = "") -> dict:
        post = self._call(
            "POST",
            "/wp/v2/posts",
            json={"title": title, "content": content, "excerpt": excerpt, "status": "draft"},
        )
        return {"id": post["id"], "status": post.get("status"), "link": post.get("link")}  # type: ignore[index]

    def seo_check(self, limit: int = 20) -> list[dict]:
        """Simple on-page checks for published posts: title length, excerpt, content length."""
        items = self._call("GET", "/wp/v2/posts", params={"per_page": limit, "status": "publish"})
        results = []
        for post in items:  # type: ignore[union-attr]
            title = _plain((post.get("title") or {}).get("rendered", ""))
            text = _plain((post.get("content") or {}).get("rendered", ""))
            excerpt = _plain((post.get("excerpt") or {}).get("rendered", ""))
            issues = []
            if not 30 <= len(title) <= 65:
                issues.append(f"título com {len(title)} caracteres (ideal 30–65)")
            if not excerpt:
                issues.append("sem resumo (meta description)")
            if len(text.split()) < 300:
                issues.append(f"texto curto ({len(text.split())} palavras)")
            results.append(
                {"id": post["id"], "title": title, "link": post.get("link"), "issues": issues}
            )
        return results

    # --- WooCommerce -------------------------------------------------------------------

    def orders(self, status: str = "processing", limit: int = 20) -> list[dict]:
        items = self._call("GET", "/wc/v3/orders", params={"status": status, "per_page": limit})
        return [
            {
                "id": o["id"],
                "number": o.get("number"),
                "status": o.get("status"),
                "total": o.get("total"),
                "currency": o.get("currency"),
                "customer": " ".join(
                    filter(
                        None,
                        [
                            (o.get("billing") or {}).get("first_name"),
                            (o.get("billing") or {}).get("last_name"),
                        ],
                    )
                ),
                "created": o.get("date_created"),
            }
            for o in items  # type: ignore[union-attr]
        ]

    def low_stock(self, threshold: int = 5, limit: int = 50) -> list[dict]:
        items = self._call(
            "GET", "/wc/v3/products", params={"per_page": limit, "stock_status": "instock"}
        )
        low = []
        for product in items:  # type: ignore[union-attr]
            quantity = product.get("stock_quantity")
            if product.get("manage_stock") and quantity is not None and quantity <= threshold:
                low.append(
                    {
                        "id": product["id"],
                        "name": product.get("name"),
                        "sku": product.get("sku"),
                        "stock": quantity,
                    }
                )
        return low

    def update_stock(self, product_id: int, quantity: int) -> dict:
        product = self._call(
            "PUT",
            f"/wc/v3/products/{int(product_id)}",
            json={"manage_stock": True, "stock_quantity": int(quantity)},
        )
        return {"id": product["id"], "stock": product.get("stock_quantity")}  # type: ignore[index]
