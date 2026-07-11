"""Browser Framework parser registration."""

from __future__ import annotations

from typing import Optional

from core.browser.engine import BrowserEngine
from core.browser.parsers.brave_parser import BraveParser
from core.browser.parsers.chrome_parser import ChromeParser
from core.browser.parsers.edge_parser import EdgeParser
from core.browser.parsers.firefox_parser import FirefoxParser
from core.browser.parsers.samsung_parser import SamsungInternetParser


def create_browser_engine(db_path: Optional[str] = None) -> BrowserEngine:
    engine = BrowserEngine(db_path)
    engine.register_parser(ChromeParser())
    engine.register_parser(EdgeParser())
    engine.register_parser(FirefoxParser())
    engine.register_parser(BraveParser())
    engine.register_parser(SamsungInternetParser())
    return engine
