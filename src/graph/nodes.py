"""
LangGraph node implementations for the ETL pipeline.

Each function is a node in the state graph. Nodes read from and write to
the shared ETLState dict.
"""

from __future__ import annotations

import re

import structlog
from pydantic import ValidationError

from src.config.settings import Settings
from src.extraction.browser import DashboardExtractor
from src.loading.auth import GraphAuthenticator
from src.loading.graph_api import ExcelGraphClient
from src.transformation.llm_extractor import extract_with_gemini
from src.graph.state import ETLState

logger = structlog.get_logger(__name__)

MAX_RETRIES = 3


def _get_settings() -> Settings:
    """Load settings (cached after first call within a run)."""
    return Settings()


# ──────────────────────────────────────────────
# Node 1: Extract — Playwright browser automation
# ──────────────────────────────────────────────
async def extract_node(state: ETLState) -> ETLState:
    """Launch Playwright, login to dashboard, capture HTML + screenshot."""
    logger.info("node_extract_start")
    settings = _get_settings()
    extractor = DashboardExtractor(settings.dashboard)

    try:
        result = await extractor.extract()
        return {
            **state,
            "html_content": result.html_content,
            "screenshot_base64": result.screenshot_base64,
            "page_url": result.page_url,
            "total_items_indicator": result.total_items_indicator,
            "status": "extracting",
            "retry_count": 0,
        }
    except Exception as exc:
        logger.error("extraction_failed", error=str(exc))
        return {
            **state,
            "status": "failed",
            "error_message": f"Extraction failed: {exc}",
        }


# ──────────────────────────────────────────────
# Node 2: Transform — Gemini extraction + Pydantic validation
# ──────────────────────────────────────────────
async def transform_node(state: ETLState) -> ETLState:
    """Pass HTML + screenshot to Gemini 2.5 Flash, validate with Pydantic."""
    logger.info("node_transform_start", retry=state.get("retry_count", 0))
    settings = _get_settings()

    try:
        extracted = await extract_with_gemini(
            html_content=state["html_content"],
            screenshot_base64=state["screenshot_base64"],
            settings=settings.gcp,
        )

        # Completeness check: compare extracted row count vs dashboard indicator
        completeness_issue = _check_completeness(
            extracted_count=len(extracted.articles),
            total_on_dashboard=extracted.total_articles_on_dashboard,
            indicator_text=state.get("total_items_indicator"),
        )

        if completeness_issue:
            logger.warning("completeness_check_failed", issue=completeness_issue)
            return {
                **state,
                "extracted_data": None,
                "validation_error": completeness_issue,
                "status": "transforming",
            }

        logger.info(
            "transformation_successful",
            articles=len(extracted.articles),
        )
        return {
            **state,
            "extracted_data": extracted,
            "validation_error": None,
            "status": "transforming",
        }

    except ValidationError as exc:
        error_msg = str(exc)
        logger.warning("pydantic_validation_failed", errors=error_msg)
        return {
            **state,
            "extracted_data": None,
            "validation_error": error_msg,
            "status": "transforming",
        }
    except Exception as exc:
        logger.error("transformation_failed", error=str(exc))
        return {
            **state,
            "extracted_data": None,
            "validation_error": str(exc),
            "status": "transforming",
        }


def _check_completeness(
    extracted_count: int,
    total_on_dashboard: int | None,
    indicator_text: str | None,
) -> str | None:
    """Verify that extracted row count matches dashboard total.

    Returns an error message if counts don't match, or None if OK.
    """
    expected = total_on_dashboard

    # If Gemini didn't report a total, try parsing from the indicator text
    if expected is None and indicator_text:
        numbers = re.findall(r"\d+", indicator_text.replace(" ", ""))
        if numbers:
            expected = max(int(n) for n in numbers)

    if expected is None:
        logger.info("no_total_indicator_available", extracted=extracted_count)
        return None

    if extracted_count != expected:
        return (
            f"Row count mismatch: extracted {extracted_count} rows "
            f"but dashboard shows {expected} total. "
            f"Re-extract to capture all rows."
        )

    logger.info("completeness_verified", extracted=extracted_count, expected=expected)
    return None


# ──────────────────────────────────────────────
# Node 3: Correction — Feed validation error back to Gemini
# ──────────────────────────────────────────────
async def correction_node(state: ETLState) -> ETLState:
    """Increment retry counter and log the correction attempt."""
    retry_count = state.get("retry_count", 0) + 1
    logger.warning(
        "correction_attempt",
        retry=retry_count,
        max_retries=MAX_RETRIES,
        validation_error=state.get("validation_error"),
    )
    return {
        **state,
        "retry_count": retry_count,
        "status": "transforming",
    }


# ──────────────────────────────────────────────
# Node 4: Load — Append rows to SharePoint Excel via Graph API
# ──────────────────────────────────────────────
async def load_node(state: ETLState) -> ETLState:
    """Send validated data to SharePoint Excel via Microsoft Graph API."""
    logger.info("node_load_start")
    settings = _get_settings()

    extracted_data = state["extracted_data"]
    if not extracted_data:
        return {
            **state,
            "status": "failed",
            "error_message": "No extracted data available for loading",
        }

    try:
        authenticator = GraphAuthenticator(settings.azure)
        client = ExcelGraphClient(authenticator, settings.sharepoint)
        rows = extracted_data.to_excel_rows()

        result = await client.append_rows(rows)

        logger.info(
            "load_successful",
            rows_loaded=len(rows),
            worksheet=settings.sharepoint.worksheet_name,
        )
        return {
            **state,
            "load_result": result,
            "status": "completed",
        }
    except Exception as exc:
        logger.error("load_failed", error=str(exc))
        return {
            **state,
            "status": "failed",
            "error_message": f"Load failed: {exc}",
        }


# ──────────────────────────────────────────────
# Node 5: Error — Log failure and prepare alert
# ──────────────────────────────────────────────
async def error_node(state: ETLState) -> ETLState:
    """Handle terminal pipeline failure."""
    logger.error(
        "pipeline_failed",
        error=state.get("error_message"),
        validation_error=state.get("validation_error"),
        retries_exhausted=state.get("retry_count", 0) >= MAX_RETRIES,
    )
    return {
        **state,
        "status": "failed",
    }


# ──────────────────────────────────────────────
# Conditional edge: Route after transform
# ──────────────────────────────────────────────
def route_after_transform(state: ETLState) -> str:
    """Determine next node after transformation.

    Returns:
        "load_node" if validation passed.
        "correction_node" if validation failed and retries remain.
        "error_node" if retries exhausted.
    """
    if state.get("validation_error") is None and state.get("extracted_data") is not None:
        return "load_node"

    if state.get("retry_count", 0) < MAX_RETRIES:
        return "correction_node"

    return "error_node"
