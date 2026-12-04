"""Publishing and advertising providers for the Marketing Autopilot.

`simulation` keeps everything on this machine: publishing returns a local reference and
metrics are generated deterministically from the post id and its age, so dashboards and
recommendations can be exercised end to end. Every simulated result is labelled as such
(`source="simulation"`, permalinks under `simulation://`).

`meta` talks to the public Meta Graph / Marketing API with a page (or ads) access token. It
is only built when `META_INTEGRATION_ENABLED` is true; Kiko never activates a paid campaign
or changes a budget without a recorded human approval (enforced in the service, not here).
"""

import hashlib
import math
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

import httpx

from app.core.config import Settings
from app.core.time import utc_now

TIMEOUT_SECONDS = 15.0

# Meta's outcome-based objectives (ODAX)
META_OBJECTIVES = {
    "awareness": "OUTCOME_AWARENESS",
    "traffic": "OUTCOME_TRAFFIC",
    "engagement": "OUTCOME_ENGAGEMENT",
    "leads": "OUTCOME_LEADS",
    "sales": "OUTCOME_SALES",
    "app_promotion": "OUTCOME_APP_PROMOTION",
}


class ProviderError(Exception):
    """A provider refused or failed the request; the message is safe to show."""


@dataclass(frozen=True)
class PostPayload:
    platform: str
    account_external_id: str
    text: str
    media_urls: tuple[str, ...]
    link: str | None = None


@dataclass(frozen=True)
class PublishResult:
    external_id: str
    permalink: str


@dataclass(frozen=True)
class AdCampaignPayload:
    name: str
    objective: str
    daily_budget: Decimal
    currency: str


class SocialProvider(Protocol):
    name: str

    def publish(self, payload: PostPayload, token: str | None) -> PublishResult: ...

    def metrics(
        self, platform: str, external_id: str, published_at: datetime, token: str | None
    ) -> dict[str, float]: ...


class AdsProvider(Protocol):
    name: str

    def create_campaign(self, payload: AdCampaignPayload) -> str: ...

    def set_status(self, external_id: str, active: bool) -> None: ...

    def set_daily_budget(self, external_id: str, daily_budget: Decimal) -> None: ...

    def insights(
        self, external_id: str, daily_budget: Decimal, started_at: datetime
    ) -> dict[str, float]: ...


def _seed(value: str) -> int:
    return int(hashlib.sha256(value.encode()).hexdigest()[:8], 16)


class SimulationSocialProvider:
    name = "simulation"

    def publish(self, payload: PostPayload, token: str | None) -> PublishResult:
        if payload.platform == "instagram" and not payload.media_urls:
            raise ProviderError("Instagram requires at least one image or video")
        if not payload.text.strip() and not payload.media_urls:
            raise ProviderError("The post has no text or media")
        digest = hashlib.sha256(
            f"{payload.account_external_id}:{payload.text}:{utc_now().isoformat()}".encode()
        ).hexdigest()[:16]
        external_id = f"sim_{digest}"
        return PublishResult(
            external_id=external_id,
            permalink=f"simulation://{payload.platform}/{payload.account_external_id}/{external_id}",
        )

    def metrics(
        self, platform: str, external_id: str, published_at: datetime, token: str | None
    ) -> dict[str, float]:
        hours = max((utc_now() - published_at).total_seconds() / 3600, 0.0)
        growth = 1 - math.exp(-hours / 18)  # most reach arrives in the first day
        seed = _seed(external_id)
        audience = 400 + seed % 2600
        reach = round(audience * growth)
        impressions = round(reach * (1.15 + (seed % 40) / 100))
        engagement = round(reach * (0.02 + (seed % 60) / 1000))
        clicks = round(engagement * (0.25 + (seed % 30) / 100))
        conversions = round(clicks * (0.03 + (seed % 7) / 100))
        return {
            "reach": float(reach),
            "impressions": float(impressions),
            "engagement": float(engagement),
            "clicks": float(clicks),
            "conversions": float(conversions),
        }


class SimulationAdsProvider:
    name = "simulation"

    def create_campaign(self, payload: AdCampaignPayload) -> str:
        return (
            "simcamp_"
            + hashlib.sha256(f"{payload.name}:{utc_now().isoformat()}".encode()).hexdigest()[:14]
        )

    def set_status(self, external_id: str, active: bool) -> None:
        return None

    def set_daily_budget(self, external_id: str, daily_budget: Decimal) -> None:
        return None

    def insights(
        self, external_id: str, daily_budget: Decimal, started_at: datetime
    ) -> dict[str, float]:
        days = max((utc_now() - started_at).total_seconds() / 86400, 0.0)
        spend = float(daily_budget) * days
        seed = _seed(external_id)
        cpm = 4.0 + (seed % 600) / 100  # € per 1000 impressions
        impressions = spend / cpm * 1000 if cpm else 0.0
        reach = impressions / (1.3 + (seed % 50) / 100)
        clicks = impressions * (0.008 + (seed % 15) / 1000)
        conversions = clicks * (0.02 + (seed % 8) / 100)
        return {
            "spend": round(spend, 2),
            "impressions": round(impressions),
            "reach": round(reach),
            "clicks": round(clicks),
            "conversions": round(conversions),
        }


class MetaGraphClient:
    """Small Graph API client. `transport` lets tests use a mock of the documented endpoints."""

    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        base = settings.meta_graph_base_url.rstrip("/")
        self.base = f"{base}/{settings.meta_graph_version}"
        self.transport = transport

    def request(
        self, method: str, path: str, token: str, data: dict[str, object] | None = None
    ) -> dict[str, object]:
        try:
            with httpx.Client(timeout=TIMEOUT_SECONDS, transport=self.transport) as client:
                response = client.request(
                    method,
                    f"{self.base}/{path.lstrip('/')}",
                    params={"access_token": token} if method == "GET" else None,
                    data={**(data or {}), "access_token": token} if method != "GET" else None,
                )
        except httpx.HTTPError as error:
            raise ProviderError("Meta could not be reached") from error
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code >= 400:
            message = ""
            if isinstance(body, dict) and isinstance(body.get("error"), dict):
                message = str(body["error"].get("message", ""))[:300]
            raise ProviderError(f"Meta refused the request ({response.status_code}) {message}")
        return body if isinstance(body, dict) else {}


class MetaSocialProvider:
    name = "meta"

    def __init__(self, client: MetaGraphClient) -> None:
        self.client = client

    def publish(self, payload: PostPayload, token: str | None) -> PublishResult:
        if not token:
            raise ProviderError("The account has no access token; reconnect it")
        if payload.platform == "facebook":
            if payload.media_urls:
                body = self.client.request(
                    "POST",
                    f"{payload.account_external_id}/photos",
                    token,
                    {"url": payload.media_urls[0], "caption": payload.text},
                )
                post_id = str(body.get("post_id") or body.get("id") or "")
            else:
                data: dict[str, object] = {"message": payload.text}
                if payload.link:
                    data["link"] = payload.link
                body = self.client.request(
                    "POST", f"{payload.account_external_id}/feed", token, data
                )
                post_id = str(body.get("id") or "")
            if not post_id:
                raise ProviderError("Meta did not return a post id")
            return PublishResult(post_id, f"https://www.facebook.com/{post_id}")
        if not payload.media_urls:
            raise ProviderError("Instagram requires at least one image or video")
        container = self.client.request(
            "POST",
            f"{payload.account_external_id}/media",
            token,
            {"image_url": payload.media_urls[0], "caption": payload.text},
        )
        creation_id = str(container.get("id") or "")
        if not creation_id:
            raise ProviderError("Meta did not create the media container")
        published = self.client.request(
            "POST",
            f"{payload.account_external_id}/media_publish",
            token,
            {"creation_id": creation_id},
        )
        media_id = str(published.get("id") or "")
        if not media_id:
            raise ProviderError("Meta did not publish the media")
        details = self.client.request("GET", f"{media_id}?fields=permalink", token)
        return PublishResult(media_id, str(details.get("permalink") or ""))

    def metrics(
        self, platform: str, external_id: str, published_at: datetime, token: str | None
    ) -> dict[str, float]:
        if not token:
            raise ProviderError("The account has no access token; reconnect it")
        names = (
            "post_impressions,post_impressions_unique,post_clicks"
            if platform == "facebook"
            else "impressions,reach,total_interactions"
        )
        body = self.client.request("GET", f"{external_id}/insights?metric={names}", token)
        mapping = {
            "post_impressions": "impressions",
            "post_impressions_unique": "reach",
            "post_clicks": "clicks",
            "impressions": "impressions",
            "reach": "reach",
            "total_interactions": "engagement",
        }
        values: dict[str, float] = {}
        for item in body.get("data", []) if isinstance(body.get("data"), list) else []:
            key = mapping.get(str(item.get("name")))
            points = item.get("values") or []
            if key and points and isinstance(points[-1], dict):
                try:
                    values[key] = float(points[-1].get("value") or 0)
                except (TypeError, ValueError):
                    continue
        return values


class MetaAdsProvider:
    name = "meta"

    def __init__(self, client: MetaGraphClient, ad_account_id: str, token: str) -> None:
        self.client = client
        self.account = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        self.token = token

    def create_campaign(self, payload: AdCampaignPayload) -> str:
        body = self.client.request(
            "POST",
            f"{self.account}/campaigns",
            self.token,
            {
                "name": payload.name,
                "objective": META_OBJECTIVES[payload.objective],
                "status": "PAUSED",  # never created live
                "special_ad_categories": "[]",
                "daily_budget": str(int(payload.daily_budget * 100)),  # minor units
            },
        )
        campaign_id = str(body.get("id") or "")
        if not campaign_id:
            raise ProviderError("Meta did not return a campaign id")
        return campaign_id

    def set_status(self, external_id: str, active: bool) -> None:
        self.client.request(
            "POST", external_id, self.token, {"status": "ACTIVE" if active else "PAUSED"}
        )

    def set_daily_budget(self, external_id: str, daily_budget: Decimal) -> None:
        self.client.request(
            "POST", external_id, self.token, {"daily_budget": str(int(daily_budget * 100))}
        )

    def insights(
        self, external_id: str, daily_budget: Decimal, started_at: datetime
    ) -> dict[str, float]:
        body = self.client.request(
            "GET",
            f"{external_id}/insights?fields=spend,impressions,reach,clicks,actions",
            self.token,
        )
        rows = body.get("data") if isinstance(body.get("data"), list) else []
        if not rows:
            return {}
        row = rows[0]
        values: dict[str, float] = {}
        for key in ("spend", "impressions", "reach", "clicks"):
            try:
                values[key] = float(row.get(key) or 0)
            except (TypeError, ValueError):
                continue
        conversions = 0.0
        for action in row.get("actions") or []:
            if str(action.get("action_type", "")).startswith(("offsite_conversion", "lead")):
                conversions += float(action.get("value") or 0)
        values["conversions"] = conversions
        return values


def social_provider(
    provider: str, settings: Settings, transport: httpx.BaseTransport | None = None
) -> SocialProvider:
    from app.autopilot.networks import LinkedInSocialProvider, TikTokSocialProvider  # noqa: PLC0415

    if provider == "linkedin":
        if not settings.linkedin_integration_enabled:
            raise ProviderError("The LinkedIn integration is disabled on this installation")
        return LinkedInSocialProvider(settings, transport)
    if provider == "tiktok":
        if not settings.tiktok_integration_enabled:
            raise ProviderError("The TikTok integration is disabled on this installation")
        return TikTokSocialProvider(settings, transport)
    if provider == "meta":
        if not settings.meta_integration_enabled:
            raise ProviderError("The Meta integration is disabled on this installation")
        return MetaSocialProvider(MetaGraphClient(settings, transport))
    return SimulationSocialProvider()


def ads_provider(
    provider: str, settings: Settings, transport: httpx.BaseTransport | None = None
) -> AdsProvider:
    if provider == "google_ads":
        from app.autopilot.networks import GoogleAdsProvider  # noqa: PLC0415

        if not settings.google_ads_integration_enabled:
            raise ProviderError("The Google Ads integration is disabled on this installation")
        return GoogleAdsProvider(settings, transport)
    if provider == "meta":
        if not settings.meta_integration_enabled:
            raise ProviderError("The Meta integration is disabled on this installation")
        if not settings.meta_ad_account_id or settings.meta_ads_access_token is None:
            raise ProviderError("No Meta ad account is configured")
        return MetaAdsProvider(
            MetaGraphClient(settings, transport),
            settings.meta_ad_account_id,
            settings.meta_ads_access_token.get_secret_value(),
        )
    return SimulationAdsProvider()
