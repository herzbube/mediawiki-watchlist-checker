"""Exceptions raised by the library."""


class WatchlistCheckerError(Exception):
    """Base class for all expected errors."""


class ConfigError(WatchlistCheckerError):
    """A parameter is missing or invalid."""


class ApiError(WatchlistCheckerError):
    """The wiki could not be reached or returned an unusable answer."""
