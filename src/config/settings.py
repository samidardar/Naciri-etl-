from __future__ import annotations

import logging
from typing import Optional

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Dashboard ---
    DASHBOARD_URL: str
    DASHBOARD_USERNAME: str
    DASHBOARD_PASSWORD: SecretStr
    DASHBOARD_USERNAME_SELECTOR: str = "input[name='username']"
    DASHBOARD_PASSWORD_SELECTOR: str = "input[name='password']"
    DASHBOARD_SUBMIT_SELECTOR: str = "button[type='submit']"
    DASHBOARD_TABLE_SELECTOR: str = "table"
    DASHBOARD_DATA_URL: Optional[str] = None

    # --- Azure AD / Graph API ---
    TENANT_ID: str
    CLIENT_ID: str
    CLIENT_SECRET: SecretStr
    SHAREPOINT_SITE_ID: str
    EXCEL_ITEM_ID: str
    WORKSHEET_NAME: str
    TABLE_NAME: str

    # --- GCP / Vertex AI ---
    GCP_PROJECT_ID: str
    GCP_LOCATION: str = "us-central1"
    # Optional locally — Cloud Run uses Workload Identity automatically
    GOOGLE_APPLICATION_CREDENTIALS: Optional[str] = None

    # --- LangSmith ---
    LANGSMITH_API_KEY: SecretStr
    LANGSMITH_PROJECT: str = "naciri-etl-production"

    # --- Pipeline tuning ---
    MAX_RETRIES: int = 3
    LOG_LEVEL: str = "INFO"

    @model_validator(mode="after")
    def validate_required_non_empty(self) -> "Settings":
        required = {
            "WORKSHEET_NAME": self.WORKSHEET_NAME,
            "TABLE_NAME": self.TABLE_NAME,
            "DASHBOARD_TABLE_SELECTOR": self.DASHBOARD_TABLE_SELECTOR,
        }
        for field_name, value in required.items():
            if not value or not value.strip():
                raise ValueError(f"{field_name} must be a non-empty string")

        valid_log_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if self.LOG_LEVEL.upper() not in valid_log_levels:
            raise ValueError(f"LOG_LEVEL must be one of {valid_log_levels}")

        if self.MAX_RETRIES < 1 or self.MAX_RETRIES > 10:
            raise ValueError("MAX_RETRIES must be between 1 and 10")

        return self

    @property
    def graph_api_rows_endpoint(self) -> str:
        return (
            f"https://graph.microsoft.com/v1.0"
            f"/sites/{self.SHAREPOINT_SITE_ID}"
            f"/drive/items/{self.EXCEL_ITEM_ID}"
            f"/workbook/worksheets/{self.WORKSHEET_NAME}"
            f"/tables/{self.TABLE_NAME}/rows"
        )

    @property
    def log_level_int(self) -> int:
        return getattr(logging, self.LOG_LEVEL.upper(), logging.INFO)

    @property
    def target_url(self) -> str:
        return self.DASHBOARD_DATA_URL or self.DASHBOARD_URL


# Module-level singleton — validated once at import time
settings = Settings()
