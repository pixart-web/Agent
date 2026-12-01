"""Prompts and structured outputs for the Marketing Autopilot (local model only).

The model writes drafts; it never publishes or spends. Everything it returns is validated
against these schemas and stored as `draft` content or as a job result for human review.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.models.autopilot import MarketingBrand

PROMPT_VERSION = "autopilot-v2"


class GeneratedPiece(BaseModel):
    channel: Literal["instagram", "facebook", "linkedin", "tiktok", "x", "blog", "email"]
    format: Literal["post", "carousel", "story", "reel", "video", "ad", "article", "email"]
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4_000)
    # Required (no default) so the local model always fills them; emptied later for
    # channels without hashtags (email, blog).
    hashtags: list[str] = Field(min_length=1, max_length=15)
    call_to_action: str = Field(min_length=3, max_length=200)
    slides: list[str] = Field(default_factory=list, max_length=10)
    media_brief: str = Field(default="", max_length=1_200)
    day_offset: int = Field(default=0, ge=0, le=60)


class GeneratedContent(BaseModel):
    strategy_summary: str = Field(min_length=1, max_length=2_000)
    pieces: list[GeneratedPiece] = Field(min_length=1, max_length=36)


class Recommendation(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    detail: str = Field(min_length=1, max_length=1_200)
    priority: Literal["high", "medium", "low"]
    metric: str = Field(default="", max_length=60)


class Recommendations(BaseModel):
    summary: str = Field(min_length=1, max_length=1_500)
    recommendations: list[Recommendation] = Field(min_length=1, max_length=8)


class ReportNarrative(BaseModel):
    executive_summary: str = Field(min_length=1, max_length=2_000)
    highlights: list[str] = Field(default_factory=list, max_length=8)
    concerns: list[str] = Field(default_factory=list, max_length=8)
    next_steps: list[str] = Field(default_factory=list, max_length=8)


def _language(brand: MarketingBrand) -> str:
    return "English" if brand.language == "en" else "European Portuguese (pt-PT)"


def brand_context(brand: MarketingBrand) -> str:
    """Permanent brand context given to the model and to the Marketing Agent."""
    rows = [
        ("Brand", brand.name),
        ("Industry", brand.industry),
        ("Description", brand.description),
        ("Tone of voice", brand.tone_of_voice),
        ("Target audience", brand.target_audience),
        ("Products and services", brand.products_services),
        ("Business goals", brand.business_goals),
        ("Communication guidelines", brand.guidelines),
        ("Words to avoid", brand.words_to_avoid),
        ("Default hashtags", " ".join(brand.default_hashtags)),
        ("Colours", ", ".join(brand.colors)),
        ("Website", brand.website),
    ]
    return "\n".join(f"{label}: {value}" for label, value in rows if value)


STUDIO_SYSTEM = """You are the Content Studio of Kiko, a marketing assistant for small businesses.
You write ready-to-review drafts that follow the brand profile exactly: its tone of voice, its
audience, its guidelines and the words it avoids. Never invent prices, discounts, awards,
statistics, testimonials or claims that are not in the brand profile or the brief. If a fact
is needed and missing, write a placeholder in square brackets, e.g. [preço].
Adapt every piece to its channel: Instagram captions with line breaks and up to 15 hashtags;
Facebook a little longer and conversational; LinkedIn professional, few hashtags; stories and
reels short and visual; a carousel has one idea per slide in `slides` (3 to 8 slides).
`media_brief` describes the image or video to produce (composition, subject, colours from
the brand), because images are created by people or other tools, not by you.
Hashtags start with # and have no spaces. The call to action is one short sentence."""


def studio_prompt(
    brand: MarketingBrand,
    brief: str,
    *,
    mode: str,
    channels: list[str],
    formats: list[str],
    variants: int,
    pieces: int,
    days: int,
) -> tuple[str, str]:
    if mode == "editorial_calendar":
        task = (
            f"Create an editorial calendar of {pieces} pieces spread over {days} days. "
            f"Set `day_offset` (0 = first day) so the pieces are spaced sensibly and vary the "
            f"formats and angles. Start with a short content strategy in `strategy_summary`."
        )
    elif variants > 1:
        letters = ", ".join(f"' — {chr(65 + i)}'" for i in range(variants))
        task = (
            f"Create {pieces} distinct pieces, each with {variants} variants that say the same "
            f"thing differently, so the owner can choose. Return {pieces * variants} items in "
            f"`pieces`: the variants of one piece share the same title followed by {letters}. "
            f"Summarise the angle in `strategy_summary`."
        )
    else:
        task = (
            f"Create {pieces} distinct pieces with different angles (for example: the "
            f"product, the people behind it, a practical tip, an invitation). Each piece has "
            f"its own title. Summarise the angle in `strategy_summary`."
        )
    task += (
        " Every piece must have 3 to 10 relevant hashtags (brand hashtags first) and a "
        "short call to action."
    )
    user = (
        f"<brand_profile>\n{brand_context(brand)}\n</brand_profile>\n"
        f"<brief>\n{brief}\n</brief>\n"
        f"Channels to use: {', '.join(channels)}. Formats to use: {', '.join(formats)}.\n"
        f"{task}\nWrite every field in {_language(brand)}."
    )
    return STUDIO_SYSTEM, user


RECOMMENDATION_SYSTEM = """You are the Performance Intelligence analyst of Kiko. You receive
measured marketing results for one brand and recommend concrete improvements. Base every
recommendation only on the numbers given; say which metric it targets. If the data is too
thin (few posts or no spend), say so and recommend how to collect better data. Be specific
and practical for a small business. Do not recommend raising budgets without a measured
reason; budget changes always need the owner's approval."""


def recommendation_prompt(brand: MarketingBrand, summary_json: str) -> tuple[str, str]:
    return RECOMMENDATION_SYSTEM, (
        f"<brand_profile>\n{brand_context(brand)}\n</brand_profile>\n"
        f"<results>\n{summary_json}\n</results>\n"
        f"Give at most 6 recommendations, ordered by expected impact. "
        f"Write every field in {_language(brand)}."
    )


REPORT_SYSTEM = """You write the periodic marketing report of Kiko for a business owner. Use
only the figures provided; do not invent numbers. Plain language, short sentences. If figures
come from the local simulation, say clearly that they are simulated and not real results."""


def report_prompt(brand: MarketingBrand, summary_json: str, simulated: bool) -> tuple[str, str]:
    note = "The figures come from the LOCAL SIMULATION, not from Meta." if simulated else ""
    return REPORT_SYSTEM, (
        f"<brand_profile>\n{brand_context(brand)}\n</brand_profile>\n"
        f"<results>\n{summary_json}\n</results>\n{note}\n"
        f"Write the report fields in {_language(brand)}."
    )
