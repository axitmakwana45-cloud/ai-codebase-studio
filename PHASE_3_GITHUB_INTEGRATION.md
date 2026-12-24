# Phase 3 — GitHub Integration Workflow

This guide describes how the GitHub integration in AI Codebase Studio is
organized, what its current API contract is, and how the planned Phase 3 work
fits together. It is intended as a project map for future implementation and
testing. The status notes below reflect the current code, not just the target
roadmap.

## Goal and scope

Phase 3 connects a signed-in Studio user to GitHub, lets them select a
repository, exposes repository and pull-request data, and prepares pull-request
changes for a future risk-analysis engine. GitHub webhooks provide event-driven
updates. PostgreSQL stores application and delivery metadata; Redis and Celery
are intended to keep longer-running work out of FastAPI request handlers.

The current repository import endpoint stores **repository metadata** in
PostgreSQL. It does not clone the repository or import all source files into
PostgreSQL. Repository contents are read from GitHub when requested.

## Current implementation at a glance

| Phase | Current status | What exists |
|---|---|---|
| 3.1 — GitHub API client | Implemented | An asynchronous HTTPX client with authentication, bounded retries, rate-limit handling, and a typed API error. |
| 3.2 — List and import repositories | Implemented | Authenticated repository listing and idempotent metadata import for the selected GitHub repository. |
| 3.3 — Repository and PR APIs | Implemented | Branch, commit, contents, and pull-request listing endpoints. |
| 3.4 — PR changed-file analysis input | Implemented | Changed-file retrieval, normalization, unified-diff parsing, and a versioned risk-input payload. |
| 3.5 — Webhooks | Implemented with limits | Signature verification, delivery deduplication, PR event queuing, and push-event logging. Push processing is not queued. |
| 3.6 — Reliability | Partially implemented | GitHub API retries, unique delivery IDs, and Celery retry configuration exist. PR analysis is still a placeholder; end-to-end reliability and tests can be extended. |

## Architecture and data flow

```text
Browser / frontend
    |
    | authenticated Studio API request
    v
FastAPI route
    |-- verifies signed-in user and repository ownership
    |-- reads that user's GitHub OAuth token from PostgreSQL
    v
GitHubClient (HTTPX) ---- GitHub REST API

GitHub webhook
    |
    v
POST /api/v1/github/webhooks
    |-- validates required headers and raw-body HMAC signature
    |-- reserves X-GitHub-Delivery in PostgreSQL (unique ID)
    |-- queues supported pull_request events
    |-- logs supported push events
    v
Celery task <---- Redis broker/result backend
    |-- updates delivery status
    |-- future: fetch PR changes and run analysis
    v
PostgreSQL delivery record
```

FastAPI routes are registered in `app/main.py`. The GitHub user-facing routes
are in `app/api/v1/github_repositories.py`; webhook handling is in
`app/api/routes/github_webhooks.py`. GitHub HTTP behavior is shared through
`app/services/github/client.py`. Diff normalization and payload construction
are in `app/services/github/pr_diff.py`.

## Phase 3.1 — GitHub API client

`GitHubClient` is an asynchronous wrapper around GitHub's REST API. It:

- Sends requests to `https://api.github.com` with the configured API version
  and JSON media type.
- Requires a non-empty access token and validates timeout/retry configuration.
- Accepts relative API paths beginning with exactly one `/`.
- Retries transport failures and retryable service/rate-limit responses with
  bounded exponential delays.
- Recognizes primary and secondary rate-limit responses and reads
  `Retry-After` or rate-limit reset information when available.
- Raises `GitHubAPIError` with the HTTP status, message, and optional
  documentation URL instead of hiding API failures.
- Supports async context-manager use so the HTTPX client is closed after a
  request scope.

Current defaults are a 10-second request timeout, three retries, and a maximum
retry wait of 60 seconds. A wait longer than that limit is reported to the
caller rather than sleeping for an unbounded time.

## Phase 3.2 — List and import repositories

Both endpoints require the current Studio user to have a connected GitHub OAuth
account with an access token.

### List repositories

`GET /api/v1/github/repositories?page=1&per_page=20`

The route calls GitHub `GET /user/repos`, sorts by most recently updated, and
returns the fields needed by the application: GitHub repository ID, name,
full name, owner, visibility, default branch, URL, description, and update
time. Pagination is bounded to 1–100 items per page.

### Import one selected repository

`POST /api/v1/github/repositories/import`

The request schema is `RepositoryImportRequest`. The route verifies the
repository ID with GitHub (`GET /repositories/{github_repo_id}`), then stores
its metadata for the current user in PostgreSQL. Importing a repository that
the same user already imported returns the existing record rather than adding
a duplicate.

The saved data includes the owner/name identity, GitHub ID, default branch,
visibility, URL, description, and last-sync timestamp. This step does not
download source files.

## Phase 3.3 — Repository and pull-request APIs

These endpoints use the application's internal `repository_id` (the
PostgreSQL record ID), not GitHub's repository ID. Each route checks that the
repository belongs to the current user before calling GitHub.

| Studio endpoint | GitHub endpoint | Purpose |
|---|---|---|
| `GET /api/v1/github/repositories/{repository_id}/branches` | `GET /repos/{owner}/{repo}/branches` | List branch names, protection flags, and latest commit SHAs. |
| `GET /api/v1/github/repositories/{repository_id}/commits` | `GET /repos/{owner}/{repo}/commits` | List commit SHAs, messages, author information, dates, and URLs. |
| `GET /api/v1/github/repositories/{repository_id}/contents?path=&ref=` | `GET /repos/{owner}/{repo}/contents/{path}` | Browse directory entries or read file metadata and UTF-8 text when available. |
| `GET /api/v1/github/repositories/{repository_id}/pulls` | `GET /repos/{owner}/{repo}/pulls` | List pull requests with state, sort, direction, and pagination filters. |

Branch and commit pages default to 20 items and accept up to 100. Pull-request
listing also supports state (`open`, `closed`, `all`), sort, and direction.
Contents requests use the repository's default branch unless a `ref` is
provided. File content is Base64-decoded only when GitHub returns Base64; binary
or non-UTF-8 content is reported as unavailable text rather than being
misrepresented.

## Phase 3.4 — Pull-request changed files and risk input

### Retrieve and normalize changed files

`GET /api/v1/github/repositories/{repository_id}/pulls/{pull_number}/files?page=1&per_page=30`

The route calls
`GET /repos/{owner}/{repo}/pulls/{pull_number}/files` and normalizes each
returned GitHub file into a consistent object containing:

- `filename`, `extension`, and `status`
- `additions`, `deletions`, and `changes`
- `patch` and `patch_available`
- `previous_filename` and `blob_url` when supplied by GitHub
- `is_test_file`, a heuristic based on common test directory and file names
- `diff_summary`, parsed from the patch when one is available

The endpoint returns one page of files. The `per_page` maximum is 100.

### Parse patches

`parse_patch` extracts unified-diff hunk coordinates and counts, plus added and
removed source lines. GitHub may omit patches—for example, for some large or
binary files. Missing or empty patches are represented explicitly with
`patch_available: false` and empty parsed collections.

### Build the stable risk-engine input

`GET /api/v1/github/repositories/{repository_id}/pulls/{pull_number}/risk-input`

The route fetches up to 100 changed files (page 1), normalizes and parses them,
then builds schema version `1.0`. Its `summary` includes file count, GitHub
addition/deletion/change totals, patch availability totals, and parsed
addition/deletion totals. Per-file summaries include extension, status,
statistics, test-file indicator, hunk count, and parsed line counts.

This endpoint is a data-preparation boundary for future ML work. It does not
run an ML model or assign a risk score. For pull requests with more than 100
changed files, multi-page aggregation should be added before treating the
payload as a complete whole-PR analysis.

## Phase 3.5 — GitHub webhooks

### Configuration and endpoint

The settings class loads `GITHUB_WEBHOOK_SECRET` separately from the OAuth
client credentials and access tokens. Configure a dedicated, random webhook
secret in the local environment and in GitHub's webhook configuration. Do not
reuse the OAuth token as the webhook secret or commit real secrets.

The receiver is:

```text
POST /api/v1/github/webhooks
```

Configure GitHub to send JSON and include `pull_request` and `push` events.
For local manual testing, GitHub needs to reach the application through a
public HTTPS endpoint or tunnel. Do not expose a local development server
without a suitable tunnel and secret.

### Verification and response behavior

The receiver reads the exact raw request bytes and verifies
`X-Hub-Signature-256` using HMAC-SHA256 and a constant-time comparison. It also
requires `X-GitHub-Event` and `X-GitHub-Delivery`, parses a JSON object, and
validates event fields before processing.

| Condition | Current response |
|---|---|
| Missing signature or required event/delivery header | `400 Bad Request` |
| Invalid HMAC signature | `403 Forbidden` |
| Malformed JSON or invalid required event data | `400 Bad Request` |
| Duplicate delivery ID | `200`, status `duplicate` |
| Unsupported event or unsupported PR action | `200`, status `ignored` |
| Valid supported event | `200`, status `accepted` |
| PR job cannot be queued | `503 Service Unavailable`, so GitHub can retry |

### Supported event behavior

- `pull_request`: supports `opened`, `reopened`, `synchronize`, and `closed`.
  The route extracts the repository identity, PR number, and head SHA, then
  queues `process_pull_request` in Celery.
- `push`: validates the commits collection and logs repository, ref, commit
  count, and head commit. It currently acknowledges the event but does not
  enqueue a background task.

Other event types and unsupported PR actions are acknowledged as ignored.

### Delivery persistence and deduplication

`GithubWebhookDelivery` stores the delivery ID, event type, status, and
received timestamp in `github_webhook_deliveries`. A database uniqueness
constraint on `delivery_id` prevents concurrent duplicate deliveries from
being reserved twice. The handler returns a duplicate response when that ID
already exists.

The current code removes a newly reserved delivery if PR-task enqueueing fails,
allowing GitHub's retry to be processed again. This improves recovery but is
not an exactly-once guarantee: the database reservation and Redis enqueue are
not one atomic transaction. A transactional outbox or equivalent recovery
mechanism is a future reliability improvement.

## Phase 3.6 — Reliability and testing

### 3.6.1 Duplicate-event protection

Implemented using GitHub's `X-GitHub-Delivery` identifier and a PostgreSQL
unique constraint. Tests should continue to cover sequential and concurrent
duplicate deliveries, as well as recovery after failed queue submission.

### 3.6.2 GitHub API retries and rate limits

Implemented in `GitHubClient` for transport errors, HTTP 429, selected 5xx
responses, and recognized GitHub rate-limit responses. Delays are bounded.
Do not retry authorization errors or other non-transient client errors as if
they were temporary failures.

### 3.6.3 Background jobs — Celery and Redis

Celery is configured in `app/workers/celery_app.py`, with the broker and result
backend configurable through `CELERY_BROKER_URL` and `CELERY_RESULT_BACKEND`.
Both default to local Redis databases (`/0` for the broker and `/1` for results).
The current `process_pull_request` task uses late acknowledgements,
single-task worker prefetch, JSON serialization, delivery status tracking,
and up to three task retries for recognized transient errors.

**Important current limit:** the task is scaffolding, not a completed analysis
pipeline. It records `processing` and `completed` statuses and returns the
event identifiers, but the GitHub fetch and actual PR analysis are still a
TODO. A task can therefore complete successfully without having analyzed the
pull request. Push events also are not queued yet.

As the pipeline is implemented, the worker should fetch the latest PR data,
obtain an appropriate GitHub credential, collect all changed-file pages,
build the risk-input payload, persist or publish the analysis result, and
update the delivery/task status. Consider idempotency for task execution and
stale `processing` deliveries as part of recovery behavior.

For local development, run Redis, the FastAPI app, and a Celery worker in
separate processes. A typical worker invocation is:

```text
celery -A app.workers.celery_app.celery_app worker --loglevel=info
```

On Windows development installations, Celery may require the solo worker pool:

```text
celery -A app.workers.celery_app.celery_app worker --pool=solo --loglevel=info
```

Use the worker mode supported by the installed Celery/runtime version.

### 3.6.4 Automated tests

Tests currently cover the GitHub client, client retries and rate limits,
webhook request validation and event handling, webhook duplicate handling,
and patch parsing. The webhook tests use a test-only secret; no real GitHub
delivery or credential is needed for these automated tests.

Run the suite from the project root:

```text
python -m pytest
```

Useful reliability cases to retain or add:

1. A normal PR file response, a PR with no changed files, and files where
   GitHub omits `patch`.
2. Invalid or inaccessible repository/PR IDs, expired credentials, and
   authorization failures.
3. Pagination boundaries, including a PR requiring more than one page.
4. Primary/secondary rate limits, retry headers, transient network errors,
   exhausted retries, and delays beyond the configured wait cap.
5. Missing webhook headers, invalid signatures, malformed JSON, unsupported
   events/actions, duplicate deliveries, and enqueue failures.
6. Celery retry exhaustion and durable delivery-status recovery.

## Environment and local setup notes

The existing settings class requires the application's database, OAuth, and
session settings, plus `GITHUB_WEBHOOK_SECRET` (minimum length: 32 characters).
Celery's Redis URLs are environment variables read by the Celery app and have
local defaults. Keep `.env` and any real OAuth/webhook credentials private.

Apply the project's Alembic migrations before using PostgreSQL-backed routes
or webhook delivery tracking. The API process and Celery worker must use the
same database configuration; the worker also needs access to the configured
Redis broker/backend.

## Suggested implementation order from here

1. Complete `process_pull_request`: retrieve all changed-file pages, create the
   stable risk-input payload, and persist a real outcome.
2. Decide whether push events should enqueue codebase indexing or other
   background work, and define their task payload and idempotency key.
3. Make delivery reservation and queue submission recoverable across process
   crashes (for example, a PostgreSQL transactional outbox).
4. Add task-state monitoring and recovery for jobs left in `processing`.
5. Extend endpoint and task tests around pagination, authorization failures,
   concurrent duplicate deliveries, Redis failures, and retry exhaustion.
6. Only then integrate the ML risk engine; keep its input schema versioned so
   future feature changes remain explicit and testable.
