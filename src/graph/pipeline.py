from __future__ import annotations

from typing import Optional

import structlog
from langgraph.graph import END, START, StateGraph

from src.config.settings import settings
from src.extraction.playwright_scraper import DashboardScraper, ScraperError
from src.llm.gemini_extractor import GeminiExtractor
from src.loader.graph_api_loader import GraphApiError, GraphApiLoader, GraphPermissionError
from src.schemas.models import ExtractionResult, PipelineState

log = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------

async def scrape_node(state: PipelineState) -> dict:
    """
    Launch Playwright, log in to the dashboard, and capture
    table HTML + full-page screenshot.
    Never raises — errors are stored in state for graceful routing.
    """
    log.info("pipeline.scrape_node.start")
    try:
        async with DashboardScraper() as scraper:
            html_content, screenshot_bytes = await scraper.capture()

        log.info(
            "pipeline.scrape_node.complete",
            html_bytes=len(html_content),
            screenshot_bytes=len(screenshot_bytes),
        )
        return {
            "html_content": html_content,
            "screenshot_bytes": screenshot_bytes,
            "error_message": None,
        }

    except ScraperError as e:
        log.error("pipeline.scrape_node.failed", step=e.step, error=str(e))
        return {
            "html_content": "",
            "screenshot_bytes": b"",
            "error_message": f"Scraper failed at step '{e.step}': {e}",
        }
    except Exception as e:
        log.error("pipeline.scrape_node.unexpected_error", error=str(e))
        return {
            "html_content": "",
            "screenshot_bytes": b"",
            "error_message": f"Unexpected scraper error: {e}",
        }


async def extract_node(state: PipelineState) -> dict:
    """
    Send the captured HTML + screenshot to Gemini 2.5 Flash and extract
    structured article data. Uses with_structured_output with JSON fallback.
    """
    log.info("pipeline.extract_node.start")

    if state.get("error_message"):
        # Scraper already failed — propagate without calling LLM
        return {"extraction_result": None, "validation_error": state["error_message"]}

    try:
        extractor = GeminiExtractor()
        result = await extractor.extract(
            html_content=state["html_content"],
            screenshot_bytes=state["screenshot_bytes"],
        )
        log.info(
            "pipeline.extract_node.complete",
            article_count=result.total_count,
        )
        return {"extraction_result": result, "validation_error": None}

    except Exception as e:
        log.error("pipeline.extract_node.failed", error=str(e))
        return {"extraction_result": None, "validation_error": str(e)}


async def validate_node(state: PipelineState) -> dict:
    """
    Re-validate the extraction result with Pydantic (defense in depth).
    Routes to load_node (success), correct_node (retry), or END (exhausted).
    """
    retry_count = state.get("retry_count", 0)
    log.info("pipeline.validate_node.start", retry_count=retry_count)

    # Propagate upstream errors
    if state.get("validation_error") or state.get("extraction_result") is None:
        log.warning(
            "pipeline.validate_node.upstream_error",
            validation_error=state.get("validation_error"),
        )
        return {"validation_error": state.get("validation_error") or "Extraction returned None"}

    result = state["extraction_result"]

    try:
        validated = ExtractionResult.model_validate(result.model_dump())
        if validated.total_count == 0:
            return {"validation_error": "Extraction returned zero articles"}

        log.info("pipeline.validate_node.passed", article_count=validated.total_count)
        return {"extraction_result": validated, "validation_error": None}

    except Exception as e:
        log.warning("pipeline.validate_node.failed", error=str(e))
        return {"validation_error": str(e)}


async def correct_node(state: PipelineState) -> dict:
    """
    Re-invoke Gemini with the previous validation error as context,
    so the model can self-correct its output.
    Increments retry_count.
    """
    new_retry_count = state.get("retry_count", 0) + 1
    log.info(
        "pipeline.correct_node.start",
        retry_count=new_retry_count,
        max_retries=settings.MAX_RETRIES,
    )

    correction_context = (
        f"Attempt {new_retry_count} of {settings.MAX_RETRIES}.\n"
        f"The previous extraction failed with this validation error:\n"
        f"{state.get('validation_error')}\n\n"
        f"Please carefully re-examine the HTML table and screenshot, "
        f"and return a corrected, valid JSON response."
    )

    try:
        extractor = GeminiExtractor()
        result = await extractor.extract(
            html_content=state["html_content"],
            screenshot_bytes=state["screenshot_bytes"],
            correction_context=correction_context,
        )
        log.info(
            "pipeline.correct_node.complete",
            article_count=result.total_count,
            retry_count=new_retry_count,
        )
        return {
            "extraction_result": result,
            "validation_error": None,
            "retry_count": new_retry_count,
        }

    except Exception as e:
        log.error("pipeline.correct_node.failed", error=str(e))
        return {
            "extraction_result": None,
            "validation_error": str(e),
            "retry_count": new_retry_count,
        }


async def load_node(state: PipelineState) -> dict:
    """
    Append all validated article rows to the SharePoint Excel table
    via a single Microsoft Graph API POST request.
    """
    article_count = state["extraction_result"].total_count
    log.info("pipeline.load_node.start", article_count=article_count)

    loader = GraphApiLoader()
    try:
        await loader.append_rows(state["extraction_result"].articles)
        log.info("pipeline.load_node.complete", articles_appended=article_count)
        return {"load_success": True, "error_message": None}

    except GraphPermissionError as e:
        # 403/404 — configuration error, do not retry
        log.error("pipeline.load_node.permission_error", error=str(e))
        return {"load_success": False, "error_message": str(e)}

    except GraphApiError as e:
        log.error("pipeline.load_node.api_error", error=str(e))
        return {"load_success": False, "error_message": str(e)}

    except Exception as e:
        log.error("pipeline.load_node.unexpected_error", error=str(e))
        return {"load_success": False, "error_message": str(e)}


# ---------------------------------------------------------------------------
# Conditional routing
# ---------------------------------------------------------------------------

def route_after_validate(state: PipelineState) -> str:
    """
    Decide next step after validation:
    - No error → proceed to load
    - Error + retries remaining → self-correction loop
    - Error + retries exhausted → terminal failure
    """
    if state.get("validation_error") is None:
        log.debug("pipeline.routing.to_load")
        return "load_node"

    retry_count = state.get("retry_count", 0)
    if retry_count < settings.MAX_RETRIES:
        log.info(
            "pipeline.routing.to_correct",
            retry_count=retry_count,
            max_retries=settings.MAX_RETRIES,
        )
        return "correct_node"

    log.error(
        "pipeline.routing.max_retries_exceeded",
        retry_count=retry_count,
        max_retries=settings.MAX_RETRIES,
    )
    return END


# ---------------------------------------------------------------------------
# Graph compilation
# ---------------------------------------------------------------------------

def build_pipeline():
    """
    Compile the LangGraph state machine.

    Flow:
        START → scrape_node → extract_node → validate_node
                                                  ├─(valid)──────► load_node → END
                                                  ├─(invalid, retries left)─► correct_node
                                                  │                               └─► validate_node
                                                  └─(invalid, exhausted)─► END
    """
    builder = StateGraph(PipelineState)

    builder.add_node("scrape_node", scrape_node)
    builder.add_node("extract_node", extract_node)
    builder.add_node("validate_node", validate_node)
    builder.add_node("correct_node", correct_node)
    builder.add_node("load_node", load_node)

    builder.add_edge(START, "scrape_node")
    builder.add_edge("scrape_node", "extract_node")
    builder.add_edge("extract_node", "validate_node")
    builder.add_conditional_edges(
        "validate_node",
        route_after_validate,
        {
            "load_node": "load_node",
            "correct_node": "correct_node",
            END: END,
        },
    )
    builder.add_edge("correct_node", "validate_node")
    builder.add_edge("load_node", END)

    return builder.compile()
