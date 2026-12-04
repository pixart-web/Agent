"""LinkedIn, TikTok and Google Ads providers for the Marketing Autopilot.

Each is off until its integration flag is set and credentials exist; until then accounts and
campaigns use the local simulation provider. The calls follow each platform's public REST API:
- LinkedIn Posts API (`POST /rest/posts`, `LinkedIn-Version` header);
- TikTok Content Posting API (photo posts: `POST /v2/post/publish/content/init/`);
- Google Ads API (`customers/{id}/campaignBudgets:mutate`, `campaigns:mutate`, `googleAds:search`).
"""

from datetime import datetime
from decimal import Decimal
from urllib.parse import quote

import httpx

from app.autopilot.providers import AdCampaignPayload, PostPayload, ProviderError, PublishResult
from app.core.config import Settings

TIMEOUT = 30


def _json(response: httpx.Response, what: str) -> dict:
    if response.status_code >= 400:
        try:
            detail = response.json()
        except ValueError:
            detail = response.text[:200]
        message = str(detail.get("message") if isinstance(detail, dict) else detail)[:200]
        raise ProviderError(f"{what} refused the request ({response.status_code}): {message}")
    if not response.content:
        return {}
    body = response.json()
    return body if isinstance(body, dict) else {}


class LinkedInSocialProvider:
    name = "linkedin"

    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self.base = settings.linkedin_api_base_url.rstrip("/")
        self.version = settings.linkedin_api_version
        self.transport = transport

    def _client(self, token: str) -> httpx.Client:
        return httpx.Client(
            timeout=TIMEOUT,
            transport=self.transport,
            headers={
                "Authorization": f"Bearer {token}",
                "LinkedIn-Version": self.version,
                "X-Restli-Protocol-Version": "2.0.0",
            },
        )

    def publish(self, payload: PostPayload, token: str | None) -> PublishResult:
        if not token:
            raise ProviderError("The account has no access token; reconnect it")
        author = payload.account_external_id
        if not author.startswith("urn:li:"):
            author = f"urn:li:organization:{author}"
        body: dict[str, object] = {
            "author": author,
            "commentary": payload.text[:3_000],
            "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED"},
            "lifecycleState": "PUBLISHED",
        }
        if payload.link:
            body["content"] = {"article": {"source": payload.link, "title": payload.text[:200]}}
        with self._client(token) as client:
            response = client.post(f"{self.base}/rest/posts", json=body)
        _json(response, "LinkedIn")
        post_urn = response.headers.get("x-restli-id") or response.headers.get("x-linkedin-id")
        if not post_urn:
            raise ProviderError("LinkedIn did not return the post id")
        return PublishResult(post_urn, f"https://www.linkedin.com/feed/update/{post_urn}")

    def metrics(
        self, platform: str, external_id: str, published_at: datetime, token: str | None
    ) -> dict[str, float]:
        if not token:
            raise ProviderError("The account has no access token; reconnect it")
        with self._client(token) as client:
            response = client.get(f"{self.base}/rest/socialActions/{quote(external_id, safe='')}")
        body = _json(response, "LinkedIn")
        likes = float((body.get("likesSummary") or {}).get("totalLikes", 0))
        comments = float((body.get("commentsSummary") or {}).get("aggregatedTotalComments", 0))
        return {"engagement": likes + comments}


class TikTokSocialProvider:
    name = "tiktok"

    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self.base = settings.tiktok_api_base_url.rstrip("/")
        self.transport = transport

    def publish(self, payload: PostPayload, token: str | None) -> PublishResult:
        if not token:
            raise ProviderError("The account has no access token; reconnect it")
        if not payload.media_urls:
            raise ProviderError("TikTok requires at least one image")
        body = {
            "post_info": {
                "title": payload.text[:90],
                "description": payload.text[:4_000],
                "privacy_level": "PUBLIC_TO_EVERYONE",
                "disable_comment": False,
                "auto_add_music": True,
            },
            "source_info": {
                "source": "PULL_FROM_URL",
                "photo_cover_index": 0,
                "photo_images": list(payload.media_urls[:35]),
            },
            "post_mode": "DIRECT_POST",
            "media_type": "PHOTO",
        }
        with httpx.Client(timeout=TIMEOUT, transport=self.transport) as client:
            response = client.post(
                f"{self.base}/v2/post/publish/content/init/",
                json=body,
                headers={"Authorization": f"Bearer {token}"},
            )
        data = _json(response, "TikTok")
        error = data.get("error") or {}
        if isinstance(error, dict) and error.get("code") not in (None, "ok"):
            raise ProviderError(f"TikTok refused the post: {error.get('message', '')[:200]}")
        publish_id = str((data.get("data") or {}).get("publish_id") or "")
        if not publish_id:
            raise ProviderError("TikTok did not return a publish id")
        return PublishResult(publish_id, "")

    def metrics(
        self, platform: str, external_id: str, published_at: datetime, token: str | None
    ) -> dict[str, float]:
        # Per-post insights need the Display API video id, available once TikTok finishes
        # processing; until then report nothing rather than invent numbers.
        return {}


class GoogleAdsProvider:
    """Campaigns are created PAUSED with their own daily budget; activation and budget changes
    stay manager decisions in Ads Manager, exactly like the Meta provider."""

    name = "google_ads"

    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        if (
            not settings.google_ads_customer_id
            or settings.google_ads_developer_token is None
            or settings.google_ads_access_token is None
        ):
            raise ProviderError("No Google Ads account is configured")
        self.base = settings.google_ads_api_base_url.rstrip("/")
        self.version = settings.google_ads_api_version
        self.customer = settings.google_ads_customer_id.replace("-", "")
        self.headers = {
            "Authorization": f"Bearer {settings.google_ads_access_token.get_secret_value()}",
            "developer-token": settings.google_ads_developer_token.get_secret_value(),
        }
        if settings.google_ads_login_customer_id:
            self.headers["login-customer-id"] = settings.google_ads_login_customer_id.replace(
                "-", ""
            )
        self.transport = transport

    def _post(self, path: str, body: dict) -> dict:
        with httpx.Client(
            timeout=TIMEOUT, transport=self.transport, headers=self.headers
        ) as client:
            response = client.post(
                f"{self.base}/{self.version}/customers/{self.customer}/{path}", json=body
            )
        return _json(response, "Google Ads")

    @staticmethod
    def _micros(value: Decimal) -> str:
        return str(int(value * 1_000_000))

    def create_campaign(self, payload: AdCampaignPayload) -> str:
        budget = self._post(
            "campaignBudgets:mutate",
            {
                "operations": [
                    {
                        "create": {
                            "name": f"{payload.name} — orçamento Kiko",
                            "amountMicros": self._micros(payload.daily_budget),
                            "deliveryMethod": "STANDARD",
                            "explicitlyShared": False,
                        }
                    }
                ]
            },
        )
        budget_name = str(((budget.get("results") or [{}])[0]).get("resourceName") or "")
        if not budget_name:
            raise ProviderError("Google Ads did not create the budget")
        campaign = self._post(
            "campaigns:mutate",
            {
                "operations": [
                    {
                        "create": {
                            "name": payload.name,
                            "status": "PAUSED",
                            "advertisingChannelType": "SEARCH",
                            "campaignBudget": budget_name,
                            "manualCpc": {},
                            "containsEuPoliticalAdvertising": (
                                "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING"
                            ),
                            "networkSettings": {
                                "targetGoogleSearch": True,
                                "targetSearchNetwork": False,
                                "targetContentNetwork": False,
                            },
                        }
                    }
                ]
            },
        )
        name = str(((campaign.get("results") or [{}])[0]).get("resourceName") or "")
        if not name:
            raise ProviderError("Google Ads did not create the campaign")
        return name

    def set_status(self, external_id: str, active: bool) -> None:
        self._post(
            "campaigns:mutate",
            {
                "operations": [
                    {
                        "update": {
                            "resourceName": external_id,
                            "status": "ENABLED" if active else "PAUSED",
                        },
                        "updateMask": "status",
                    }
                ]
            },
        )

    def _budget_of(self, external_id: str) -> str:
        rows = (
            self._post(
                "googleAds:search",
                {
                    "query": (
                        "SELECT campaign.campaign_budget FROM campaign WHERE "
                        f"campaign.resource_name = '{external_id}'"
                    )
                },
            ).get("results")
            or []
        )
        budget = str(((rows[0] if rows else {}).get("campaign") or {}).get("campaignBudget") or "")
        if not budget:
            raise ProviderError("Google Ads campaign budget was not found")
        return budget

    def set_daily_budget(self, external_id: str, daily_budget: Decimal) -> None:
        self._post(
            "campaignBudgets:mutate",
            {
                "operations": [
                    {
                        "update": {
                            "resourceName": self._budget_of(external_id),
                            "amountMicros": self._micros(daily_budget),
                        },
                        "updateMask": "amount_micros",
                    }
                ]
            },
        )

    def insights(
        self, external_id: str, daily_budget: Decimal, started_at: datetime
    ) -> dict[str, float]:
        rows = (
            self._post(
                "googleAds:search",
                {
                    "query": (
                        "SELECT metrics.impressions, metrics.clicks, metrics.conversions, "
                        "metrics.cost_micros FROM campaign WHERE campaign.resource_name = "
                        f"'{external_id}' "
                        "AND segments.date DURING LAST_30_DAYS"
                    )
                },
            ).get("results")
            or []
        )
        totals = {"impressions": 0.0, "clicks": 0.0, "conversions": 0.0, "spend": 0.0}
        for row in rows:
            metrics = row.get("metrics") or {}
            totals["impressions"] += float(metrics.get("impressions", 0))
            totals["clicks"] += float(metrics.get("clicks", 0))
            totals["conversions"] += float(metrics.get("conversions", 0))
            totals["spend"] += float(metrics.get("costMicros", 0)) / 1_000_000
        totals["reach"] = totals["impressions"]
        return totals
