"""
Microsoft Entra ID (Azure AD) authentication via MSAL.

Uses the OAuth2 Client Credentials flow to acquire tokens for the
Microsoft Graph API. Tokens are cached and refreshed automatically.
"""

import structlog
from msal import ConfidentialClientApplication

from src.config.settings import AzureSettings

logger = structlog.get_logger(__name__)

# Microsoft Graph API scope for application-level access
GRAPH_API_SCOPE = ["https://graph.microsoft.com/.default"]


class GraphAuthenticator:
    """Handles OAuth2 Client Credentials authentication with Microsoft Entra ID."""

    def __init__(self, settings: AzureSettings) -> None:
        self._settings = settings
        self._app = ConfidentialClientApplication(
            client_id=settings.client_id,
            client_credential=settings.client_secret,
            authority=f"https://login.microsoftonline.com/{settings.tenant_id}",
        )
        logger.info("msal_app_initialized", tenant_id=settings.tenant_id)

    def acquire_token(self) -> str:
        """Acquire an access token, using cache if available.

        Returns:
            The Bearer access token string.

        Raises:
            RuntimeError: If token acquisition fails.
        """
        # Try silent acquisition from cache first
        result = self._app.acquire_token_silent(
            scopes=GRAPH_API_SCOPE,
            account=None,
        )

        if not result:
            logger.info("token_cache_miss", action="acquiring_new_token")
            result = self._app.acquire_token_for_client(scopes=GRAPH_API_SCOPE)

        if "access_token" in result:
            logger.info("token_acquired_successfully")
            return result["access_token"]

        error = result.get("error", "unknown_error")
        error_description = result.get("error_description", "No description provided")
        logger.error(
            "token_acquisition_failed",
            error=error,
            error_description=error_description,
        )
        raise RuntimeError(
            f"Failed to acquire Microsoft Graph token: {error} — {error_description}"
        )
