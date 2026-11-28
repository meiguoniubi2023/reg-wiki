from __future__ import annotations


class RegWikiError(Exception):
    """Base domain exception mapped to HTTP responses by FastAPI exception handlers."""

    status_code: int = 500

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code


class BadRequestError(RegWikiError):
    status_code = 400


class UnauthorizedError(RegWikiError):
    status_code = 401


class ForbiddenPathError(RegWikiError):
    status_code = 403


class ResourceNotFoundError(RegWikiError):
    status_code = 404


class RateLimitError(RegWikiError):
    status_code = 429


class ModelGatewayError(RegWikiError):
    status_code = 502
