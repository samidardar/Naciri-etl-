"""
Centralized configuration — validates ALL environment variables at startup.
If any required variable is missing, the pipeline fails fast with a clear error.
"""

from pydantic import Field
from pydantic_settings import BaseSettings


class DashboardSettings(BaseSettings):
    """Credentials and URL for the company dashboard."""

    url: str = Field(..., alias="DASHBOARD_URL")
    username: str = Field(..., alias="DASHBOARD_USERNAME")
    password: str = Field(..., alias="DASHBOARD_PASSWORD")

    model_config = {"env_file": ".env", "extra": "ignore"}


class GCPSettings(BaseSettings):
    """Google Cloud Platform / Vertex AI configuration."""

    credentials_path: str = Field(..., alias="GOOGLE_APPLICATION_CREDENTIALS")
    project_id: str = Field(..., alias="GCP_PROJECT_ID")
    location: str = Field(default="europe-west1", alias="GCP_LOCATION")

    model_config = {"env_file": ".env", "extra": "ignore"}


class AzureSettings(BaseSettings):
    """Microsoft Entra ID (Azure AD) — OAuth2 Client Credentials."""

    tenant_id: str = Field(..., alias="AZURE_TENANT_ID")
    client_id: str = Field(..., alias="AZURE_CLIENT_ID")
    client_secret: str = Field(..., alias="AZURE_CLIENT_SECRET")

    model_config = {"env_file": ".env", "extra": "ignore"}


class SharePointSettings(BaseSettings):
    """SharePoint / Excel file target configuration."""

    site_id: str = Field(..., alias="SHAREPOINT_SITE_ID")
    item_id: str = Field(..., alias="EXCEL_ITEM_ID")
    worksheet_name: str = Field(default="Sheet1", alias="WORKSHEET_NAME")
    table_name: str = Field(default="ArticlesTable", alias="TABLE_NAME")

    model_config = {"env_file": ".env", "extra": "ignore"}


class LangSmithSettings(BaseSettings):
    """LangSmith observability configuration."""

    tracing_enabled: bool = Field(default=True, alias="LANGCHAIN_TRACING_V2")
    api_key: str = Field(..., alias="LANGCHAIN_API_KEY")
    project: str = Field(default="auxchamps-etl", alias="LANGCHAIN_PROJECT")

    model_config = {"env_file": ".env", "extra": "ignore"}


class AlertSettings(BaseSettings):
    """Optional alerting configuration."""

    email: str | None = Field(default=None, alias="ALERT_EMAIL")
    slack_webhook_url: str | None = Field(default=None, alias="SLACK_WEBHOOK_URL")

    model_config = {"env_file": ".env", "extra": "ignore"}


class Settings(BaseSettings):
    """Root settings — aggregates all sub-configurations."""

    dashboard: DashboardSettings = Field(default_factory=DashboardSettings)
    gcp: GCPSettings = Field(default_factory=GCPSettings)
    azure: AzureSettings = Field(default_factory=AzureSettings)
    sharepoint: SharePointSettings = Field(default_factory=SharePointSettings)
    langsmith: LangSmithSettings = Field(default_factory=LangSmithSettings)
    alerts: AlertSettings = Field(default_factory=AlertSettings)

    model_config = {"env_file": ".env", "extra": "ignore"}


def load_settings() -> Settings:
    """Load and validate all settings from environment variables.

    Raises ValidationError with clear messages if any required variable is missing.
    """
    return Settings()
