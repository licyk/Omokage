"""Shared helpers for the browser tests."""

import os

import pytest


@pytest.fixture(scope="session")
def browser_channel() -> str | None:
    """The browser to drive, as Playwright names it.

    The suite runs on a real browser a reader is likely to have: ``OMOKAGE_E2E_CHANNEL`` names one
    (``msedge`` while developing on Windows), and a runner without that build falls back to the
    Chromium Playwright installs itself. ``None`` is that bundled Chromium.
    """
    return os.getenv("OMOKAGE_E2E_CHANNEL") or None


@pytest.fixture(scope="session")
def launch():
    """Build a browser whose ``new_page`` is the test's, skipping when Playwright has no browser."""
    from playwright.sync_api import Error

    def start(playwright, channel: str | None = None, **options):
        try:
            return playwright.chromium.launch(channel=channel, **options)
        except Error as error:
            pytest.skip(f"No browser to drive (python -m playwright install chromium): {str(error).splitlines()[0]}")

    return start
