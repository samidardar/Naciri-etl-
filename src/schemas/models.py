from __future__ import annotations

from datetime import date
from typing import List, Optional

from pydantic import BaseModel, field_validator, model_validator
from typing_extensions import TypedDict


class DailyArticleData(BaseModel):
    """A single article row extracted from the dashboard pricing table."""

    article_sku: str
    article_name: str
    daily_price: float
    currency: str
    extraction_date: date = None  # type: ignore[assignment]

    @field_validator("article_sku", mode="before")
    @classmethod
    def validate_sku(cls, v: str) -> str:
        v = str(v).strip()
        if len(v) < 2:
            raise ValueError(f"article_sku too short: '{v}' (min 2 chars)")
        if "\n" in v or "\r" in v:
            raise ValueError("article_sku must not contain newline characters")
        return v

    @field_validator("article_name", mode="before")
    @classmethod
    def validate_name(cls, v: str) -> str:
        v = str(v).strip()
        if not v:
            raise ValueError("article_name must not be empty")
        return v

    @field_validator("daily_price", mode="before")
    @classmethod
    def validate_price(cls, v) -> float:
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"daily_price must be numeric, got: {v!r}")
        if v <= 0:
            raise ValueError(f"daily_price must be > 0, got: {v}")
        if v >= 1_000_000:
            raise ValueError(f"daily_price must be < 1,000,000, got: {v}")
        return v

    @field_validator("currency", mode="before")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        v = str(v).strip().upper()
        if len(v) != 3 or not v.isalpha():
            raise ValueError(f"currency must be a 3-letter ISO 4217 code, got: '{v}'")
        return v

    @model_validator(mode="after")
    def set_extraction_date(self) -> "DailyArticleData":
        # Always override with today — never trust LLM-provided dates
        self.extraction_date = date.today()
        return self


class ExtractionResult(BaseModel):
    """The full extraction output from Gemini — a list of article rows."""

    articles: List[DailyArticleData]
    total_count: int = 0

    @model_validator(mode="after")
    def validate_and_correct_count(self) -> "ExtractionResult":
        if not self.articles:
            raise ValueError("ExtractionResult must contain at least one article")
        # Auto-correct total_count — LLM approximations are acceptable
        self.total_count = len(self.articles)
        return self


class PipelineState(TypedDict, total=False):
    """LangGraph state — MUST be TypedDict for state diffing to work correctly."""

    html_content: str
    screenshot_bytes: bytes
    extraction_result: Optional[ExtractionResult]
    validation_error: Optional[str]
    retry_count: int
    load_success: bool
    error_message: Optional[str]
