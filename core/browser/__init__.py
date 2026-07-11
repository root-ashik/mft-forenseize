"""Browser Forensics Framework public exports."""

from core.browser.bootstrap import create_browser_engine
from core.browser.correlation import BrowserCorrelationEngine
from core.browser.analytics import BrowserAnalytics
from core.browser.engine import BrowserEngine

__all__ = ["BrowserEngine", "BrowserAnalytics", "BrowserCorrelationEngine", "create_browser_engine"]
