"""Check whether a wiki page appears on a MediaWiki user's watchlist."""

from .checker import CheckResult, check_watchlist
from .config import Settings, load_settings
from .errors import ApiError, ConfigError, WatchlistCheckerError

__version__ = "1.0.0"

__all__ = [
    "ApiError",
    "CheckResult",
    "ConfigError",
    "Settings",
    "WatchlistCheckerError",
    "check_watchlist",
    "load_settings",
]
