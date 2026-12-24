"""Check that a webhook delivery really comes from HyJobs."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any, Dict, Optional, Union

DEFAULT_TOLERANCE = 300


class SignatureVerificationError(Exception):
    """The ``HyJobs-Signature`` header is missing, malformed, too old, or does not match the body."""


def verify_signature(
    secret: str,
    header: Optional[str],
    body: Union[bytes, str],
    *,
    tolerance: int = DEFAULT_TOLERANCE,
    now: Optional[float] = None,
) -> bool:
    """Whether ``header`` (the ``HyJobs-Signature`` value) signs ``body`` with the webhook ``secret``.

    ``body`` must be the raw body as received, before any JSON parsing. A signature older than ``tolerance``
    seconds (5 minutes by default) is refused, against replays.
    """
    try:
        construct_event(secret, header, body, tolerance=tolerance, now=now)
    except SignatureVerificationError:
        return False
    return True


def construct_event(
    secret: str,
    header: Optional[str],
    body: Union[bytes, str],
    *,
    tolerance: int = DEFAULT_TOLERANCE,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Verify the signature, then return the decoded event (``id``, ``type``, ``created_at``, ``webhook_id``, ``data``).

    Raises :class:`SignatureVerificationError` when the delivery cannot be trusted.
    """
    if not secret:
        raise SignatureVerificationError("No webhook secret given.")
    if not header:
        raise SignatureVerificationError("No HyJobs-Signature header.")
    raw = body.encode("utf-8") if isinstance(body, str) else body
    try:
        parts = dict(p.strip().split("=", 1) for p in header.split(","))
        timestamp = int(parts["t"])
        signature = parts["v1"]
    except (KeyError, ValueError):
        raise SignatureVerificationError("Malformed HyJobs-Signature header.") from None

    expected = hmac.new(secret.encode("utf-8"), str(timestamp).encode() + b"." + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise SignatureVerificationError("The signature does not match the body.")
    current = time.time() if now is None else now
    if abs(current - timestamp) > tolerance:
        raise SignatureVerificationError("The signature is too old.")
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        raise SignatureVerificationError("The body is not JSON.") from None
