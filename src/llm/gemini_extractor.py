from __future__ import annotations

import base64
import json
import re
from typing import Optional

import structlog
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_vertexai import ChatVertexAI
from pydantic import ValidationError

from src.config.settings import settings
from src.schemas.models import ExtractionResult

log = structlog.get_logger(__name__)

_SYSTEM_PROMPT = """You are a precise data extraction assistant specialised in pricing dashboards.

Your task:
- Examine the HTML table and the screenshot provided.
- Extract EVERY article row from the pricing table. Do not skip any row.
- Be exact with SKU codes, article names, prices, and currency codes.
- Currency must be a 3-letter ISO 4217 code (e.g. EUR, USD, MAD).
- Prices must be positive decimal numbers.
- Do NOT hallucinate rows that are not present in the source data.
- Do NOT include header rows, footer rows, or totals.

Return a JSON object matching the required schema exactly."""


class GeminiExtractor:
    """
    Invokes Gemini 2.5 Flash via Vertex AI to extract structured article data
    from a combination of table HTML and a dashboard screenshot.
    """

    def __init__(self) -> None:
        self._llm = ChatVertexAI(
            model="gemini-2.5-flash",
            project=settings.GCP_PROJECT_ID,
            location=settings.GCP_LOCATION,
            temperature=0,
            max_output_tokens=8192,
        )
        self._structured_llm = self._llm.with_structured_output(ExtractionResult)

    async def extract(
        self,
        html_content: str,
        screenshot_bytes: bytes,
        correction_context: Optional[str] = None,
    ) -> ExtractionResult:
        """
        Run extraction. If correction_context is provided, it means a previous
        attempt failed — inject the error so the model can self-correct.

        Raises:
            ValueError: if both structured output and fallback JSON parsing fail.
        """
        messages = _build_messages(html_content, screenshot_bytes, correction_context)

        # --- Primary path: structured output ---
        try:
            log.debug("gemini.extract.structured_output.start")
            result: ExtractionResult = await self._structured_llm.ainvoke(messages)
            log.info(
                "gemini.extract.structured_output.success",
                article_count=result.total_count,
            )
            return result
        except Exception as structured_err:
            log.warning(
                "gemini.extract.structured_output.failed",
                error=str(structured_err),
            )

        # --- Fallback path: raw text → JSON parsing ---
        log.debug("gemini.extract.fallback.start")
        raw_response = await self._llm.ainvoke(messages)
        return _parse_json_fallback(raw_response.content)


def _build_messages(
    html_content: str,
    screenshot_bytes: bytes,
    correction_context: Optional[str],
) -> list:
    """Construct multimodal messages for the Gemini API call."""
    b64_image = base64.b64encode(screenshot_bytes).decode("utf-8")

    correction_prefix = ""
    if correction_context:
        correction_prefix = (
            f"IMPORTANT — CORRECTION REQUIRED:\n"
            f"Your previous extraction attempt failed with this error:\n"
            f"{correction_context}\n\n"
            f"Study the error carefully and fix it in your new response.\n\n"
        )

    human_content = [
        {
            "type": "text",
            "text": (
                f"{correction_prefix}"
                f"Extract all article pricing rows from the dashboard below.\n\n"
                f"TABLE HTML (authoritative source):\n"
                f"```html\n{html_content}\n```"
            ),
        },
        {
            "type": "image_url",
            "image_url": {"url": f"data:image/png;base64,{b64_image}"},
        },
    ]

    return [
        SystemMessage(content=_SYSTEM_PROMPT),
        HumanMessage(content=human_content),
    ]


def _parse_json_fallback(raw_text: str) -> ExtractionResult:
    """
    Attempt to extract a JSON object from raw LLM text and coerce it into
    ExtractionResult. Raises ValueError if no valid JSON is found.
    """
    # Try to find a JSON object in the response (handles markdown code blocks)
    patterns = [
        r"```json\s*(\{.*?\})\s*```",  # ```json ... ```
        r"```\s*(\{.*?\})\s*```",       # ``` ... ```
        r"(\{.*\})",                     # bare JSON object
    ]

    for pattern in patterns:
        match = re.search(pattern, raw_text, re.DOTALL)
        if match:
            json_str = match.group(1)
            try:
                data = json.loads(json_str)
                result = ExtractionResult.model_validate(data)
                log.info(
                    "gemini.extract.fallback.success",
                    article_count=result.total_count,
                )
                return result
            except (json.JSONDecodeError, ValidationError) as e:
                log.debug("gemini.extract.fallback.parse_attempt_failed", error=str(e))
                continue

    raise ValueError(
        f"Gemini returned a response that could not be parsed as ExtractionResult. "
        f"Raw response (first 500 chars): {raw_text[:500]}"
    )
