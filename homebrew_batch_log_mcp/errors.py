"""Error types shared by the homebrew batch log server."""


class HomebrewError(Exception):
    """Base class for expected, user-facing errors."""


class ValidationError(HomebrewError):
    """Raised when input from a tool call is invalid."""


class NotFoundError(HomebrewError):
    """Raised when a batch cannot be found."""
