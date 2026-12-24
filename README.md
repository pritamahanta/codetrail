# CodeTrail

CodeTrail is being built to investigate questions and proposed changes in GitHub
repositories, with source evidence and focused code maps.

## Current capabilities

- Local TypeScript analysis: top-level functions, source locations, import edges.
- FastAPI health endpoint and validated environment configuration.
- PostgreSQL models and migrations for repositories and commit snapshots.
- Repository registration and lookup API with normalized GitHub URLs.
- Public GitHub default-branch resolution and commit snapshot records.
- Bounded snapshot ZIP downloading with selective TypeScript extraction (CLI).
- Structural indexing into PostgreSQL and a paginated file metadata endpoint.
- API-triggered download/index jobs through Celery and Redis.
- Snapshot-scoped keyword search and bounded source windows with commit citations.
- Persisted, function-aware code chunks for retrieval.
- Explicit, resumable Gemini embeddings in PostgreSQL/pgvector.
- Semantic and hybrid chunk retrieval with embedding-coverage reporting.
- Cited function inventories and import-based file navigation.
- Bounded Gemini investigations with read-only tools, source evidence, and a tool trace.
- Saved investigation reports and paginated per-snapshot history.
- React workspace for snapshot setup, indexing status, and saved report browsing.
- Frontend question submission with saved-report selection and provider-error display.
- Focused import maps derived from investigation evidence and stored file metadata.
- Same-origin hosted frontend/API, owner-controlled writes, and container configuration.

Live generation quality and deployment still need end-to-end verification.

## Layout

```text
backend/
  app/                  FastAPI application, settings, database models/sessions
  analyzer/             Node-based TypeScript analyzer
  fixtures/             Small example repositories
  migrations/           Alembic schema history
  tests/                Analyzer, API, and database tests
  analyze.py            Local analyzer CLI
  alembic.ini           Migration configuration
  requirements.txt      Runtime dependencies
  requirements-dev.txt  Runtime and test dependencies
  .env.example          Configuration template
compose.yaml            Local PostgreSQL service
frontend/               React/Vite snapshot workspace and report browser
```

Frontend code lives at the repository root. Personal study notes in
study/ and docs/ are ignored by Git, as are local environment files.

## Setup

Requirements: Python 3.11+, Node.js 22.12+, npm, and Docker with Compose for local
PostgreSQL. Run from the repository root:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
npm ci --prefix analyzer --ignore-scripts
```

Copy backend/.env.example to backend/.env if that file does not already exist.
The default database URL uses localhost:5434 and the local Compose credentials.
For an external database, configure CODETRAIL_DATABASE_URL in backend/.env using
a postgresql+psycopg:// URL and the provider's required TLS parameters.

Start PostgreSQL from the repository root in another terminal:

```bash
docker compose up -d --wait db
```

From backend/ with the virtual environment activated:

```bash
python -m alembic upgrade head
python -m alembic current
python -m alembic check
python analyze.py
python -m unittest discover -s tests -v
python -m uvicorn app.main:app --reload
```

Expected: migration 0005 (head), no schema differences, three example files,
three functions, two import edges, and 112 passing tests. Database tests use
temporary SQLite files; the Alembic commands above verify the actual PostgreSQL
connection and schema separately.

- Health endpoint: http://127.0.0.1:8000/health
- Interactive API documentation: http://127.0.0.1:8000/docs

The health endpoint returns {"status":"ok"} and checks HTTP liveness only.
Application startup does not create tables; use Alembic for schema changes.
Compose database data persists in a named volume across container restarts.

## Repository API

POST /repositories with a JSON body:

```json
{"url": "https://github.com/pritamahanta/codetrail"}
```

The response contains id, owner, name, and created_at. New records return 201;
repeat submissions return the same record with 200. GET /repositories/{id}
retrieves the record. Invalid inputs return 422; unknown IDs return 404.

Registration normalizes case, an optional .git suffix, and a trailing slash.
Only HTTPS github.com owner/repository URLs are accepted. Registration does not
verify existence, visibility, access permissions, or start indexing. Snapshot
creation performs the separate public-GitHub verification described below. Repository indexes are shared. Production write access and optional account login are described below.

## Analysis limits

The analyzer reads source without executing it. It handles .ts files excluding
declaration files, top-level functions/function-valued variables, and resolvable
imports. It skips symlinks and common dependency/build directories. It does not
load the target tsconfig or guarantee full module resolution. Import edges do
not establish runtime execution order.

## Snapshot API

POST /repositories/{id}/snapshots (no body) checks GitHub metadata, resolves the
current default branch to a commit SHA, and persists a snapshot. A new commit
returns 201; an existing repository/commit pair returns the same snapshot with
200. GET /snapshots/{id} retrieves its state.

Creating a snapshot leaves it pending: this request does not download code
or enqueue indexing. A later request after the branch advances creates another
snapshot without changing the earlier record. Branch selection is not configurable
yet. Renamed/transferred repositories are not automatically followed; register
the current URL if GitHub redirects the old one.

GitHub calls are unauthenticated and subject to GitHub's public API limits.
Missing/unavailable repositories and empty repositories return 422; upstream
access/rate-limit responses return 503; timeouts return 504; unexpected upstream
responses return 502. Unknown local repository/snapshot IDs return 404.

Tests mock the GitHub API and use local SQLite; verify live GitHub access using
the snapshot endpoint in /docs with your PostgreSQL database running.

## Download a snapshot for local analysis

From backend/ with the virtual environment activated, pass an existing snapshot
UUID returned by the API:

```bash
python -m app.analysis.download SNAPSHOT_UUID
```

The command reads the saved repository and commit from the database, downloads
that exact commit, and prints the source directory. Files are stored under the
Git-ignored root .data/snapshots/{id}/source, alongside a manifest.json containing
the SHA and retained file paths. To inspect the downloaded code structure:

```bash
python analyze.py ../.data/snapshots/SNAPSHOT_UUID/source
```

Only UTF-8 .ts files are retained, excluding .d.ts and common dependency/build
folders. TSX and other languages are not supported in this increment. No code is
executed and no dependencies are installed from the downloaded repository.
Downloading alone leaves the snapshot pending; this command does not run indexing. Repeating a completed download reports its existing path without
replacing it.

Limits: 10 MiB downloaded ZIP, 50 MiB declared total expanded archive content,
3,000 ZIP entries, and 2 MiB per retained source file. Unsafe paths, links,
unsupported ZIPs, and repositories with no supported files are rejected. Work
is published only after extraction completes; failures discard temporary files.
Tests use synthetic ZIPs and mocked downloads; verify real downloading locally.

## Persist the structural index

After downloading, run from backend/:

```bash
python -m alembic upgrade head
python -m app.analysis.index SNAPSHOT_UUID
```

Migration 0002 adds source_files. Each row stores source content plus function
and import metadata for a snapshot/path. The indexer checks manifest identity,
file-set consistency, and source ranges before saving all rows transactionally.
It moves a pending/failed snapshot through indexing to ready, or records failed
if source analysis fails. A ready snapshot is reused; this CLI does not force
rebuild it. Ready currently means structural indexing, not semantic retrieval.

GET /snapshots/{id}/files?offset=0&limit=50 returns paginated paths and function/
import metadata, without full source content. Unknown IDs return 404; snapshots
that are not ready return 409. Limit must be between 1 and 100.

The CLI requires the download folder and Node dependencies. If interrupted hard
while indexing, a snapshot may remain indexing; worker resubmission can recover
it after the former worker lock expires. Functions/imports are
stored as per-file JSON initially; richer symbol navigation can be added later.

## Background download and indexing

From the repository root, start the infrastructure:

```bash
docker compose up -d --wait db redis
```

Install updated requirements in backend/. Run the API in one terminal and this
worker in another, both from backend/ with .venv activated:

```bash
python -m celery -A app.workers.celery_app:celery_app worker --loglevel=info --pool=prefork --concurrency=1
```

API and worker must use compatible code/configuration and the same database and
broker. Local CLI operations should share the worker's root .data directory when
reusing downloaded source. The default broker is redis://localhost:6380/0; override it with
CODETRAIL_REDIS_URL when needed. This local setup targets Linux prefork workers.
Do not run CLI processing concurrently with worker jobs for the same snapshot.

POST /snapshots/{id}/index queues downloading and structural indexing, returning
202 with a task_id. Already-ready snapshots return 200 without queuing work.
An unavailable broker returns 503; the API does not mark the snapshot ready.
Poll GET /snapshots/{id}, then read /files when ready. Pending includes the queue
and download phases; indexing starts during analysis. No separate Celery result
backend is used, and task_id is not a snapshot ID.

Normal processing failures set failed; fix the cause and resubmit. Duplicate
worker messages use a per-snapshot Redis lock. A 300-second lock lease outlasts
the 180-second hard worker limit; busy jobs retry after ten seconds. Worker-loss
redelivery is configured, but this is not exactly-once execution or an atomic
transaction between PostgreSQL and Redis. After ambiguous publish/network
failures, resubmission is safe for completed snapshots. Persisted Redis AOF data
and PostgreSQL remain separate systems. Tests mock Redis and downloads; verify
live queue delivery locally before relying on it.

## Keyword search and source reading

Both endpoints require a ready snapshot and read the saved database index; they
do not download code or call an LLM.

- GET /snapshots/{id}/search?q=applyForJob&limit=10
- GET /snapshots/{id}/files/{file_id}/source?start_line=1&limit=80

Search is a case-insensitive literal substring match over paths and source
content. It does not perform regex, token-based full-text search, or semantic
retrieval. Percent/underscore characters are treated literally. Path matches get
a simple ranking bonus; ties sort by path. Query length is 1–120 characters,
result limit 1–20, and has_more indicates additional matching files. Each hit
includes file_id, path, a source line, a short excerpt, and an exact-commit URL.
For a path-only match, the excerpt starts at the file's first line.

Pass file_id from a search result or the files-list endpoint to read source.
Line numbers are 1-based; the requested limit is 1–200 lines (default 80).
Responses include actual start/end lines, total_lines, content, commit SHA, and
a source URL. Out-of-range starts return 422. Windows over 20,000 characters
return 413; request fewer lines. Very long individual lines may remain unreadable
through this endpoint. Search snippets are capped at 400 characters.

Unknown snapshots/files return 404, and non-ready snapshots return 409. File IDs
are scoped to their snapshot. This initial keyword implementation scans matching
source text in SQL and is intended for bounded small repositories, not large
multi-repository search. POST search provides the separate hybrid retrieval path.

## Code chunks

Migration 0003 adds code_chunks. New structural indexes create chunks in the same
transaction as source files. Existing ready snapshots need a one-time backfill,
from backend/ with .venv activated:

```bash
python -m alembic upgrade head
python -m app.analysis.chunks SNAPSHOT_UUID
```

GET /snapshots/{id}/chunks?offset=0&limit=10 returns stored chunks with file IDs,
names where available, line ranges, source content, and commit-specific URLs.
Limit is 1–20. This endpoint requires a ready snapshot. A ready snapshot created
before this migration may have no chunks until backfilled.

The v1 chunker uses top-level function ranges when available and bounded windows
for surrounding code. Larger sections are split with up to five overlapping
lines. Chunks contain at most 60 lines and 6,000 characters. Empty sections and
individual lines longer than 6,000 characters are omitted from chunks, but their
source remains stored. These are character limits, not model token limits.
Stable chunk IDs depend on file ID, source range, version, and content. Repeating
a backfill replaces only that snapshot's chunks transactionally with stable IDs
for unchanged chunks. Chunking does not call Gemini or create embeddings yet.
Backfill preserves unchanged chunk rows and their embeddings. Changed or removed
chunks invalidate dependent embeddings through foreign-key cascading. Do not run
chunk rebuilding concurrently with embedding generation. Restart API/worker after
installing this patch so they load the new indexing code.

## Gemini embedding generation

The fixed profile uses gemini-embedding-2, 768 dimensions, and v1 code-retrieval
formatting. One request embeds one chunk; query embeddings use the matching code
retrieval prefix. Keys are sent in a header, not a URL. Oversized provider input
is rejected with autoTruncate=false. Returned vectors must be finite, nonzero,
and exactly 768-dimensional; the client normalizes them before persistence.

Migration 0004 enables vector and adds chunk_embeddings. The local database image
now includes pgvector while retaining PostgreSQL major version 17 and the existing
named volume. The Redis named-volume indentation is also corrected. Before
recreating the database container, stop API/worker and back up the running DB:

```bash
docker compose config --quiet
mkdir -p .data/backups
docker compose exec -T db pg_dump -U codetrail -d codetrail -Fc > .data/backups/before-pgvector.dump
docker compose pull db
docker compose up -d --wait db redis
```

The backup command requires the existing database container to be running. Check
that it succeeds before continuing. This setup reuses the named data volume; it
does not require deleting data. For external PostgreSQL, install/enable pgvector
on that server instead of using the local image steps.

From backend/, activate .venv, install requirements-dev.txt, run Alembic upgrade
head, and add CODETRAIL_GEMINI_API_KEY to backend/.env. Then:

```bash
python -m app.analysis.embed SNAPSHOT_UUID --limit 1
```

The command sends selected source chunks to Gemini. It stores each successful
embedding immediately, skips existing rows for this profile, and reports progress.
After a one-chunk live check, repeat with --limit 10 (default) or up to 100 per run.
Provider charges/quotas depend on the key/project; no free access is assumed.
If a request fails, previously committed embeddings remain saved. Retry after
fixing access or quota issues. Run one generator per snapshot to avoid duplicate
provider calls; database uniqueness alone does not prevent duplicated API costs.

GET /snapshots/{id}/embeddings reports total/embedded/pending chunk counts without
returning vector arrays. Snapshot ready status still means structural indexing;
it does not mean all embeddings exist. API/worker jobs do not automatically make
embedding calls in this version. Semantic and hybrid search are available through POST /snapshots/{id}/search.

Tests use mocked Gemini and JSON-backed SQLite columns. They validate migration
shape and vector serialization logic, not PostgreSQL vector execution or live
provider compatibility. Run alembic check and the one-chunk command against your
actual PostgreSQL/Gemini setup before relying on the integration.

## Semantic and hybrid search

POST /snapshots/{id}/search accepts:

```json
{"query": "Where is the application deadline checked?", "mode": "hybrid", "limit": 5}
```

A ready snapshot is required. mode is semantic or hybrid (default); limit is 1–10.
Queries are normalized whitespace strings of 1–1,000 characters. This endpoint
returns code candidates and citations, not a generated answer or change plan.

Semantic retrieval makes one Gemini query-embedding call, then uses PostgreSQL
pgvector cosine distance over vectors matching the snapshot and embedding
profile. It uses exact search initially, without an approximate vector index.
Hybrid retrieval combines up to 30 semantic and 30 keyword chunk candidates.
Keyword extraction uses at most ten distinct ASCII identifier-like terms, a
small stopword list, and simple path/name/content weights. It is not BM25 or
language-aware parsing. Reciprocal rank fusion uses 1/(60 + rank), deduplicates
chunk IDs, and returns at most the requested limit. rank_score is a ranking
value, not a confidence probability. cosine_distance is null for keyword-only
hits. Adjacent overlapping chunks can both appear.

Responses show total_chunks, embedded_chunks, semantic_used, warnings, and items
with source code, line ranges, matched_by, and commit-specific URLs. Partial
embedding coverage is reported explicitly. Hybrid mode with zero embeddings
returns keyword results without a Gemini call; semantic-only mode returns 409.
If vectors exist but Gemini access fails, return 503 rather than silently
switching to keywords. Missing snapshots return 404, non-ready snapshots 409,
and invalid inputs 422. POST search can use provider quota; GET search remains
the local literal keyword endpoint.

Tests validate PostgreSQL SQL compilation, rank fusion, real SQLite keyword
queries, and endpoint behavior with mocked Gemini/vector execution. They do not
execute the cosine operator in SQLite. Verify the live endpoint against your
PostgreSQL database, and judge result relevance using known questions before
claiming retrieval accuracy. No new migration or dependency is needed here.

## File navigation

For an indexed file ID in a ready snapshot:

- GET /snapshots/{id}/files/{file_id}/functions?offset=0&limit=20
- GET /snapshots/{id}/files/{file_id}/neighbors?direction=both&offset=0&limit=20

Function results include the stored name, kind, 1-based source ranges, an index
within the file inventory, and exact-commit URLs. This is the analyzer's top-level
function inventory; class methods, nested functions, and runtime calls are not
fully indexed. Use the source endpoint to inspect the corresponding code.

Neighbors uses stored import declarations. direction is incoming, outgoing, or
both. Resolved records identify source and target files and cite the import line.
Unresolved outgoing imports retain their specifier, with resolved=false and null
target fields. This can include external packages and unsupported resolution;
it does not prove the import is broken. No target node is invented. Incoming
navigation includes only resolved targets within the selected snapshot.

Both endpoints return total, offset, limit and items; limit is 1–100. Requests
for unknown/cross-snapshot files return 404 and non-ready snapshots return 409.
Reverse lookup scans import metadata within the bounded snapshot, not full
source content. It is not a database-indexed global reference search. These
relationships establish imports, not function calls, execution order, or proof
that a proposed change will affect every connected file. No Gemini request is
made by navigation. No new migrations or reindexing are required.

## Read-only investigations

Install the updated requirements (Python 3.11+, tested on 3.12) and restart the
API. Set CODETRAIL_GEMINI_API_KEY in backend/.env. CODETRAIL_AGENT_MODEL defaults
to gemini-4-hydrogen and can be changed to a Google model supporting function
calling and structured output. The generation model is separate from the fixed
embedding profile; changing it does not require regenerating embeddings.

POST /snapshots/{id}/investigations accepts:

```json
{"question": "Find a function that validates input and explain its behavior.", "use_semantic": false}
```

The snapshot must be ready. Gemini chooses among search_code (literal keyword or
hybrid retrieval), read_source (bounded source windows), and inspect_file
(functions/import neighbors). It receives each tool result and chooses the next
step until it returns structured findings, proposed changes, and uncertainties.
Proposed changes are text only; this agent does not modify or execute code.
Repository source and tool results are sent to Gemini during the investigation.

Each finding/change must cite evidence IDs issued by read_source or the verified
source_evidence window attached to search_code's top hit (at most four automatic
24-line reads per investigation, with the same source-size and snapshot checks).
Search excerpts and import metadata alone are not citable. The response
includes those source windows, immutable commit URLs, and tool names/arguments,
success flags, durations and result sizes. Invented evidence IDs trigger a retry.
This validates citation provenance, not whether each claim follows logically from
the cited code. Inspect findings manually; imports do not prove runtime effects.

use_semantic=false skips query embeddings but still uses Gemini for generation.
When true, hybrid search is available only if the snapshot has stored embeddings,
with at most two attempts per investigation. Coverage counts are returned even
when partial. A tool failure is reported to the model as an error; its trace shows
ok=false. The model may then use another tool or report insufficient evidence.

Execution limits: six model requests, ten tool calls, 24,000 input tokens and
6,000 output tokens across model requests, with max_tokens=2,200 per response.
There is a 90-second agent-run timeout and a 25-second model-request timeout;
embedding HTTP calls use a 20-second timeout. Token limits are checked around
requests, so they are not hard provider billing caps. Network/thread cleanup can
extend elapsed time beyond the agent timeout. Budget/timeout stops return 200
with status=limit_reached, empty findings, collected evidence and an uncertainty.
Other normal statuses are answered and insufficient_evidence.

This version runs synchronously within the API request, saves returned reports,
and does not offer background polling. Unknown snapshots return 404, non-ready snapshots 409,
and invalid questions 422. Missing keys, model-access/quota errors and exhausted
output-validation retries return 503 with a short explanation. Model access and
charges depend on the configured Gemini project. Hosted investigations obey the write-access mode, optional account login, public quota and concurrency guard described below.

Tests run the actual PydanticAI loop with a scripted FunctionModel, SQLite and
mocked hybrid retrieval. They cover source reads, tool traces, citation retry,
snapshot isolation, API threading and execution budgets. They do not establish
live Gemini quality, cost or access. Verify a real question against known source
before treating the investigation feature as ready for a demo.

## Saved investigations

Run python -m alembic upgrade head from backend/ before using this feature.
Migration 0005 adds investigation_reports. It does not change source files,
chunks, embeddings, or the generation model. No reindexing is needed.

The POST investigation response keeps the existing result fields and adds id
(the saved report UUID) and created_at (when the result was stored). Responses
with status answered, insufficient_evidence, or limit_reached are saved together
with the exact evidence windows, source URLs, tool trace, model and usage counts.
Provider failures still return 503 without creating a report.

- GET /investigations/{id} reopens the stored full response.
- GET /snapshots/{id}/investigations?offset=0&limit=20 lists report summaries.

Both GET endpoints read only the database and never call Gemini. History items
contain id, question, status and created_at; the page includes snapshot_id,
offset, limit and has_more. Ordering is newest stored timestamp first, with UUID
as the tie-breaker. Limit is 1–50. Empty histories, including pending snapshots,
return an empty page. Unknown report/snapshot IDs return 404 and invalid IDs or
pagination parameters return 422. Report IDs are separate from snapshot/file IDs.

The POST checks the report table before running Gemini. A missing migration or
unavailable database returns 503. If storage fails after generation, the response
explicitly says the investigation ran but could not be saved. There is no atomic
transaction across Gemini and PostgreSQL: repeating a POST runs the model again
and may spend quota again. There is no question cache or idempotency key yet.
Reports are stored only on completion; there is no running-job history or automatic
whole-investigation retry. A lost HTTP response can leave a saved report; check history before retrying.

The same investigation POST accepts the exact header `Accept: text/event-stream`
for live tool progress (JSON remains the default). SSE events are `started`,
`tool_started`, `tool_finished`, `saving`, then one terminal `result` (the saved
report) or `error` (status and detail). Keep-alive comments are sent during quiet
periods. Validation/admission failures before streaming retain their HTTP status.
Progress contains only tool names, sequence numbers, success and duration, not
tool arguments or source text. Disconnecting does not cancel the bounded
investigation; refresh history before submitting again. Public quotas, owner
access, keyword-only public searches and the public concurrency guard also apply
to streaming requests.

Migration 0007 adds chat sessions. A session belongs to a single snapshot
and stores only a SHA-256 digest of a browser credential. The database rejects
cross-snapshot report attachment. Existing reports remain unassigned and
public, including the demo history. Session-linked reports are not included
in legacy history or readable with only a report ID.

The legacy chat API accepts a 32-byte random browser key encoded as 64 lowercase
hex characters in the `X-CodeTrail-Chat-Key` header. Treat it as a bearer
credential; never put it in URLs or logs. Browser-key chats do not yet use account login or
cross-device recovery. The browser UI persists this key locally. Clearing site data removes access to those chats.
- GET /chat-sessions?offset=0&limit=20 lists the browser's saved sessions.
- PATCH /chat-sessions/{id} with `{"title":"New name"}` renames an owned session.
- POST /snapshots/{id}/investigations with `new_chat: true` creates a session
  atomically with the first saved report (and returns its chat_session_id).
  Pass `chat_session_id` instead to append to an existing session. Omitting
  both fields retains the legacy public investigation behavior only when authentication is disabled.
- GET /snapshots/{id}/investigations?chat_session_id={chat_id} lists only
  that owned session. Without the parameter it returns shared legacy reports.
- GET /investigations/{id} also checks the account or browser-key ownership for session reports.

Normal JSON and SSE use the same save path. New chat creation shares the
existing investigation quotas; merely opening, listing or renaming sessions
does not call Gemini. Owner API tokens do not bypass chat ownership checks.
Questions are still independent agent runs, not contextual conversations.
The session UI starts new chats as local drafts, lists saved chats across snapshots, restores the last selection, and keeps shared repository history read-only. Legacy API clients can still submit shared investigations.
Once owned sessions exist, do not roll back to an older API that lacks chat
access checks: that code could expose scoped reports. Schema downgrade is
blocked once sessions exist.



### Optional Google account login and private chat ownership

Migration 0008 adds accounts and server-side login sessions. Google OpenID
Connect authenticates users by its stable subject identifier, not their email.
The app issues a seven-day HttpOnly session cookie and stores only its hash in
the database. Logout revokes the session. Google tokens are not persisted.

Migration 0009 adds a nullable account foreign key to each chat session.
A database constraint requires exactly one owner (account or browser-key digest).
A signed-in user sees and modifies only their account's chats, across devices.
Questions always create or append to a private chat attached to the selected
snapshot, even if a signed-in client omits the new-chat flag. Report detail,
history, rename and investigation creation verify ownership on the server.
Account sessions also require the configured Origin for chat writes.

When login is enabled, sign-in is required for public repository analysis and
new investigations. The owner token still permits non-chat maintenance writes,
but cannot bypass account chat ownership. Public account quotas and keyword-only
retrieval restrictions remain in effect. Guests can browse shared legacy reports and
existing browser-owned chats using their original key; those old chats are
read-only and are not automatically imported into accounts. Sign out to see
them again. Public source indexes and embeddings remain shared.

The frontend verifies the session before opening a workspace. The sidebar
account menu supports Google sign-in, switching accounts and logout. Private
chat history is loaded from the API rather than browser storage. Account
switches remount the workspace, clearing the previous account's composer,
report cache, selected map and in-memory owner token. Recent repository versions
for signed-in accounts are in-memory only; saved chats still reopen their
snapshot across devices. Legacy browser preferences stay separate.

Tabs recheck the session on focus/visibility changes and use a same-origin
BroadcastChannel to signal account changes. Account-scoped API requests carry
an expected account ID (or guest marker) to reject stale tabs if the cookie has
changed. This header is not an authentication credential; the server validates
the actual session and ownership. Authentication-disabled behavior is preserved.
Never downgrade with account-owned chats. Questions still run independently,
without conversational memory. Configure and verify OAuth locally before enabling
it on the hosted application; see the deployment checks below.

To test locally, create a Google OAuth **Web application** client and register
the exact callback URL `http://127.0.0.1:5173/api/auth/google/callback`.
For deployment the callback is `https://YOUR_HOST/api/auth/google/callback`.
Set all four values in the backend environment:

```dotenv
CODETRAIL_GOOGLE_OAUTH_CLIENT_ID=your-client-id
CODETRAIL_GOOGLE_OAUTH_CLIENT_SECRET=your-client-secret
CODETRAIL_AUTH_ORIGIN=http://127.0.0.1:5173
CODETRAIL_AUTH_FLOW_SECRET=your-random-secret
```

Generate the flow secret using `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
Use the exact HTTPS frontend origin in production. Never commit credentials.
Upgrade Alembic to head before enabling login. With the local backend and Vite
running, open `http://127.0.0.1:5173` and choose Sign in with Google in the
sidebar. After the redirect, `/api/auth/me` returns the signed-in account.
Use the account menu to switch accounts or sign out. Logout uses POST
`/api/auth/logout` from the configured origin.

History tests cover persistence across app restart, all three returned statuses,
snapshot scoping, pagination, failure handling and migration preflight, using
SQLite and mocked agent results. The migration suite upgrades/downgrades the
schema and compares model metadata. Live PostgreSQL migration and Gemini answer
quality remain separate checks.

## Local frontend

The React workspace connects a public repository, opens its current default-branch
snapshot, or reopens an existing snapshot UUID. Analyze repository queues indexing
when needed; the existing Redis/Celery worker must be running. Pending
and indexing snapshots refresh every three seconds until ready/failed. Failed
requests stop polling and show an error; Refresh retries the read.

Run FastAPI on 127.0.0.1:8000, then in another terminal from the repository root:

```bash
cd frontend
npm ci --ignore-scripts
npm run dev
```

Open http://127.0.0.1:5173. The Vite server forwards /api requests to FastAPI,
removing the /api prefix. No API key is configured in browser code, and no CORS
change is needed for this local proxy. Node.js 22.12+ is required by this setup.
For the legacy browser workspace the sidebar remembers the last opened snapshot
and up to 12 recent versions in localStorage. Signed-in accounts keep recent versions
in memory and load saved chats from the server. Owner tokens are held in memory only.

The center panel shows a chat-style, chronological page of up to six saved
questions and answers, with older/newer navigation and manual refresh. The right
inspector shows the selected report’s import map, cited source windows, and tool
activity in separate tabs. Citation buttons open the relevant source window.
Report details are cached in memory (up to 30); only the selected map loads import
relationships. On narrow screens the inspector sits below the transcript.
Investigation findings, proposed changes and uncertainties render safe Markdown
formatting (inline code, emphasis, lists and fenced code). Raw HTML, arbitrary
links and remote images from the model are not rendered as interactive content.
Verified citation buttons remain separate. Answers can be copied with their
citation IDs and source references; individual source windows can be copied verbatim.
TypeScript source windows use syntax highlighting and inclusive repository line
numbers when the content matches the recorded range. Exact inline code paths
and contained line references link only to source windows cited by the claim.
The code map supports bounded zoom, background dragging, keyboard navigation
and a fit control without re-fetching import relationships.
The full-height workspace prioritizes saved chats and a visible New chat action.
Repository controls expand from the active commit summary; owner access, appearance
and API documentation are grouped under Settings. Empty drafts center the composer
and suggested questions. Light and dark themes use neutral surfaces with blue accents.
Compact layouts retain edge toggles so the panels remain accessible when closed.
The sidebar appearance section provides system, light and dark themes and documents
Alt+Shift+L / R / K shortcuts for repository navigation, investigation details
and focusing the question input. Theme preference is stored in the browser.
Opening snapshots, queuing indexing, and reading history do not call Gemini.
New and saved chats for ready snapshots include a question form. It submits one new investigation,
shows the returned answer and refreshes history. Semantic search is optional and
only available to the agent when vectors exist; turning it off still uses Gemini
for generation. The question is whitespace-normalized and limited to 2,000
characters. Questions are independent runs, not a conversation with shared memory.

Investigation requests wait up to 120 seconds in the browser; ordinary reads keep
their 15-second timeout. While running, duplicate submission and snapshot switching
are disabled. The browser does not repeat the POST automatically. The chat uses
the SSE response to show the current tool, recent tool calls with outcomes and
durations, and report saving. It does not invent progress percentages or stream
unvalidated model text. The final saved report replaces the transient progress.
An older API returning JSON to the same request remains supported.
Provider errors are shown inline and the question is retained. After an ambiguous
timeout or lost connection, refresh history before retrying: the server may have
saved the result even though the browser did not receive it. Closing/reloading the
page can abort its connection but does not guarantee cancellation on the server.
The form does not generate missing embeddings or apply suggested code changes.

The static build and DOM interaction checks use a mock API, not paid generation.
They verify submission, duplicate prevention, report/history updates, provider
error display and snapshot locking. Live Gemini quality and visual browser checks
remain separate checks.

To verify the static build:

```bash
npm run build
npm run preview
```

Preview runs on http://127.0.0.1:4173 with the same local API proxy. dist/ and
node_modules/ stay ignored. FastAPI can serve the built frontend and /api aliases
from one origin as described below; Vite's local servers are not the production
deployment. Account ownership and operator write access are separate; there are no role-management features.

## Focused code maps

Opening a saved report builds a small file map using its evidence file IDs and the
existing snapshot-scoped neighbors endpoint. The left column contains files read
as source evidence; the right column contains import context. A context file that
was also read as evidence is placed in the evidence column. These are files, not
function/symbol nodes. Some collected evidence may not be cited by a final claim.

Arrows mean source file imports target file. Repeated declarations between the
same file pair share one arrow; selecting either file lists the exact import-line
links. Evidence files link back to their stored source windows. Click a file or
focus it and use Enter/Space to select it. Selecting a file highlights its shown
relationships. Imports do not establish function calls, runtime order, change
impact, or support for a model claim.

The map queries at most the first six distinct evidence files, requesting up to
20 incoming/outgoing import records for each. It retains at most 12 nodes and
18 unique directed file-pair arrows. It does not recursively expand context files.
Long labels are shortened in the drawing; the selected-file panel and node title
retain full paths. The diagram scrolls horizontally on narrow displays.

Unresolved imports never produce invented target nodes and are counted separately
within loaded pages. Truncated pages, graph limits and failed file lookups produce
visible warnings. Absence of an arrow is not proof of no relationship. A report
with no evidence gets an empty-map explanation. A failed lookup still leaves the
known evidence files visible. Response snapshot, commit and file identities must
match the report before import metadata is used.

This uses database-only GET requests, with no Gemini calls, new dependency,
migration or reindexing. The graph is rebuilt from indexed metadata when a report
is opened; it is not a separately persisted graph artifact. It is a bounded view,
not a full-repository graph, call graph or guaranteed change-impact analysis.

From frontend/, run node --test tests/codeMap.test.js and npm run build. Graph
tests cover evidence grouping, arrow direction, repeated import sites, unresolved
targets, self imports, capacity limits, and incomplete lookup warnings. Visual
layout and real repository relevance still need local browser verification.

## Provider resilience and live verification

Generation now shares at most two extra HTTP-503 attempts across one investigation.
The failed model request is retried with the same messages after exponential
backoff (1–1.5 seconds, then 2–2.5 seconds). Completed repository tools are not
re-executed by this retry layer. Only 503 is eligible: authentication, invalid
input, quota errors, other statuses and generic network failures fail without
this automatic retry. The provider SDK's own retries remain disabled to avoid
multiplying attempts. The existing 90-second agent-run timeout includes retries.

The result adds provider_retries (default zero when reopening older reports).
model_requests counts logical agent/model turns; provider_retries counts additional
transport attempts. The six-turn limit plus two extra attempts allows at most
eight underlying generation attempts per investigation. Failed-attempt usage may
not appear in returned token counts, so these are not exact billing measurements.
This policy does not change embedding requests, browser POST retries, or report
persistence. Continued provider unavailability still fails after the retry budget.

With FastAPI running and a ready snapshot, run from backend/ with .venv activated:

```bash
python -m app.analysis.verify SNAPSHOT_UUID --question "Explain a function you know exists in this snapshot."
```

This makes one investigation POST and therefore can use Gemini quota. It first
checks snapshot/storage availability, then reopens the returned saved report and
compares its source windows with the snapshot source endpoint. The default uses
keyword-only tools; add --semantic to allow hybrid search. --api-url overrides
the default http://127.0.0.1:8000. The CLI uses the API's configured key, not a key
in command-line arguments. It never automatically repeats the investigation POST.

Exit 0 means an answered report passed identity, storage round-trip, citation-ID
and source-window checks. Exit 2 means a partial/insufficient/budget-limited report
passed those checks but did not confirm a successful answered investigation. Exit
1 means a provider, transport, configuration, validation or consistency failure.
After a POST-related failure, inspect history before rerunning because a report
may already have been saved. A verified source window does not prove a claim is
logically correct; review the findings against known code in the frontend.

Automated tests mock model/HTTP requests, including a transient failure after
tool execution. They verify retry bounds, source provenance and storage checks.
Live Gemini availability and answer quality remain unverified. Run the command
locally to close the outstanding live verification step.

## Hosted application and owner access

The original routes remain available. Every API route also has a /api alias, so
the built frontend can use same-origin requests. Set CODETRAIL_FRONTEND_DIR to an
absolute directory containing a built index.html to serve that frontend through
FastAPI. Leave it unset during ordinary Vite development. Invalid build paths
fail at startup; no source-directory fallback is served. /docs and /health remain
available. Health checks indicate process liveness, not database/worker readiness.

With CODETRAIL_ENVIRONMENT=production, an empty CODETRAIL_WRITE_TOKEN makes the
application read-only. A configured token requires Authorization: Bearer TOKEN
for every non-GET/HEAD/OPTIONS request, including registration, indexing, hybrid
search and investigation POSTs. Missing/wrong credentials return 401; disabled
writes return 403 before any model/queue action. Reads remain public. Development
without a token preserves the previous workflow; a configured token also protects
development writes. This owner-token guard is separate from optional account authentication and does not bypass chat ownership.

Generate a token locally with python -c "import secrets; print(secrets.token_urlsafe(32))"
and place it in backend/.env as CODETRAIL_WRITE_TOKEN. Use runtime environment
configuration on a cloud service. Never put it in source code, Git, build args or
Vite variables. In the browser, use Owner settings → Enable owner controls. The token stays in
module memory for that tab and is sent only on write requests. Reloading or Clear
token removes it. The server validates it on each request; setting it in the UI
does not prove it is correct. Use HTTPS when hosted. Swagger's Authorize button
also accepts the token. The verification CLI reads the local configured write
token automatically. No secret is included in workspace links.

An opened snapshot updates the address to /?snapshot=UUID. Sharing that URL opens
the same workspace in a fresh browser; the recipient can browse public history
and maps. No owner token is transferred. Older localStorage reopening still works.

For a one-click public demo, create and index a repository, save at least one
answered investigation, then set CODETRAIL_DEMO_SNAPSHOT_ID to its snapshot UUID
in the deployed service's runtime environment. The public GET /workspace-config
endpoint exposes that UUID and the write-access mode (never the owner token).
The demo button opens existing data and prefers an answered saved report; it
does not start indexing or call Gemini. Omit the variable when no demo exists.
New repository analyses automatically queue indexing after connection when needed.
The UI hides protected controls from visitors, but server-side write authorization
remains authoritative. Semantic search is requested by default when available
and can be disabled under Search settings.

### Limited public use

Set CODETRAIL_PUBLIC_ACCESS_ENABLED=true alongside a configured owner token
to allow public repository registration, snapshot creation, indexing and
investigations. Production without an owner token remains read-only. With
Google login enabled these writes require a signed-in account (except owner
maintenance), and only the owning user can read private chats. With Google
login disabled the legacy browser and IP-based access flow remains available.
Other protected writes, including direct hybrid search, still need the owner
token. Public investigations use keyword retrieval only; accepted owner-token
requests can use hybrid retrieval and bypass the public admission quotas.
Public source indexes and shared legacy reports remain readable.

Daily public limits (UTC, configurable):

| Setting | Default | Meaning |
|---|---:|---|
| CODETRAIL_PUBLIC_DAILY_ANALYSES | 5 | Application-wide index admissions |
| CODETRAIL_PUBLIC_ACCOUNT_DAILY_ANALYSES | 2 | Index admissions per signed-in account |
| CODETRAIL_PUBLIC_DAILY_INVESTIGATIONS | 20 | Application-wide investigation admissions |
| CODETRAIL_PUBLIC_ACCOUNT_DAILY_INVESTIGATIONS | 5 | Investigation admissions per signed-in account |
| CODETRAIL_PUBLIC_DAILY_SETUP | 30 | Global cap separately for repository registration and version lookup |
| CODETRAIL_PUBLIC_ACCOUNT_DAILY_SETUP | 10 | Account cap separately for each setup operation |
| CODETRAIL_PUBLIC_CLIENT_DAILY_ANALYSES | 2 | Auth-disabled per-address cap, separately for register, snapshot and index |
| CODETRAIL_PUBLIC_CLIENT_DAILY_INVESTIGATIONS | 2 | Auth-disabled per-address investigation cap |

The existing migration 0006 quota table is reused: no schema change is needed.
The account scope is a day-specific hash of the authenticated account ID,
not of the IP or browser key. Account and global counters are reserved atomically
before queue dispatch or Gemini execution; if either limit rejects, neither
counter increments. Reopening ready snapshots, viewing chats, or reading source
does not consume analysis/investigation admissions. Registering a repository
or resolving its latest commit uses separately capped setup requests. Invalid
investigation requests and unauthorized chats are rejected before admission.
Queue/provider failures after admission still count. Repeated pending or failed
index submissions are distinct attempts; no new job deduplication is implied.

GET /api/auth/usage returns the signed-in account's current usage, personal
remaining allowance, global remaining allowance and next UTC reset. The
account menu shows the counters and refreshes while open and after operations.
The application-wide ceiling may be exhausted before a particular account
uses its entire allowance. Account quotas also apply to authenticated local
open-mode requests. Auth-disabled public requests keep the earlier admission
behavior (the default global investigation ceiling is now 20).

Quota exhaustion returns 429 with Retry-After for account admission denials;
quota storage failure rejects public writes (503). Raw addresses and account
IDs are not saved in quota counters; the day-specific hashes are pseudonymous,
not anonymous. A single API process still restricts concurrent public
investigations to one. These are admission controls, not provider token or
billing caps. Monitor the provider quota and service load before raising limits.
Existing explicit deployment environment values override these defaults.

## Container setup

Dockerfile builds the frontend and analyzer in a Node 24 stage, then runs the
Python API as a non-root user. Node is also present for worker-side TypeScript
analysis. Secrets, local dependencies, study notes and downloads are excluded
from the build context. One image can run either the API or the Celery worker.
PORT controls the listening port (default 8000), bound to 0.0.0.0. Production and
the built frontend path are configured in the image; writes default to disabled.

For a local production-style check, ensure backend/.env exists and stop your
native API/Celery processes. From the repository root:

```bash
docker compose -f compose.yaml -f compose.app.yaml config --quiet
docker compose -f compose.yaml -f compose.app.yaml build api
docker compose -f compose.yaml -f compose.app.yaml run --rm migrate
docker compose -f compose.yaml -f compose.app.yaml up -d api worker
```

Open http://127.0.0.1:8080 and reopen an existing snapshot. The overlay reuses
the base database/Redis services and named volumes, overrides container addresses
to db:5432 and redis:6379, and enforces production mode. Without an owner token,
reads work and writes are disabled. Supply the backend/.env token through Owner
access to enable writes. The worker stores temporary source under its writable
.data directory; the API reads indexed source from PostgreSQL and needs no shared
download volume. Ready snapshots and saved reports survive worker replacement.
Run only one migration process at a time before starting the new API/worker.

Inspect logs with docker compose -f compose.yaml -f compose.app.yaml logs --tail=80 api worker.
To return to native development, stop only the app services with docker compose
-f compose.yaml -f compose.app.yaml stop api worker. Do not delete data volumes.
Clear the local write token if you want development writes without owner access.

These files prepare deployment; they do not provision cloud resources. Automated
tests verify access controls, API aliases and static serving; the frontend build,
graph tests, real HTTP/DOM access flow and Compose YAML checks are verified.
A Docker engine is unavailable in the authoring environment, so the actual image
build and container startup must be verified locally with the commands above.

## Free-tier hosted demo (combined API and worker)

For a single-instance Render Docker web service, use the Docker Command
`python -m app.hosted` instead of the image's default API-only command.
The launcher upgrades Alembic to head before starting Uvicorn and one Celery
prefork worker. It forwards SIGTERM/SIGINT as a graceful shutdown, terminates
remaining subprocesses after a bounded grace period, and exits nonzero if a
required process exits unexpectedly. Do not run a separate migration at the same
time. This is a single-instance deployment mode, not a migration strategy for
multiple replicas. The existing separate-service Compose setup is unchanged.

Create a Neon PostgreSQL database in a nearby region and a Render Key Value
instance in the same Render region as the web service. Use a
dedicated Redis broker, keep its external access disabled, and choose noeviction
where available. Configure the Docker web service from the main branch with the
repository root as its build context, the root Dockerfile, and /health as its
liveness check. Select Free for both Render resources. No resources are created
by these instructions.

Set these runtime environment variables in the Render dashboard, not in Git:

- CODETRAIL_DATABASE_URL: Neon's direct, TLS-enabled connection URL, with
  the scheme changed to postgresql+psycopg:// (retain its query parameters).
- CODETRAIL_REDIS_URL: Render Key Value's internal connection URL.
- CODETRAIL_GEMINI_API_KEY: your Gemini key.
- CODETRAIL_AGENT_MODEL: an accessible Gemini generation model, if overriding
  the application default.
- CODETRAIL_WRITE_TOKEN: a newly generated private owner token for writes.

The launcher enforces production mode and requires both connection variables.
The image provides the frontend directory and the platform specifies PORT.
The first hosted deployment creates a fresh database schema, not a copy of
your local snapshots. Index a new repository and generate a saved report before
sharing its workspace URL. For free-instance behavior see Render's free-tier
documentation (https://render.com/docs/free).

The API, worker and Node analyzer share CPU and memory. Idle spin-down and
restarts interrupt work; free Key Value is in-memory only, so queued jobs can
be lost. Retry incomplete indexing through the application after recovery
(the existing snapshot lock may need to expire). Ready indexes and reports
stay in PostgreSQL. Do not expect always-on execution or production reliability.
Embedding generation remains an explicit CLI operation; structural indexing
does not automatically generate vectors. Actual hosted indexing, investigation
quality and resource consumption must be verified before claiming full deployment.
