"""Errors raised by every data source."""


class MinolError(Exception):
    """Base class."""


class MinolConnectionError(MinolError):
    """Temporary problem: network failure, timeout or server error."""


class MinolAuthError(MinolError):
    """Credentials were rejected. Do not retry: repeated failures may lock the account."""


class MinolProtocolError(MinolError):
    """Minol answered in a way we do not understand."""
