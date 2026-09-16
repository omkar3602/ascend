"""One place to launch the headless Chrome every Playwright-based service
in this app needs (resume PDF rendering, posting fetch)."""
import logging

log = logging.getLogger(__name__)


def launch(playwright, headless=True):
    # Real Chrome first (what auto-apply installs); bundled Chromium if that
    # channel isn't present on this machine.
    try:
        return playwright.chromium.launch(headless=headless, channel="chrome")
    except Exception as exc:  # noqa: BLE001 - Playwright raises its own Error type
        log.info("chrome channel unavailable (%s); falling back to bundled chromium", exc)
        return playwright.chromium.launch(headless=headless)
