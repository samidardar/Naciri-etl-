"""
Tests for Pydantic schema validation.

Ensures data integrity for the ETL pipeline — price parsing,
stock parsing, edge cases, and completeness.
"""

from datetime import date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.transformation.schemas import ArticleRow, DailyArticleData


class TestArticleRow:
    """Tests for single article row validation."""

    def test_valid_article_basic(self):
        """Minimal valid article with required fields only."""
        article = ArticleRow(
            article_sku="AUX-001",
            article_name="Pommes Golden",
            daily_price="2.50",
        )
        assert article.article_sku == "AUX-001"
        assert article.daily_price == Decimal("2.50")
        assert article.extraction_date == date.today()

    def test_valid_article_full(self):
        """Full article with all fields populated."""
        article = ArticleRow(
            article_sku="AUX-002",
            article_name="Carottes Bio",
            daily_price="1.80",
            category="Légumes",
            supplier="Ferme du Nord",
            stock_level=500,
            unit="kg",
            brand="Bio Local",
            subcategory="Racines",
            origin="France",
            vat_rate="5.5",
            barcode="3760001234567",
        )
        assert article.category == "Légumes"
        assert article.stock_level == 500

    def test_price_european_format(self):
        """French comma-decimal price format: '12,50 €'."""
        article = ArticleRow(
            article_sku="AUX-003",
            article_name="Fromage",
            daily_price="12,50 €",
        )
        assert article.daily_price == Decimal("12.50")

    def test_price_with_euro_symbol(self):
        """Price with euro symbol and spaces."""
        article = ArticleRow(
            article_sku="AUX-004",
            article_name="Beurre",
            daily_price="  3,99 EUR  ",
        )
        assert article.daily_price == Decimal("3.99")

    def test_price_with_non_breaking_space(self):
        """French number format with non-breaking space: '1 250,00'."""
        article = ArticleRow(
            article_sku="AUX-005",
            article_name="Article Cher",
            daily_price="1\u202f250,00",
        )
        assert article.daily_price == Decimal("1250.00")

    def test_stock_with_spaces(self):
        """Stock level with thousand separator spaces."""
        article = ArticleRow(
            article_sku="AUX-006",
            article_name="Sel",
            daily_price="0.50",
            stock_level="1 200",
        )
        assert article.stock_level == 1200

    def test_stock_none(self):
        """Stock level can be None."""
        article = ArticleRow(
            article_sku="AUX-007",
            article_name="Huile",
            daily_price="5.00",
            stock_level=None,
        )
        assert article.stock_level is None

    def test_extra_fields_captured(self):
        """Extra fields from unexpected dashboard columns are captured."""
        article = ArticleRow(
            article_sku="AUX-008",
            article_name="Miel",
            daily_price="8.00",
            extra_fields={"promotion": "20%", "lot_size": "12"},
        )
        assert article.extra_fields["promotion"] == "20%"
        assert article.extra_fields["lot_size"] == "12"

    def test_missing_required_field_raises(self):
        """Missing required fields should raise ValidationError."""
        with pytest.raises(ValidationError):
            ArticleRow(
                article_sku="AUX-009",
                # article_name is missing
                daily_price="1.00",
            )

    def test_invalid_price_raises(self):
        """Non-numeric price should raise ValidationError."""
        with pytest.raises((ValidationError, Exception)):
            ArticleRow(
                article_sku="AUX-010",
                article_name="Test",
                daily_price="not_a_price",
            )


class TestDailyArticleData:
    """Tests for the root extraction schema."""

    def test_valid_extraction(self):
        """Valid extraction with multiple articles."""
        data = DailyArticleData(
            articles=[
                ArticleRow(
                    article_sku="AUX-001",
                    article_name="Pommes",
                    daily_price="2.50",
                ),
                ArticleRow(
                    article_sku="AUX-002",
                    article_name="Poires",
                    daily_price="3.00",
                ),
            ],
            total_articles_on_dashboard=2,
        )
        assert len(data.articles) == 2
        assert data.total_articles_on_dashboard == 2

    def test_empty_articles_valid(self):
        """Empty article list is technically valid (dashboard could be empty)."""
        data = DailyArticleData(articles=[])
        assert len(data.articles) == 0

    def test_to_excel_rows(self):
        """Verify conversion to Excel row format for Graph API."""
        data = DailyArticleData(
            articles=[
                ArticleRow(
                    article_sku="AUX-001",
                    article_name="Pommes",
                    daily_price="2.50",
                    category="Fruits",
                ),
            ]
        )
        rows = data.to_excel_rows()
        assert len(rows) == 1
        assert rows[0][0] == "AUX-001"  # SKU
        assert rows[0][1] == "Pommes"  # Name
        assert rows[0][2] == "2.50"  # Price as string
        assert rows[0][3] == "Fruits"  # Category

    def test_extraction_timestamp_auto_set(self):
        """Extraction timestamp should auto-populate."""
        data = DailyArticleData(articles=[])
        assert isinstance(data.extraction_timestamp, datetime)
