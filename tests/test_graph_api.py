"""
Tests for Graph API payload formatting.

Ensures the data sent to Microsoft Graph API is correctly structured
before making real API calls.
"""

from datetime import date
from decimal import Decimal

from src.transformation.schemas import ArticleRow, DailyArticleData


class TestGraphAPIPayload:
    """Tests for Excel row formatting."""

    def test_row_format_matches_table_columns(self):
        """Each row must have exactly 15 columns matching the Excel table."""
        article = ArticleRow(
            article_sku="AUX-100",
            article_name="Test Article",
            daily_price=Decimal("9.99"),
            category="Test",
            supplier="Test Supplier",
            stock_level=42,
            unit="pcs",
            brand="TestBrand",
            subcategory="SubTest",
            origin="France",
            vat_rate=Decimal("20.0"),
            barcode="1234567890123",
            last_updated="2026-03-22",
            extra_fields={"promo": "10%"},
        )
        data = DailyArticleData(articles=[article])
        rows = data.to_excel_rows()

        assert len(rows) == 1
        row = rows[0]
        # 15 columns: sku, name, price, category, supplier, stock, unit,
        # brand, subcategory, origin, vat, barcode, last_updated, date, extras
        assert len(row) == 15

    def test_null_fields_as_none(self):
        """Optional fields should be None, not empty strings."""
        article = ArticleRow(
            article_sku="AUX-101",
            article_name="Minimal",
            daily_price=Decimal("1.00"),
        )
        data = DailyArticleData(articles=[article])
        rows = data.to_excel_rows()
        row = rows[0]

        # category, supplier, stock, unit, brand, subcategory, origin, vat, barcode, last_updated
        assert row[3] is None  # category
        assert row[4] is None  # supplier
        assert row[5] is None  # stock_level

    def test_multiple_rows_formatting(self):
        """Multiple articles should produce multiple rows."""
        articles = [
            ArticleRow(
                article_sku=f"AUX-{i:03d}",
                article_name=f"Article {i}",
                daily_price=Decimal(str(i * 1.5)),
            )
            for i in range(1, 6)
        ]
        data = DailyArticleData(articles=articles)
        rows = data.to_excel_rows()
        assert len(rows) == 5

    def test_price_precision_preserved(self):
        """Financial precision must be preserved in row output."""
        article = ArticleRow(
            article_sku="AUX-102",
            article_name="Precision Test",
            daily_price=Decimal("12.99"),
        )
        data = DailyArticleData(articles=[article])
        rows = data.to_excel_rows()
        assert rows[0][2] == "12.99"

    def test_extraction_date_in_row(self):
        """Extraction date should be included in row output."""
        article = ArticleRow(
            article_sku="AUX-103",
            article_name="Date Test",
            daily_price=Decimal("5.00"),
        )
        data = DailyArticleData(articles=[article])
        rows = data.to_excel_rows()
        assert rows[0][13] == str(date.today())
