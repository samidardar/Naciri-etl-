"""
Pydantic schemas for strict data validation.

Every field on the dashboard MUST be captured. The `extra_fields` dict
acts as a catch-all to ensure unexpected/new columns are never silently dropped.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator


class ArticleRow(BaseModel):
    """Schema for a single article row extracted from the dashboard.

    All known fields are explicitly typed. The extra_fields dict captures
    any additional columns the LLM finds that aren't in the schema,
    ensuring zero data loss.
    """

    article_sku: str = Field(..., description="Unique article SKU/reference code")
    article_name: str = Field(..., description="Full article name/description")
    daily_price: Decimal = Field(
        ..., description="Current price (use Decimal for financial precision)"
    )
    category: str | None = Field(default=None, description="Article category")
    supplier: str | None = Field(default=None, description="Supplier name")
    stock_level: int | None = Field(default=None, description="Current stock quantity")
    unit: str | None = Field(default=None, description="Unit of measurement (kg, L, pcs, etc.)")
    brand: str | None = Field(default=None, description="Article brand")
    subcategory: str | None = Field(default=None, description="Article subcategory")
    origin: str | None = Field(default=None, description="Country/region of origin")
    vat_rate: Decimal | None = Field(default=None, description="VAT rate percentage")
    barcode: str | None = Field(default=None, description="EAN/barcode")
    last_updated: str | None = Field(
        default=None, description="Last update timestamp from dashboard"
    )
    extra_fields: dict[str, str] | None = Field(
        default=None,
        description=(
            "Catch-all for ANY additional columns found on the dashboard "
            "that are not covered by the fields above. "
            "Key = column name, Value = cell value as string. "
            "IMPORTANT: Do NOT leave out any data — if you see a column "
            "not listed above, put it here."
        ),
    )
    extraction_date: date = Field(
        default_factory=date.today,
        description="Date of extraction (auto-set to today)",
    )

    @field_validator("daily_price", mode="before")
    @classmethod
    def parse_price(cls, v: str | float | int | Decimal) -> Decimal:
        """Handle various price formats: '12,50', '12.50', 12.5, etc."""
        if isinstance(v, str):
            # Handle European comma decimal format
            v = v.replace("\u202f", "").replace("\xa0", "").replace(" ", "")
            v = v.replace("€", "").replace("EUR", "").strip()
            v = v.replace(",", ".")
        return Decimal(str(v))

    @field_validator("stock_level", mode="before")
    @classmethod
    def parse_stock(cls, v: str | int | None) -> int | None:
        """Handle stock formats: '1 200', '1,200', '1200'."""
        if v is None:
            return None
        if isinstance(v, str):
            v = v.replace("\u202f", "").replace("\xa0", "").replace(" ", "").replace(",", "")
            if not v:
                return None
            return int(v)
        return int(v)


class DailyArticleData(BaseModel):
    """Root schema for the full daily extraction."""

    articles: list[ArticleRow] = Field(
        ..., description="ALL article rows from the dashboard — do not skip any"
    )
    extraction_timestamp: datetime = Field(
        default_factory=datetime.now,
        description="Timestamp of this extraction run",
    )
    total_articles_on_dashboard: int | None = Field(
        default=None,
        description=(
            "The total number of articles shown on the dashboard "
            "(e.g., from a 'Showing X of Y' indicator). "
            "Used to verify extraction completeness."
        ),
    )

    def to_excel_rows(self) -> list[list[str | int | float | None]]:
        """Convert validated data to row format for Graph API.

        Returns a list of rows, where each row is a list of cell values.
        """
        rows = []
        for article in self.articles:
            row = [
                article.article_sku,
                article.article_name,
                str(article.daily_price),
                article.category,
                article.supplier,
                article.stock_level,
                article.unit,
                article.brand,
                article.subcategory,
                article.origin,
                str(article.vat_rate) if article.vat_rate else None,
                article.barcode,
                article.last_updated,
                str(article.extraction_date),
                # Flatten extra_fields into a JSON string if present
                str(article.extra_fields) if article.extra_fields else None,
            ]
            rows.append(row)
        return rows
