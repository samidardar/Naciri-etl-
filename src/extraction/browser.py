"""
Playwright-based browser automation for dashboard data extraction.

Handles login, navigation, pagination, full-page HTML capture,
and screenshot capture in headless Chromium.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass

import structlog
from playwright.async_api import async_playwright, Page, Browser
from tenacity import retry, stop_after_attempt, wait_fixed, retry_if_exception_type

from src.config.settings import DashboardSettings

logger = structlog.get_logger(__name__)


@dataclass
class ExtractionResult:
    """Container for all data captured from the dashboard."""

    html_content: str
    screenshot_base64: str
    page_url: str
    total_items_indicator: str | None = None


class DashboardExtractor:
    """Extracts data from the company dashboard using Playwright."""

    def __init__(self, settings: DashboardSettings) -> None:
        self._settings = settings

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_fixed(5),
        retry=retry_if_exception_type(TimeoutError),
        before_sleep=lambda rs: structlog.get_logger().warning(
            "browser_retry", attempt=rs.attempt_number
        ),
    )
    async def extract(self) -> ExtractionResult:
        """Launch browser, login, and capture all dashboard data.

        Returns:
            ExtractionResult with full HTML, screenshot, and metadata.

        Raises:
            TimeoutError: If page navigation or login times out after retries.
            RuntimeError: If login appears to have failed.
        """
        async with async_playwright() as pw:
            browser: Browser = await pw.chromium.launch(headless=True)
            context = await browser.new_context(
                viewport={"width": 1920, "height": 1080},
                locale="fr-FR",
                timezone_id="Europe/Paris",
            )
            page: Page = await context.new_page()

            try:
                # --- Step 1: Navigate to dashboard ---
                logger.info("navigating_to_dashboard", url=self._settings.url)
                await page.goto(self._settings.url, wait_until="networkidle", timeout=30000)

                # --- Step 2: Login ---
                await self._login(page)

                # --- Step 3: Wait for dashboard data to fully load ---
                await page.wait_for_load_state("networkidle", timeout=30000)
                logger.info("dashboard_loaded")

                # --- Step 4: Handle pagination — load ALL data ---
                await self._load_all_pages(page)

                # --- Step 5: Capture total items indicator for completeness check ---
                total_indicator = await self._get_total_items_indicator(page)

                # --- Step 6: Capture full-page HTML ---
                html_content = await page.content()
                logger.info("html_captured", length=len(html_content))

                # --- Step 7: Capture full-page screenshot ---
                screenshot_bytes = await page.screenshot(full_page=True, type="png")
                screenshot_b64 = base64.b64encode(screenshot_bytes).decode("utf-8")
                logger.info("screenshot_captured", size_bytes=len(screenshot_bytes))

                return ExtractionResult(
                    html_content=html_content,
                    screenshot_base64=screenshot_b64,
                    page_url=page.url,
                    total_items_indicator=total_indicator,
                )

            finally:
                await context.close()
                await browser.close()
                logger.info("browser_closed")

    async def _login(self, page: Page) -> None:
        """Handle dashboard login form.

        Looks for common login form selectors and fills credentials.
        Adapt selectors when the actual dashboard structure is known.
        """
        logger.info("attempting_login")

        # Common login form selectors — adapt to the actual dashboard
        username_selectors = [
            'input[name="username"]',
            'input[name="email"]',
            'input[type="email"]',
            'input[id="username"]',
            'input[id="email"]',
            "#username",
            "#email",
        ]
        password_selectors = [
            'input[name="password"]',
            'input[type="password"]',
            'input[id="password"]',
            "#password",
        ]
        submit_selectors = [
            'button[type="submit"]',
            'input[type="submit"]',
            "button:has-text('Log in')",
            "button:has-text('Se connecter')",
            "button:has-text('Connexion')",
            "button:has-text('Sign in')",
        ]

        # Find and fill username
        for selector in username_selectors:
            element = await page.query_selector(selector)
            if element:
                await element.fill(self._settings.username)
                logger.info("username_filled", selector=selector)
                break
        else:
            raise RuntimeError("Could not find username input field on login page")

        # Find and fill password
        for selector in password_selectors:
            element = await page.query_selector(selector)
            if element:
                await element.fill(self._settings.password)
                logger.info("password_filled")
                break
        else:
            raise RuntimeError("Could not find password input field on login page")

        # Find and click submit
        for selector in submit_selectors:
            element = await page.query_selector(selector)
            if element:
                await element.click()
                logger.info("login_submitted", selector=selector)
                break
        else:
            raise RuntimeError("Could not find login submit button")

        # Wait for navigation after login
        await page.wait_for_load_state("networkidle", timeout=30000)

        # Verify login succeeded — check we're not still on login page
        current_url = page.url
        if "login" in current_url.lower() or "signin" in current_url.lower():
            raise RuntimeError(
                f"Login appears to have failed — still on login page: {current_url}"
            )

        logger.info("login_successful", redirected_to=current_url)

    async def _load_all_pages(self, page: Page) -> None:
        """Handle pagination by clicking 'next' until all data is loaded.

        Supports both "load more" buttons and traditional pagination.
        Adapt selectors when the actual dashboard structure is known.
        """
        next_selectors = [
            "button:has-text('Next')",
            "button:has-text('Suivant')",
            "a:has-text('Next')",
            "a:has-text('Suivant')",
            "[aria-label='Next page']",
            ".pagination-next",
            "button:has-text('Load more')",
            "button:has-text('Charger plus')",
        ]

        page_num = 1
        while True:
            clicked = False
            for selector in next_selectors:
                element = await page.query_selector(selector)
                if element and await element.is_visible() and await element.is_enabled():
                    await element.click()
                    await page.wait_for_load_state("networkidle", timeout=15000)
                    page_num += 1
                    logger.info("pagination_next", page=page_num)
                    clicked = True
                    break

            if not clicked:
                logger.info("pagination_complete", total_pages=page_num)
                break

            # Safety limit to prevent infinite loops
            if page_num > 100:
                logger.warning("pagination_safety_limit_reached", pages=page_num)
                break

    async def _get_total_items_indicator(self, page: Page) -> str | None:
        """Try to extract a 'total items' indicator from the page for completeness verification.

        Looks for common patterns like 'Showing 147 of 147' or 'Total: 147 articles'.
        """
        indicator_selectors = [
            ".total-count",
            ".item-count",
            "[data-total]",
            ".pagination-info",
            ".showing-info",
        ]

        for selector in indicator_selectors:
            element = await page.query_selector(selector)
            if element:
                text = await element.text_content()
                if text:
                    logger.info("total_items_indicator_found", text=text.strip())
                    return text.strip()

        # Fallback: try to find text matching common patterns
        body_text = await page.inner_text("body")
        import re

        patterns = [
            r"(\d+)\s*(?:of|sur|/)\s*(\d+)",
            r"Total\s*:\s*(\d+)",
            r"(\d+)\s*(?:articles?|items?|résultats?)",
        ]
        for pattern in patterns:
            match = re.search(pattern, body_text, re.IGNORECASE)
            if match:
                indicator = match.group(0)
                logger.info("total_items_indicator_from_text", text=indicator)
                return indicator

        logger.warning("no_total_items_indicator_found")
        return None
