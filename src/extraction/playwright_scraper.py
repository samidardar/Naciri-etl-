from __future__ import annotations

import io
from typing import Tuple

import structlog
from bs4 import BeautifulSoup
from PIL import Image
from playwright.async_api import (
    Page,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

from src.config.settings import settings

log = structlog.get_logger(__name__)

# Maximum screenshot size before Pillow resize (Vertex AI 4MB image limit)
_MAX_SCREENSHOT_BYTES = 3 * 1024 * 1024  # 3MB

# Stealth + container-safe Chromium launch args
_CHROMIUM_ARGS = [
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--disable-blink-features=AutomationControlled",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-extensions",
    "--disable-infobars",
    "--window-size=1920,1080",
]

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


class ScraperError(Exception):
    """Raised when Playwright fails to extract data from the dashboard."""

    def __init__(self, message: str, step: str = "unknown"):
        super().__init__(message)
        self.step = step


class DashboardScraper:
    """
    Async context manager that logs into the corporate dashboard,
    navigates to the data page, and returns:
      - table_html: HTML of the target data table (trimmed, BS4-parsed)
      - screenshot_bytes: full-page PNG screenshot (resized if > 3MB)
    """

    async def __aenter__(self) -> "DashboardScraper":
        self._playwright_ctx = async_playwright()
        self._pw = await self._playwright_ctx.__aenter__()
        self._browser = await self._pw.chromium.launch(
            headless=True,
            args=_CHROMIUM_ARGS,
        )
        self._context = await self._browser.new_context(
            user_agent=_USER_AGENT,
            viewport={"width": 1920, "height": 1080},
        )
        # Mask navigator.webdriver to avoid bot detection
        await self._context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )
        self._page: Page = await self._context.new_page()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        try:
            await self._browser.close()
        finally:
            await self._playwright_ctx.__aexit__(exc_type, exc_val, exc_tb)

    async def capture(self) -> Tuple[str, bytes]:
        """
        Execute the full login + capture flow.
        Returns (table_html, screenshot_bytes).
        Raises ScraperError on any failure.
        """
        page = self._page

        try:
            # 1. Navigate to dashboard login
            log.debug("scraper.navigate", url=settings.DASHBOARD_URL)
            await page.goto(
                settings.DASHBOARD_URL,
                wait_until="networkidle",
                timeout=30_000,
            )

            # 2. Fill login credentials
            log.debug("scraper.login.fill_username")
            await page.wait_for_selector(
                settings.DASHBOARD_USERNAME_SELECTOR, timeout=15_000
            )
            await page.fill(
                settings.DASHBOARD_USERNAME_SELECTOR,
                settings.DASHBOARD_USERNAME,
            )

            log.debug("scraper.login.fill_password")
            await page.fill(
                settings.DASHBOARD_PASSWORD_SELECTOR,
                settings.DASHBOARD_PASSWORD.get_secret_value(),
            )

            # 3. Submit login form
            log.debug("scraper.login.submit")
            await page.click(settings.DASHBOARD_SUBMIT_SELECTOR)

            # 4. If a separate data URL is configured, navigate there post-login
            if settings.DASHBOARD_DATA_URL:
                log.debug("scraper.navigate_data_url", url=settings.DASHBOARD_DATA_URL)
                await page.goto(
                    settings.DASHBOARD_DATA_URL,
                    wait_until="networkidle",
                    timeout=30_000,
                )
            else:
                await page.wait_for_load_state("networkidle", timeout=30_000)

            # 5. Wait for the data table to appear
            log.debug(
                "scraper.wait_for_table",
                selector=settings.DASHBOARD_TABLE_SELECTOR,
            )
            await page.wait_for_selector(
                settings.DASHBOARD_TABLE_SELECTOR, timeout=30_000
            )

            # 6. Capture full HTML and screenshot in parallel
            log.debug("scraper.capture.start")
            full_html = await page.content()
            raw_screenshot = await page.screenshot(full_page=True, type="png")

        except PlaywrightTimeoutError as e:
            raise ScraperError(str(e), step="playwright_timeout") from e
        except Exception as e:
            raise ScraperError(str(e), step="playwright_generic") from e

        table_html = _extract_table_html(full_html, settings.DASHBOARD_TABLE_SELECTOR)
        screenshot_bytes = _resize_screenshot_if_needed(raw_screenshot)

        log.info(
            "scraper.capture.complete",
            table_html_bytes=len(table_html),
            screenshot_bytes=len(screenshot_bytes),
        )
        return table_html, screenshot_bytes


def _extract_table_html(full_html: str, selector: str) -> str:
    """
    Extract just the target table HTML using BeautifulSoup.
    Falls back to truncated full HTML if the table can't be isolated.
    The CSS selector is simplified: extract tag name and any id/class/attribute.
    """
    soup = BeautifulSoup(full_html, "lxml")

    # Try to find via the configured selector
    try:
        element = soup.select_one(selector)
        if element:
            return str(element)
    except Exception:
        pass

    # Fallback: find first <table> on the page
    table = soup.find("table")
    if table:
        log.warning("scraper.table_fallback", original_selector=selector)
        return str(table)

    # Last resort: truncated raw HTML
    log.warning("scraper.no_table_found", selector=selector)
    return full_html[:50_000]


def _resize_screenshot_if_needed(raw_bytes: bytes) -> bytes:
    """
    Resize the screenshot if it exceeds 3MB to stay within Vertex AI's
    4MB per-image limit while preserving aspect ratio.
    """
    if len(raw_bytes) <= _MAX_SCREENSHOT_BYTES:
        return raw_bytes

    log.debug(
        "scraper.screenshot_resize",
        original_bytes=len(raw_bytes),
        limit_bytes=_MAX_SCREENSHOT_BYTES,
    )

    img = Image.open(io.BytesIO(raw_bytes))
    scale = 0.75
    while True:
        new_width = int(img.width * scale)
        new_height = int(img.height * scale)
        resized = img.resize((new_width, new_height), Image.LANCZOS)

        buf = io.BytesIO()
        resized.save(buf, format="PNG", optimize=True)
        resized_bytes = buf.getvalue()

        if len(resized_bytes) <= _MAX_SCREENSHOT_BYTES or scale < 0.2:
            log.debug(
                "scraper.screenshot_resized",
                final_bytes=len(resized_bytes),
                scale=round(scale, 2),
            )
            return resized_bytes

        scale -= 0.15
