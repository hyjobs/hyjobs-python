# HyJobs Python client

The official Python client for the [HyJobs API](https://hyjobs.io): structured, deduplicated job postings from 11 European countries (France, Germany, the United Kingdom, the Netherlands, Poland, Sweden, Switzerland, Italy, Belgium, Spain and Ireland), in one JSON schema.

- Search job postings with every filter of the API, and walk through all pages with one loop.
- Receive new, changed and closed job postings on your server with webhooks, and check their signature.
- Typed errors, automatic retries on `429` and `5xx`, no dependency: the standard library only.

[Documentation](https://hyjobs.io/documentation) · [Changelog of the API](https://hyjobs.io/changelog) · [Get a free API key](https://hyjobs.io/signup)

## Install

```bash
pip install hyjobs
```

Python 3.10 or later.

## Quickstart

Create an API key in the [dashboard](https://hyjobs.io/dashboard/keys), then:

```python
from hyjobs import HyJobs

client = HyJobs(api_key="YOUR_API_KEY")

page = client.jobs.list(country=["FR", "BE"], q="data engineer", contract_type="permanent", limit=20)
for job in page.data:
    print(job["title"], "·", job["company"]["name"], "·", job["city"])
```

Every parameter of [`GET /v1/jobs`](https://hyjobs.io/documentation#reference) is a keyword argument. Lists are sent comma separated, booleans as `true` or `false`, and `None` values are left out.

## All the pages

`iterate` follows `next_cursor` until the last page:

```python
for job in client.jobs.iterate(country="DE", remote=True, description=False, max_items=500):
    print(job["id"], job["title"])
```

Each job posting returned counts in your monthly quota. `description=False` leaves the texts out and makes pages several times lighter; fetch a text when you need it:

```python
job = client.jobs.get("JOB_ID")
print(job["description"])  # plain text, or None when the posting has none
```

### Incremental sync

To pick up only what is new since your last run, sort by first seen date and start from the last `first_seen_at` you stored:

```python
for job in client.jobs.iterate(posted_since=last_first_seen_at, sort="first_seen_asc"):
    save(job)
    last_first_seen_at = job["first_seen_at"]
```

## Webhooks

```python
hook = client.webhooks.create(
    name="Data jobs in Benelux",
    url="https://example.com/hyjobs",
    filters={"country": ["BE", "NL"], "q": "data engineer"},
    events=["job.created"],
)
print(hook["secret"])  # shown only once: keep it
```

Also `webhooks.list()`, `get`, `update`, `delete`, `enable`, `disable`, `test`, `rotate_secret` and `deliveries`.

### Check the signature of a delivery

Pass the raw body, before any JSON parsing:

```python
from hyjobs import construct_event, SignatureVerificationError

try:
    event = construct_event(WEBHOOK_SECRET, request.headers["HyJobs-Signature"], request.get_data())
except SignatureVerificationError:
    abort(400)

for job in event["data"]:
    print(event["type"], job["id"])
```

`verify_signature(secret, header, body)` returns `True` or `False` instead. A signature older than 5 minutes is refused. An event may arrive twice: skip an `event["id"]` you have already handled. A full Flask receiver is in [`examples/webhook_receiver.py`](examples/webhook_receiver.py).

## Errors

The API answers errors as [Problem Details (RFC 9457)](https://hyjobs.io/documentation#errors). The client raises:

| Status | Exception | Useful attributes |
|---|---|---|
| 400 | `BadRequestError` | `errors`: one entry per refused parameter |
| 401 | `AuthenticationError` | |
| 403 | `PermissionDeniedError` | `feature`: the plan feature that is missing |
| 404 | `NotFoundError` | |
| 429 | `RateLimitError` | `retry_after`, in seconds |
| 5xx | `APIError` | |
| network | `APIConnectionError` | |

All of them derive from `HyJobsError`, with `status`, `detail`, `problem` (the whole answer) and `request_id`: quote it when you contact support.

```python
from hyjobs import HyJobsError, PermissionDeniedError

try:
    client.jobs.list(city="München")
except PermissionDeniedError as error:
    print("Not in your plan:", error.feature)
except HyJobsError as error:
    print(error.status, error.detail, error.request_id)
```

A `429` or a `5xx` is retried twice by default, after `Retry-After` seconds when the API gives it: `HyJobs(api_key, max_retries=0)` turns that off.

## Options

```python
HyJobs(
    api_key="YOUR_API_KEY",
    timeout=30,      # seconds per request
    max_retries=2,   # on 429, 5xx and network errors
)
```

`client.health()` returns `{"status": "ok"}` when the API is up, without using a key.

## License

MIT
