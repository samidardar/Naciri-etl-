from __future__ import annotations

import asyncio
import os
import sys
from uuid import uuid4

import structlog

# Import settings first — fails fast if env vars are missing or invalid
from src.config.settings import settings
from src.schemas.models import PipelineState


def configure_logging() -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.set_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(settings.log_level_int),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def configure_langsmith() -> None:
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    os.environ["LANGCHAIN_API_KEY"] = settings.LANGSMITH_API_KEY.get_secret_value()
    os.environ["LANGCHAIN_PROJECT"] = settings.LANGSMITH_PROJECT


async def run_pipeline() -> bool:
    # Import here (after logging is configured) to ensure structlog is ready
    from src.graph.pipeline import build_pipeline

    log = structlog.get_logger(__name__)
    run_id = uuid4().hex

    # Bind run_id to all log lines for this execution — enables Cloud Logging correlation
    structlog.contextvars.bind_contextvars(run_id=run_id)
    log.info("pipeline.start", run_id=run_id, max_retries=settings.MAX_RETRIES)

    pipeline = build_pipeline()

    initial_state: PipelineState = {
        "html_content": "",
        "screenshot_bytes": b"",
        "extraction_result": None,
        "validation_error": None,
        "retry_count": 0,
        "load_success": False,
        "error_message": None,
    }

    # recursion_limit must be above the maximum possible node visits
    # (scrape + extract + validate + [correct + validate] * MAX_RETRIES + load)
    recursion_limit = settings.MAX_RETRIES * 3 + 10

    final_state = await pipeline.ainvoke(
        initial_state,
        config={"recursion_limit": recursion_limit},
    )

    if not final_state.get("load_success"):
        log.error(
            "pipeline.failed",
            error_message=final_state.get("error_message"),
            validation_error=final_state.get("validation_error"),
            retry_count=final_state.get("retry_count", 0),
        )
        return False

    extraction_result = final_state.get("extraction_result")
    log.info(
        "pipeline.success",
        articles_loaded=extraction_result.total_count if extraction_result else 0,
        retry_count=final_state.get("retry_count", 0),
    )
    return True


if __name__ == "__main__":
    configure_logging()
    configure_langsmith()
    success = asyncio.run(run_pipeline())
    sys.exit(0 if success else 1)
