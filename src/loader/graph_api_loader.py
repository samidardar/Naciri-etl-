from __future__ import annotations

import asyncio
import time
from typing import List, Optional

import httpx
import msal
import structlog
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from src.config.settings import settings
from src.schemas.models import DailyArticleData

log = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Custom exception hierarchy
# ---------------------------------------------------------------------------

class GraphApiError(Exception):
    """Base class for all Graph API errors."""


class GraphAuthError(GraphApiError):
    """MSAL token acquisition failed — configuration issue."""


class GraphPermissionError(GraphApiError):
    """403 Forbidden — Azure app lacks required permissions. Non-retryable."""


class GraphRateLimitError(GraphApiError):
    """429 Too Many Requests — retryable after Retry-After delay."""


class GraphTransientError(GraphApiError):
    """5xx or unexpected status — retryable with exponential backoff."""


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------

class GraphApiLoader:
    """
    Authenticates with Azure AD via MSAL (client credentials flow) and
    appends article rows to an Excel table on SharePoint via the Graph API.

    Token is cached in-memory with a 5-minute expiry buffer to avoid
    unnecessary round-trips to the token endpoint.
    """

    def __init__(self) -> None:
        self._app = msal.ConfidentialClientApplication(
            client_id=settings.CLIENT_ID,
            client_credential=settings.CLIENT_SECRET.get_secret_value(),
            authority=f"https://login.microsoftonline.com/{settings.TENANT_ID}",
        )
        self._cached_token: Optional[str] = None
        self._token_expiry: float = 0.0

    def _get_token(self) -> str:
        """Return a valid access token, acquiring a new one if needed."""
        # Use cached token if still valid (with 300s buffer)
        if self._cached_token and time.time() < self._token_expiry - 300:
            log.debug("graph_api.token.cache_hit")
            return self._cached_token

        log.debug("graph_api.token.acquiring")
        result = self._app.acquire_token_for_client(
            scopes=["https://graph.microsoft.com/.default"]
        )

        if "access_token" not in result:
            error_desc = result.get("error_description", result.get("error", "unknown"))
            raise GraphAuthError(
                f"MSAL token acquisition failed: {error_desc}. "
                f"Check TENANT_ID, CLIENT_ID, CLIENT_SECRET, and Azure app permissions."
            )

        self._cached_token = result["access_token"]
        self._token_expiry = time.time() + result.get("expires_in", 3600)
        log.debug(
            "graph_api.token.acquired",
            expires_in=result.get("expires_in"),
        )
        return self._cached_token

    def _build_payload(self, articles: List[DailyArticleData]) -> dict:
        """
        Format articles as a Graph API rows payload.
        Single POST with all rows — never one request per row.
        Column order must match the Excel table column order exactly.
        """
        values = [
            [
                article.article_sku,
                article.article_name,
                article.daily_price,
                article.currency,
                article.extraction_date.isoformat(),
            ]
            for article in articles
        ]
        return {"values": values}

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        retry=retry_if_exception_type((GraphRateLimitError, GraphTransientError)),
        reraise=True,
    )
    async def append_rows(self, articles: List[DailyArticleData]) -> None:
        """
        Append all article rows to the Excel table in a single API call.
        Retries up to 3 times on transient/rate-limit errors.

        Raises:
            GraphAuthError: MSAL configuration is wrong (non-retryable).
            GraphPermissionError: Azure app lacks permissions (non-retryable).
            GraphRateLimitError / GraphTransientError: after max retries.
        """
        token = self._get_token()
        payload = self._build_payload(articles)
        endpoint = settings.graph_api_rows_endpoint

        log.debug(
            "graph_api.append_rows.request",
            endpoint=endpoint,
            row_count=len(articles),
        )

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                endpoint,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )

        status = response.status_code

        if status == 201:
            log.info("graph_api.rows_appended", count=len(articles))
            return

        if status == 401:
            # Invalidate cache — force fresh token on next tenacity retry
            self._cached_token = None
            self._token_expiry = 0.0
            raise GraphTransientError(
                "401 Unauthorized — token may have been revoked. "
                "Will refresh on retry."
            )

        if status == 403:
            raise GraphPermissionError(
                f"403 Forbidden — Azure app registration is missing the "
                f"'Sites.ReadWrite.All' (or 'Files.ReadWrite.All') application permission. "
                f"Response: {response.text[:500]}"
            )

        if status == 404:
            raise GraphPermissionError(
                f"404 Not Found — verify SHAREPOINT_SITE_ID, EXCEL_ITEM_ID, "
                f"WORKSHEET_NAME ('{settings.WORKSHEET_NAME}'), and "
                f"TABLE_NAME ('{settings.TABLE_NAME}'). "
                f"Response: {response.text[:500]}"
            )

        if status == 429:
            retry_after = int(response.headers.get("Retry-After", "10"))
            log.warning("graph_api.rate_limited", retry_after_seconds=retry_after)
            await asyncio.sleep(retry_after)
            raise GraphRateLimitError(
                f"429 Rate Limited — waiting {retry_after}s before retry."
            )

        if status >= 500:
            raise GraphTransientError(
                f"Server error {status}: {response.text[:500]}"
            )

        raise GraphTransientError(
            f"Unexpected HTTP {status}: {response.text[:500]}"
        )
