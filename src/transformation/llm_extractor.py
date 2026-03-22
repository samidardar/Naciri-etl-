"""
Gemini 2.5 Flash multimodal extraction via Google Vertex AI.

Passes both the raw HTML and a full-page screenshot to the LLM,
instructing it to extract every single row and column from the dashboard.
Uses structured output with Pydantic for strict schema enforcement.
"""

from __future__ import annotations

import base64

import structlog
from langchain_core.messages import HumanMessage
from langchain_google_vertexai import ChatVertexAI

from src.config.settings import GCPSettings
from src.transformation.schemas import DailyArticleData

logger = structlog.get_logger(__name__)

EXTRACTION_PROMPT = """You are a precise data extraction agent for a French company (Auxchamps).
You are given the FULL HTML content and a FULL-PAGE SCREENSHOT of a company dashboard.

YOUR TASK: Extract ALL article/product data visible on this page.

CRITICAL RULES:
1. Extract EVERY SINGLE ROW — do not skip, summarize, or truncate any data.
2. Extract EVERY SINGLE COLUMN — if you see a column not in the schema, put it in extra_fields.
3. Prices are in EUR. Handle French formats (e.g., "12,50 €" → 12.50).
4. If a cell is empty, use null.
5. If you see a "total items" indicator (e.g., "Showing 147 of 147"), report it in total_articles_on_dashboard.
6. Double-check your count: the number of extracted rows MUST match the total shown on the dashboard.
7. Do NOT invent or hallucinate data. Only extract what is visually present.

The HTML content of the dashboard page:
{html_content}
"""


def build_gemini_model(settings: GCPSettings) -> ChatVertexAI:
    """Initialize the Gemini 2.5 Flash model via Vertex AI."""
    return ChatVertexAI(
        model="gemini-2.5-flash",
        project=settings.project_id,
        location=settings.location,
        temperature=0,
        max_output_tokens=65536,
    )


async def extract_with_gemini(
    html_content: str,
    screenshot_base64: str,
    settings: GCPSettings,
) -> DailyArticleData:
    """Extract structured article data from HTML + screenshot using Gemini 2.5 Flash.

    Args:
        html_content: Full HTML content of the dashboard page.
        screenshot_base64: Base64-encoded PNG screenshot of the full page.
        settings: GCP configuration.

    Returns:
        Validated DailyArticleData with all extracted articles.

    Raises:
        ValidationError: If the LLM output doesn't conform to the schema.
    """
    model = build_gemini_model(settings)
    structured_model = model.with_structured_output(DailyArticleData)

    prompt_text = EXTRACTION_PROMPT.format(html_content=html_content)

    message = HumanMessage(
        content=[
            {"type": "text", "text": prompt_text},
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/png;base64,{screenshot_base64}",
                },
            },
        ]
    )

    logger.info(
        "invoking_gemini",
        html_length=len(html_content),
        screenshot_size=len(screenshot_base64),
    )

    result = await structured_model.ainvoke([message])

    logger.info(
        "gemini_extraction_complete",
        articles_extracted=len(result.articles),
        total_on_dashboard=result.total_articles_on_dashboard,
    )

    return result
