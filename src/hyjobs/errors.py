"""Errors raised by the client. The API answers errors as Problem Details (RFC 9457)."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional


class HyJobsError(Exception):
    """Any error of the HyJobs API.

    ``status`` is the HTTP status, ``detail`` the sentence of the API, ``problem`` the whole JSON answer and
    ``request_id`` the ``X-Request-Id`` header: quote it when you contact support.
    """

    def __init__(
        self,
        message: str,
        *,
        status: Optional[int],
        problem: Optional[Dict[str, Any]] = None,
        headers: Optional[Mapping[str, str]] = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.problem: Dict[str, Any] = problem or {}
        self.headers: Dict[str, str] = dict(headers or {})
        self.detail: Optional[str] = self.problem.get("detail")
        self.request_id: Optional[str] = _header(self.headers, "X-Request-Id")


class APIConnectionError(HyJobsError):
    """The API could not be reached (network, DNS, timeout)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status=None)


class BadRequestError(HyJobsError):
    """400: a parameter was refused. ``errors`` lists one entry per parameter."""

    @property
    def errors(self) -> List[Dict[str, Any]]:
        return self.problem.get("errors") or []


class AuthenticationError(HyJobsError):
    """401: the API key is missing, unknown or revoked."""


class PermissionDeniedError(HyJobsError):
    """403: the plan does not include this. ``feature`` names the plan feature that is missing."""

    @property
    def feature(self) -> Optional[str]:
        return self.problem.get("feature")


class NotFoundError(HyJobsError):
    """404: unknown job posting or webhook."""


class RateLimitError(HyJobsError):
    """429: too many requests, or the monthly quota is used up. ``retry_after`` is in seconds."""

    @property
    def retry_after(self) -> Optional[int]:
        value = _header(self.headers, "Retry-After")
        return int(value) if value and value.isdigit() else None


class APIError(HyJobsError):
    """5xx: an error on the HyJobs side."""


_BY_STATUS = {400: BadRequestError, 401: AuthenticationError, 403: PermissionDeniedError, 404: NotFoundError, 429: RateLimitError}


def error_from_response(status: int, raw: bytes, headers: Mapping[str, str]) -> HyJobsError:
    problem: Dict[str, Any] = {}
    try:
        decoded = json.loads(raw.decode("utf-8")) if raw else {}
        if isinstance(decoded, dict):
            problem = decoded
    except ValueError:
        pass
    message = problem.get("detail") or problem.get("title") or f"HTTP {status}"
    cls = _BY_STATUS.get(status) or (APIError if status >= 500 else HyJobsError)
    return cls(f"{status}: {message}", status=status, problem=problem, headers=headers)


def _header(headers: Mapping[str, str], name: str) -> Optional[str]:
    for key, value in headers.items():
        if key.lower() == name.lower():
            return value
    return None
