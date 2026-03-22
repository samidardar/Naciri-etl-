"""
Auxchamps Agentic ETL Pipeline — Main Entry Point

Runs the full LangGraph workflow:
  1. Playwright extracts data from the company dashboard
  2. Gemini 2.5 Flash parses HTML + screenshot into structured data
  3. Pydantic validates with self-healing retry loop
  4. Microsoft Graph API appends rows to SharePoint Excel

Usage:
    python main.py

Environment:
    All configuration via environment variables (see .env.example).
    LangSmith tracing is enabled when LANGCHAIN_TRACING_V2=true.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime

import structlog
from dotenv import load_dotenv

from src.config.settings import load_settings
from src.graph.workflow import build_etl_workflow
from src.observability.logging import setup_logging


async def run_pipeline() -> None:
    """Execute the full ETL pipeline."""
    # Load .env file and configure logging
    load_dotenv()
    setup_logging()
    logger = structlog.get_logger("main")

    # Validate all settings upfront — fail fast if misconfigured
    try:
        settings = load_settings()
        logger.info(
            "settings_validated",
            dashboard_url=settings.dashboard.url,
            gcp_project=settings.gcp.project_id,
            sharepoint_site=settings.sharepoint.site_id,
        )
    except Exception as exc:
        logger.error("settings_validation_failed", error=str(exc))
        sys.exit(1)

    # Build and run the LangGraph workflow
    workflow = build_etl_workflow()

    logger.info("pipeline_starting", timestamp=datetime.now().isoformat())

    initial_state = {
        "status": "pending",
        "retry_count": 0,
        "extracted_data": None,
        "validation_error": None,
        "error_message": None,
    }

    result = await workflow.ainvoke(initial_state)

    # Report final status
    status = result.get("status", "unknown")
    if status == "completed":
        extracted = result.get("extracted_data")
        row_count = len(extracted.articles) if extracted else 0
        logger.info(
            "pipeline_completed_successfully",
            rows_loaded=row_count,
            timestamp=datetime.now().isoformat(),
        )
    else:
        logger.error(
            "pipeline_finished_with_errors",
            status=status,
            error=result.get("error_message"),
            validation_error=result.get("validation_error"),
        )
        sys.exit(1)


def main() -> None:
    """Synchronous entry point."""
    asyncio.run(run_pipeline())


if __name__ == "__main__":
    main()
