"""
LangGraph state definition for the ETL pipeline.

Defines the typed state that flows through every node in the graph.
"""

from __future__ import annotations

from typing import TypedDict

from src.transformation.schemas import DailyArticleData


class ETLState(TypedDict, total=False):
    """State that flows through the LangGraph ETL pipeline.

    Each node reads from and writes to this shared state dict.
    """

    # --- Extraction outputs ---
    html_content: str
    screenshot_base64: str
    page_url: str
    total_items_indicator: str | None

    # --- Transformation outputs ---
    extracted_data: DailyArticleData | None
    validation_error: str | None
    retry_count: int

    # --- Load outputs ---
    load_result: dict | None

    # --- Pipeline status ---
    status: str  # "pending" | "extracting" | "transforming" | "loading" | "completed" | "failed"
    error_message: str | None
