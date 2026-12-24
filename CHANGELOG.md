# Changelog

## 0.1.0

First release.

- `HyJobs` client: `jobs.list`, `jobs.iterate` (follows `next_cursor`), `jobs.get`, `health`.
- Webhooks: `webhooks.list`, `create`, `get`, `update`, `delete`, `enable`, `disable`, `test`, `rotate_secret`, `deliveries`.
- `verify_signature` and `construct_event` to check the `HyJobs-Signature` header of a delivery.
- Typed errors from the Problem Details answers, with `request_id`; a 429 or a 5xx is retried after `Retry-After`.
- No dependency: the standard library only.
