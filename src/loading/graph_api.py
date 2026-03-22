"""
Microsoft Graph API client for appending rows to a SharePoint-hosted Excel file.

Uses workbook sessions to avoid file locking and tenacity for production-grade
retry/backoff on transient failures.
"""

from __future__ import annotations

from typing import Any

import httpx
import structlog
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from src.config.settings import SharePointSettings
from src.loading.auth import GraphAuthenticator

logger = structlog.get_logger(__name__)

GRAPH_API_BASE = "https://graph.microsoft.com/v1.0"


class ExcelGraphClient:
    """Appends validated data rows to a SharePoint Excel file via Microsoft Graph API."""

    def __init__(
        self,
        authenticator: GraphAuthenticator,
        sharepoint: SharePointSettings,
    ) -> None:
        self._auth = authenticator
        self._sp = sharepoint
        self._session_id: str | None = None

    def _get_headers(self) -> dict[str, str]:
        """Build request headers with fresh auth token."""
        token = self._auth.acquire_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        if self._session_id:
            headers["workbook-session-id"] = self._session_id
        return headers

    async def _create_session(self, client: httpx.AsyncClient) -> None:
        """Create a non-persistent workbook session to avoid file locking."""
        url = (
            f"{GRAPH_API_BASE}/sites/{self._sp.site_id}"
            f"/drive/items/{self._sp.item_id}/workbook/createSession"
        )
        response = await client.post(
            url,
            headers=self._get_headers(),
            json={"persistChanges": True},
        )
        response.raise_for_status()
        self._session_id = response.json()["id"]
        logger.info("workbook_session_created", session_id=self._session_id)

    async def _close_session(self, client: httpx.AsyncClient) -> None:
        """Close the workbook session."""
        if not self._session_id:
            return
        url = (
            f"{GRAPH_API_BASE}/sites/{self._sp.site_id}"
            f"/drive/items/{self._sp.item_id}/workbook/closeSession"
        )
        try:
            response = await client.post(url, headers=self._get_headers())
            response.raise_for_status()
            logger.info("workbook_session_closed")
        except httpx.HTTPError as exc:
            logger.warning("session_close_failed", error=str(exc))
        finally:
            self._session_id = None

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=2, max=30),
        retry=retry_if_exception_type((httpx.HTTPStatusError, httpx.TransportError)),
        before_sleep=lambda retry_state: structlog.get_logger().warning(
            "graph_api_retry",
            attempt=retry_state.attempt_number,
            wait=retry_state.next_action.sleep,
        ),
    )
    async def _post_rows(
        self,
        client: httpx.AsyncClient,
        rows: list[list[Any]],
    ) -> dict:
        """POST rows to the Excel table endpoint with retry logic."""
        url = (
            f"{GRAPH_API_BASE}/sites/{self._sp.site_id}"
            f"/drive/items/{self._sp.item_id}"
            f"/workbook/worksheets/{self._sp.worksheet_name}"
            f"/tables/{self._sp.table_name}/rows"
        )

        headers = self._get_headers()
        payload = {"values": rows}

        response = await client.post(url, headers=headers, json=payload)

        if response.status_code == 401:
            logger.warning("token_expired_during_request", action="re_authenticating")
            headers = self._get_headers()
            response = await client.post(url, headers=headers, json=payload)

        if response.status_code == 429:
            retry_after = int(response.headers.get("Retry-After", "10"))
            logger.warning("rate_limited", retry_after_seconds=retry_after)
            raise httpx.HTTPStatusError(
                "Rate limited by Graph API",
                request=response.request,
                response=response,
            )

        response.raise_for_status()

        result = response.json()
        logger.info(
            "rows_appended_successfully",
            row_count=len(rows),
            worksheet=self._sp.worksheet_name,
            table=self._sp.table_name,
        )
        return result

    async def append_rows(self, rows: list[list[Any]]) -> dict:
        """Append validated data rows to the SharePoint Excel file.

        Opens a workbook session, posts the rows, and closes the session.
        Handles authentication, retries, and session management.

        Args:
            rows: List of row data, where each row is a list of cell values
                  matching the table column order.

        Returns:
            The Graph API response dict.

        Raises:
            httpx.HTTPStatusError: If the request fails after all retries.
            RuntimeError: If authentication fails.
        """
        async with httpx.AsyncClient(timeout=60.0) as client:
            await self._create_session(client)
            try:
                return await self._post_rows(client, rows)
            finally:
                await self._close_session(client)
