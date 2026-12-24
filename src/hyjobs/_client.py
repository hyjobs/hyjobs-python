"""The HyJobs API client: job postings, pagination, webhooks, errors and retries."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, Iterator, List, Mapping, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from ._version import __version__
from .errors import APIConnectionError, HyJobsError, error_from_response

DEFAULT_BASE_URL = "https://api.hyjobs.io"
DEFAULT_TIMEOUT = 30.0

Params = Mapping[str, Any]


def _query_value(value: Any) -> str:
    """Write one query value the way the API reads it: lists comma separated, booleans in lowercase."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple, set)):
        return ",".join(_query_value(v) for v in value)
    return str(value)


def _query(params: Optional[Params]) -> str:
    if not params:
        return ""
    pairs = [(k, _query_value(v)) for k, v in params.items() if v is not None]
    return "?" + urlencode(pairs) if pairs else ""


class Page(dict):
    """One page of ``GET /v1/jobs``: ``data``, ``next_cursor``, ``limit`` and, with ``include_total``, ``total``.

    It is the JSON object itself (a ``dict``), with the response headers of the request in ``headers``.
    """

    headers: Dict[str, str]

    @property
    def data(self) -> List[Dict[str, Any]]:
        return self.get("data") or []

    @property
    def next_cursor(self) -> Optional[str]:
        return self.get("next_cursor")

    @property
    def total(self) -> Optional[int]:
        return self.get("total")


class HyJobs:
    """Client for the HyJobs job postings API.

    >>> from hyjobs import HyJobs
    >>> client = HyJobs(api_key="YOUR_API_KEY")
    >>> page = client.jobs.list(country=["FR", "BE"], q="data engineer", limit=20)
    >>> for job in client.jobs.iterate(country="DE", contract_type="permanent"):
    ...     print(job["title"])
    """

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = 2,
        user_agent: Optional[str] = None,
    ) -> None:
        if not api_key:
            raise ValueError("api_key is required: create one in the HyJobs dashboard, https://hyjobs.io/dashboard/keys")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.user_agent = user_agent or f"hyjobs-python/{__version__}"
        self.jobs = Jobs(self)
        self.webhooks = Webhooks(self)

    def health(self) -> Dict[str, Any]:
        """``GET /health``: ``{"status": "ok"}`` when the API is up. Needs no key."""
        return self.request("GET", "/health", auth=False)

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Params] = None,
        body: Optional[Mapping[str, Any]] = None,
        auth: bool = True,
    ) -> Any:
        """Send one request and return the decoded JSON (``None`` for an empty answer).

        A 429 or a 5xx is retried up to ``max_retries`` times, after ``Retry-After`` seconds when the API gives it.
        Any other error raises a :class:`hyjobs.HyJobsError` subclass.
        """
        url = self.base_url + path + _query(params)
        headers = {"Accept": "application/json", "User-Agent": self.user_agent}
        if auth:
            headers["X-API-Key"] = self.api_key
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        attempt = 0
        while True:
            try:
                with urlopen(Request(url, data=data, headers=headers, method=method), timeout=self.timeout) as response:
                    raw = response.read()
                    return _decode(raw, dict(response.headers.items()))
            except HTTPError as error:
                raw = error.read()
                response_headers = dict(error.headers.items()) if error.headers else {}
                retryable = error.code == 429 or error.code >= 500
                if retryable and attempt < self.max_retries:
                    time.sleep(_retry_delay(response_headers, attempt))
                    attempt += 1
                    continue
                raise error_from_response(error.code, raw, response_headers) from None
            except URLError as error:
                if attempt < self.max_retries:
                    time.sleep(_retry_delay({}, attempt))
                    attempt += 1
                    continue
                raise APIConnectionError(f"Could not reach {self.base_url}: {error.reason}") from None


def _retry_delay(headers: Mapping[str, str], attempt: int) -> float:
    for name, value in headers.items():
        if name.lower() == "retry-after":
            try:
                return max(1.0, float(value))
            except ValueError:
                break
    return min(8.0, 0.5 * (2**attempt))


def _decode(raw: bytes, headers: Dict[str, str]) -> Any:
    if not raw:
        return None
    try:
        value = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise HyJobsError("The API answered something that is not JSON.", status=None, headers=headers) from None
    if isinstance(value, dict) and "next_cursor" in value and "data" in value:
        page = Page(value)
        page.headers = headers
        return page
    return value


class Jobs:
    """``/v1/jobs``: search the job postings and retrieve one."""

    def __init__(self, client: HyJobs) -> None:
        self._client = client

    def list(self, **params: Any) -> Page:
        """``GET /v1/jobs``: one page of job postings.

        Every filter of the API is a keyword argument: ``country``, ``q``, ``contract_type``, ``remote``, ``city``,
        ``posted_since``, ``sort``, ``limit``, ``cursor``, ``description``... Lists are sent comma separated.
        See https://hyjobs.io/documentation#reference
        """
        return self._client.request("GET", "/v1/jobs", params=params)

    def iterate(self, *, max_items: Optional[int] = None, **params: Any) -> Iterator[Dict[str, Any]]:
        """Every job posting that matches, page after page, following ``next_cursor``.

        ``max_items`` stops after that many job postings. Each posting read counts in the monthly quota.
        """
        params = dict(params)
        seen = 0
        while True:
            page = self.list(**params)
            for job in page.data:
                yield job
                seen += 1
                if max_items is not None and seen >= max_items:
                    return
            if not page.next_cursor:
                return
            params["cursor"] = page.next_cursor

    def get(self, job_id: str) -> Dict[str, Any]:
        """``GET /v1/jobs/{id}``: one job posting with its full text."""
        return self._client.request("GET", f"/v1/jobs/{quote(str(job_id), safe='')}")


class Webhooks:
    """``/v1/webhooks``: receive new, changed and closed job postings on your server."""

    def __init__(self, client: HyJobs) -> None:
        self._client = client

    def _path(self, webhook_id: int, action: str = "") -> str:
        return f"/v1/webhooks/{int(webhook_id)}" + (f"/{action}" if action else "")

    def list(self) -> Dict[str, Any]:
        """Your webhooks (``data``) and how many your plan allows (``limit``, ``None`` for no limit)."""
        return self._client.request("GET", "/v1/webhooks")

    def create(
        self,
        *,
        name: str,
        url: str,
        filters: Optional[Mapping[str, Any]] = None,
        events: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Create a webhook. The answer holds its ``secret``: the only time it is shown, keep it."""
        body: Dict[str, Any] = {"name": name, "url": url}
        if filters is not None:
            body["filters"] = {k: _query_value(v) for k, v in filters.items() if v is not None}
        if events is not None:
            body["events"] = list(events)
        return self._client.request("POST", "/v1/webhooks", body=body)

    def get(self, webhook_id: int) -> Dict[str, Any]:
        return self._client.request("GET", self._path(webhook_id))

    def update(self, webhook_id: int, **fields: Any) -> Dict[str, Any]:
        """Change ``name``, ``url``, ``filters`` or ``events``."""
        if isinstance(fields.get("filters"), Mapping):
            fields["filters"] = {k: _query_value(v) for k, v in fields["filters"].items() if v is not None}
        return self._client.request("PATCH", self._path(webhook_id), body=fields)

    def delete(self, webhook_id: int) -> None:
        self._client.request("DELETE", self._path(webhook_id))

    def disable(self, webhook_id: int) -> Dict[str, Any]:
        return self._client.request("POST", self._path(webhook_id, "disable"))

    def enable(self, webhook_id: int) -> Dict[str, Any]:
        return self._client.request("POST", self._path(webhook_id, "enable"))

    def test(self, webhook_id: int) -> Dict[str, Any]:
        """Send a ``webhook.test`` event at once, with no job posting."""
        return self._client.request("POST", self._path(webhook_id, "test"))

    def rotate_secret(self, webhook_id: int) -> Dict[str, Any]:
        """A new signing secret, shown once in the answer; the old one stops signing at once."""
        return self._client.request("POST", self._path(webhook_id, "rotate-secret"))

    def deliveries(self, webhook_id: int, *, limit: Optional[int] = None) -> Dict[str, Any]:
        """The latest deliveries of a webhook, newest first."""
        return self._client.request("GET", self._path(webhook_id, "deliveries"), params={"limit": limit})
