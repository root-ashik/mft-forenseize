"""Browser parser package."""

from core.browser.parsers.brave_parser import BraveParser
from core.browser.parsers.chrome_parser import ChromeParser
from core.browser.parsers.edge_parser import EdgeParser
from core.browser.parsers.firefox_parser import FirefoxParser
from core.browser.parsers.samsung_parser import SamsungInternetParser

__all__ = [
    "BraveParser",
    "ChromeParser",
    "EdgeParser",
    "FirefoxParser",
    "SamsungInternetParser",
]
