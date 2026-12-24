"""Official Python client for the HyJobs job postings API: https://hyjobs.io/documentation"""

from ._client import DEFAULT_BASE_URL, HyJobs, Jobs, Page, Webhooks
from ._version import __version__
from .errors import (
    APIConnectionError,
    APIError,
    AuthenticationError,
    BadRequestError,
    HyJobsError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
)
from .webhooks import SignatureVerificationError, construct_event, verify_signature

__all__ = [
    "DEFAULT_BASE_URL",
    "HyJobs",
    "Jobs",
    "Page",
    "Webhooks",
    "__version__",
    "APIConnectionError",
    "APIError",
    "AuthenticationError",
    "BadRequestError",
    "HyJobsError",
    "NotFoundError",
    "PermissionDeniedError",
    "RateLimitError",
    "SignatureVerificationError",
    "construct_event",
    "verify_signature",
]
