"""Samsung Internet browser parser."""

from __future__ import annotations

from core.browser.chromium_config import CHROMIUM_PACKAGES
from core.browser.parsers.chromium_parser import ChromiumBrowserParser

_config = CHROMIUM_PACKAGES["com.sec.android.app.sbrowser"]


class SamsungInternetParser(ChromiumBrowserParser):
    app_key = _config.app_key
    display_name = _config.display_name
    package_names = (_config.package_name,)
    package_config = _config
