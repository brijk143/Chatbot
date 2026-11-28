# Context-Aware Chatbot

An LLM chatbot that **remembers your conversation** and can **answer questions
from documents you upload** — built to make five ideas concrete and inspectable:

| Concept | Where it lives |
|---|---|
| **Conversation history** | `server/app/repositories/message_repository.py` — every turn stored in Postgres |
| **Context windows** | `server/app/services/context_builder.py` — decides what actually fits |
| **Message roles** | `server/app/db/schema.sql` — `system` / `user` / `assistant` |
| **Session management** | `server/app/repositories/session_repository.py` + `client/src/hooks/useSessions.js` |
| **Retrieval (RAG)** | `server/app/services/retrieval_service.py` + `server/app/utils/vectors.py` — the search is one line of numpy |

```
React (Vite) ──▶ FastAPI ──▶ Groq    (openai/gpt-oss-120b)   writes the replies
                    │       └▶ Cohere (embed-multilingual-v3.0) turns text into vectors
                    │
                    ├──▶ PostgreSQL   history, documents, chunks AND their vectors
                    └──▶ Redis        hot cache (optional)
```

Nothing extra to run: the vectors live in a `REAL[]` column in the same
Postgres database, so there is no vector database, no Docker and no extension
to install.

---

## Table of contents

1. [Quick start](#1-quick-start)
2. [Prerequisites](#2-prerequisites)
3. [Configuration](#3-configuration)
4. [How it works](#4-how-it-works)
5. [Context window management](#5-context-window-management)
6. [Project layout](#6-project-layout)
7. [API reference](#7-api-reference)
8. [Database](#8-database)
9. [Redis cache](#9-redis-cache)
10. [Document search (RAG)](#10-document-search-rag)
11. [Connecting to and inspecting your data](#11-connecting-to-and-inspecting-your-data)
12. [Troubleshooting](#12-troubleshooting)
13. [Switching models or providers](#13-switching-models-or-providers)
14. [Persistence: what survives what](#14-persistence-what-survives-what)
15. [Coming back after months](#15-coming-back-after-months)
16. [Backups](#16-backups)
17. [Testing](#17-testing)
18. [Design decisions and why](#18-design-decisions-and-why)
19. [Deploying to Render](#19-deploying-to-render)
20. [FAQ](#20-faq)

---

## 1. Quick start

Already set up? Two terminals:

```bash
# terminal 1 — backend
cd server && .venv/bin/python run.py

# terminal 2 — frontend
cd client && npm run dev
```

Open **http://localhost:5173**

First time? See [Prerequisites](#2-prerequisites).

---

## 2. Prerequisites

### Services

```bash
brew install postgresql@18
brew services start postgresql@18
createdb chatbot

brew install redis
brew services start redis
```

Both register LaunchAgents, so they restart automatically when you log in.
Verify with `brew services list`.

### API key

Create one at **https://console.groq.com/keys**, then put it in `.env` at the
project root:

```
GROQ_API_KEY=gsk_...
```

That is the only required setting. Everything else has a default in
`server/app/config.py`. See `.env.example` for the full list of overrides.

### Install

```bash
# backend
python3.13 -m venv server/.venv
server/.venv/bin/pip install -r server/requirements.txt

# frontend
npm --prefix client install
```

No migration step — the tables are created on first startup, in the `lifespan`
function of `app/main.py`. To run it standalone anyway:

```bash
cd server && .venv/bin/python -m app.db.migrate
```

### Versions this was built against

| | Version |
|---|---|
| Python | 3.13.14 |
| Node | 26.5.0 |
| npm | 11.17.0 |
| PostgreSQL | 18.7 (Homebrew) |
| Redis | 8.8.0 (Homebrew) |

Backend dependencies are pinned in `server/requirements.txt`:
`fastapi 0.120.4`, `uvicorn 0.38.0`, `httpx 0.28.1`, `asyncpg 0.30.0`,
`redis 6.4.0`, `python-dotenv 1.1.1`, plus four for document search:
`numpy 2.5.5`, `pypdf 7.2.0`, `python-docx 1.2.0`, `python-multipart 0.0.34`.

If you are adding document search to an existing checkout, install them with:

```bash
cd server && .venv/bin/python -m pip install -r requirements.txt
```

`python-multipart` is required for file upload: **FastAPI raises at startup**
without it, because the upload route declares a `File(...)` parameter.

The frontend gained two packages, `react-markdown` and `remark-gfm`, so
assistant replies render lists and tables properly rather than showing raw
`|` and `**`. Install with:

```bash
cd client && npm install
```

---

## 3. Configuration

Everything is read from `.env` at the project root. Only `GROQ_API_KEY` is
required; the rest fall back to the defaults below.

| Variable | Default | What it does |
|---|---|---|
| `GROQ_API_KEY` | *(required)* | Your Groq key |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | The model that answers you |
| `SUMMARY_MODEL` | `openai/gpt-oss-20b` | Compresses old turns, names chats |
| `REASONING_EFFORT` | `low` | See the warning below. Empty string = don't send it |
| `MAX_OUTPUT_TOKENS` | `2048` | Ceiling on a single reply |
| `CONTEXT_TOKEN_BUDGET` | `8000` | How much history we're willing to send |
| `KEEP_RECENT_MESSAGES` | `4` | Newest N turns are never summarised away |
| `DATABASE_URL` | `postgresql://localhost:5432/chatbot` | Postgres |
| `REDIS_URL` | `redis://localhost:6379` | Redis |
| `REDIS_TTL_SECONDS` | `3600` | How long a cached session stays hot |
| `SYSTEM_PROMPT` | *(see config.py)* | The assistant's persona |
| `PORT` | `8787` | Backend port |

**Document search (RAG).** All optional — without `COHERE_API_KEY` the app runs
exactly as before and only uploads are refused.

| Variable | Default | What it does |
|---|---|---|
| `COHERE_API_KEY` | *(none)* | Enables document search. Groq serves no embedding models, so this is a second provider |
| `COHERE_EMBED_MODEL` | `embed-multilingual-v3.0` | 1024 dims. Change the model here, never in code |
| `RAG_CHUNK_CHARS` | `1200` | Chunk size, ≈300 tokens |
| `RAG_CHUNK_OVERLAP` | `200` | Repeated tail, so split sentences survive |
| `RAG_MIN_CHUNK_CHARS` | `80` | Discards page-number scraps |
| `RAG_TOP_K` | `5` | How many passages to retrieve |
| `RAG_MIN_SCORE` | `0.20` | Cosine floor. Below this a passage is noise |
| `RAG_CONTEXT_SHARE` | `0.25` | Share of the context budget documents may use |
| `RAG_MAX_CONTEXT_TOKENS` | `2500` | Hard ceiling on that share |
| `UPLOAD_DIR` | `data/uploads` | Where files are kept (git-ignored) |
| `MAX_UPLOAD_BYTES` | `10000000` | 10 MB per file |
| `RAG_RERANK` | `false` | Second Cohere pass; better results, slower first token |
| `COHERE_RERANK_MODEL` | `rerank-v3.5` | Used only when `RAG_RERANK=true` |

> **Changing `COHERE_EMBED_MODEL` changes the meaning of every vector.**
> Old documents must be reindexed afterwards, or new questions will be compared
> against vectors from a different model and the results will be nonsense.

### Reasoning models and `REASONING_EFFORT`

`gpt-oss` models **think before they answer**. That thinking goes into a hidden
`reasoning` field, produces no visible text, and **still counts against
`max_tokens`**.

Ask for a 20-token reply and you get `finish_reason: "length"` with
`content: ""` — a successful HTTP 200 containing nothing. This silently broke
chat-title generation during development.

Two mitigations are baked in:

- `reasoning_effort: "low"` is sent on every request — reasoning drops from
  ~40 tokens to ~8–15.
- Short calls were given headroom: titles use 256 tokens (was 20), summaries
  1200 (was 600).

If you switch to a non-reasoning model this is harmless; `qwen/qwen3.8-27b`
accepts the parameter and ignores it.

---

## 4. How it works

### One turn, start to finish

`server/app/services/chat_service.py` is the file to read first:

```
1.  store the user's message           → Postgres
2.  load the full history              → Redis, falling back to Postgres
2b. search the attached documents      → retrieval_service   (only if any)
3.  build a payload that fits          → context_builder
4.  summarise anything that overflowed → summarization_service, then rebuild
5.  stream the reply                   → SSE to the browser
6.  store the reply + its citations    → Postgres
```

**Step 6 is the whole trick.** The model is stateless and remembers nothing
between HTTP requests. It only *appears* to have a memory because step 2
replays everything that was said before.

`run_chat_turn` is an async generator yielding `("event", payload)` pairs, so
the route layer never needs to know how a turn works — it just forwards events
as SSE.

**Step 2b runs exactly once**, deliberately. Step 4 calls `build_context` a
*second* time after summarising, and the same retrieved passages are passed in
again rather than searched for again — otherwise every summarising turn would
pay for two embedding calls and two scans.

With no documents attached, step 2b returns immediately without touching the
network, so an ordinary chat costs exactly what it did before.

### What the model actually receives

```
[0] system     "You are a helpful assistant..."          ← always
[1] system     "Summary of earlier conversation: ..."    ← only after trimming
[2] system     "[1] report.pdf, page 4  <excerpt>..."    ← only when documents matched
[3] user       oldest message that still fits
    ...
[n] user       the newest message                        ← always
```

All the retrieved excerpts go in **one** system message rather than one each:
it costs a single message wrapper instead of five, and it reads as one labelled
block the model can cite from.

Click **Inspect** under the token meter in the UI to see this exact array for
your current chat, or call `GET /api/sessions/{id}/context`.

### Streaming

The backend streams Server-Sent Events. Five event types:

| Event | Payload | When |
|---|---|---|
| `context` | token stats | once, before generation |
| `sources` | `{"sources": [...]}` | once, before the first word — only if documents matched |
| `delta` | `{"text": "..."}` | each fragment of the reply |
| `done` | `{"message": {...}}` | reply stored |
| `error` | `{"message": "..."}` | something failed |

`sources` arrives *before* any text so the citation chips are on screen while
the answer types itself.

The route layer forwards **any** event name `run_chat_turn` yields, so adding a
server event needs no route change. The browser is the fussy end: the dispatch
in `client/src/api/chatApi.js` is a hardcoded if/else with no fallthrough, so
an event missing from that chain is silently dropped.

The browser reads them with `fetch` plus a manual SSE parser
(`client/src/api/chatApi.js`) rather than `EventSource`, because `EventSource`
cannot issue a POST and we need to send a request body.

If you close the tab mid-reply, the generator is cancelled, httpx closes the
upstream connection, and Groq stops generating — you aren't billed for tokens
nobody will read.

---

## 5. Context window management

A model has a token limit, and every request must carry the entire
conversation. `context_builder.py` turns "every message ever stored" into
"the messages that fit".

`CONTEXT_TOKEN_BUDGET` defaults to **8,000** — far below what the model really
accepts — **on purpose**, so you can watch trimming happen in minutes instead
of thousands of messages.

When history exceeds the budget:

1. Messages are kept **newest-first** until the budget runs out. Recency wins:
   the most relevant context is almost always the most recent.
2. The newest `KEEP_RECENT_MESSAGES` (default 4) are kept **no matter what** —
   without them the next reply makes no sense.
3. Everything that overflows is sent to `SUMMARY_MODEL` and compressed into a
   written summary, stored on the session row along with
   `summarized_through_id` (how far through the history that summary reaches).
4. That summary rides along as message `[1]` from then on, so the bot keeps the
   gist of old turns at a fraction of the token cost.

**Nothing is ever deleted from Postgres.** Only what gets *sent* shrinks.

Summarising a summary keeps it bounded: the previous summary goes in as
context and comes back merged with the new turns.

### Token estimation

Counting tokens exactly needs the model's own tokenizer, which we don't have
locally. `app/utils/tokens.py` uses ~4 characters per token and rounds **up**,
so we under-fill rather than overflow. Good enough to budget a window.

### See it happen

1. Set `CONTEXT_TOKEN_BUDGET=600` in `.env`, restart the backend.
2. Tell the bot something memorable: *"My favourite number is 47."*
3. Send 5–6 long messages about anything else.
4. Watch the meter turn orange, then show a `summarised` tag.
5. Ask *"What's my favourite number?"* — it still knows, from the summary.

---

## 6. Project layout

```
.env                          your API key (git-ignored)
.env.example                  every setting, documented
.gitignore
README.md

server/                       FastAPI backend
  requirements.txt            pinned dependencies
  run.py                      python run.py → starts uvicorn with reload
  app/
    config.py                 all settings + defaults, one file
    main.py                   app startup, CORS, health check
    list_models.py            python -m app.list_models
    db/
      schema.sql              sessions, messages, documents, chunks + a view
      pool.py                 asyncpg pool (REQUIRED service)
      migrate.py              python -m app.db.migrate
    cache/
      redis_client.py         Redis (OPTIONAL — degrades gracefully)
    repositories/             the only code that touches the database
      session_repository.py   session management
      message_repository.py   conversation history
      document_repository.py  documents, chunks, vectors, attachments
    services/
      groq_service.py         the only code that talks to Groq
      cohere_service.py       the only code that talks to Cohere (embeddings)
      context_builder.py      context window management
      summarization_service.py  compressing old turns
      document_service.py     ingestion: parse → chunk → embed → store
      retrieval_service.py    question → the passages that answer it
      chat_service.py         one turn, start to finish  ← read this first
    routes/
      sessions.py             REST endpoints + document attachment
      chat.py                 SSE streaming endpoint
      documents.py            the document library
    utils/
      tokens.py               token estimation
      vectors.py              normalise + cosine — the search maths
      chunking.py             splitting a document into embeddable pieces
      document_parsers.py     PDF / DOCX / TXT / MD → text

client/                       React frontend
  package.json                react, react-dom, react-markdown, remark-gfm
  vite.config.js              dev server + /api proxy to :8787
  index.html
  src/
    main.jsx
    App.jsx                   wires everything together
    api/chatApi.js            every network call, incl. the SSE reader
    hooks/
      useSessions.js          which conversation am I in
      useChat.js              this conversation's messages
      useDocuments.js         the library + ingestion polling
    components/
      Sidebar.jsx             conversation list + Chats/Docs tabs
      MessageList.jsx         the transcript
      Message.jsx             one bubble
      Composer.jsx            input (Enter sends, Shift+Enter newline)
      ContextMeter.jsx        live token usage
      ContextInspector.jsx    exactly what the model receives
      DocumentPanel.jsx       the Docs tab
      DocumentRow.jsx         one document + its ingestion status
      DocumentUpload.jsx      drop zone, file picker, paste-text
      DropVeil.jsx            drag a file anywhere over the window
      DocumentScope.jsx       which documents this chat can see
      SourceList.jsx          citation chips under an answer

data/                         git-ignored, rebuildable
  uploads/                    the original files, named by UUID
    styles/app.css            light + dark, one stylesheet
```

### Layer rules

- **Routes** never touch the database — they call services.
- **Services** never touch the database directly — they call repositories.
- **Repositories** are the only code that knows Postgres and Redis exist.
- **`groq_service.py`** is the only code that knows which LLM provider we use.
- **`cohere_service.py`** is the only code that knows where embeddings come
  from — and the only place Cohere's 96-text batch cap and its asymmetric
  `input_type` rule are enforced.

Change the chat provider by editing one file, the embedding provider by
editing another, and the storage by editing two.

---

## 7. API reference

Interactive docs (generated by FastAPI): **http://localhost:8787/docs**

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | service status + model |
| `POST` | `/api/chat` | send a message, stream the reply (SSE) |
| `GET` | `/api/sessions` | list conversations (sidebar) |
| `POST` | `/api/sessions` | start a conversation |
| `GET` | `/api/sessions/{id}` | one conversation + full history |
| `GET` | `/api/sessions/{id}/context` | what would be sent to the model |
| `PATCH` | `/api/sessions/{id}` | rename |
| `DELETE` | `/api/sessions/{id}/messages` | clear history, keep the chat |
| `DELETE` | `/api/sessions/{id}` | delete the chat |

Document search:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/documents` | upload a file (multipart) → **202**, ingests in background |
| `POST` | `/api/documents/paste` | add a document from pasted text |
| `GET` | `/api/documents` | the library, with ingestion status — poll this |
| `GET` | `/api/documents/{id}` | one document |
| `POST` | `/api/documents/{id}/reindex` | embed it again (after a rate limit, say) |
| `DELETE` | `/api/documents/{id}` | delete it, its chunks and its file |
| `GET` | `/api/sessions/{id}/documents` | which documents this chat can search |
| `PUT` | `/api/sessions/{id}/documents` | replace that set — send the **whole** list |

### Examples

```bash
curl http://localhost:8787/api/health

# start a chat
SID=$(curl -s -X POST http://localhost:8787/api/sessions \
      -H 'Content-Type: application/json' -d '{}' \
      | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')

# talk to it (streams)
curl -N -X POST http://localhost:8787/api/chat \
  -H 'Content-Type: application/json' \
  -d "{\"sessionId\":\"$SID\",\"content\":\"hello\"}"

# read the history back
curl "http://localhost:8787/api/sessions/$SID" | python3 -m json.tool

# see what the model would receive next
curl "http://localhost:8787/api/sessions/$SID/context" | python3 -m json.tool
```

Documents, end to end:

```bash
# upload (note: -F, and do NOT set Content-Type yourself)
DID=$(curl -s -X POST http://localhost:8787/api/documents \
      -F 'file=@/path/to/report.pdf' \
      | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')

# watch it ingest: uploaded -> parsing -> embedding -> ready
curl -s "http://localhost:8787/api/documents/$DID" \
  | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d["status"], d.get("error") or "")'

# let this chat search it
curl -X PUT "http://localhost:8787/api/sessions/$SID/documents" \
  -H 'Content-Type: application/json' -d "{\"documentIds\":[\"$DID\"]}"

# ask - the stream now carries an SSE "sources" event before the text
curl -N -X POST http://localhost:8787/api/chat \
  -H 'Content-Type: application/json' \
  -d "{\"sessionId\":\"$SID\",\"content\":\"what does the report say about revenue?\"}"
```

---

## 8. Database

Five tables and a view. Full definition with comments:
`server/app/db/schema.sql`.

Two tables carry the conversation (`sessions`, `messages`); three carry
documents (`documents`, `document_chunks`, `session_documents`). They are
independent — the chatbot works with neither documents nor Cohere present.

### `sessions` — one row per conversation

| Column | Type | Notes |
|---|---|---|
| `id` | `UUID` | primary key, auto-generated |
| `title` | `TEXT` | `'New chat'` until auto-named from the first message |
| `summary` | `TEXT` | compressed older turns, `NULL` until trimming starts |
| `summarized_through_id` | `BIGINT` | messages at or below this id are never re-sent |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | `updated_at` drives sidebar ordering |

### `messages` — one row per turn

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL` | primary key, also the ordering |
| `session_id` | `UUID` | FK → `sessions(id)` `ON DELETE CASCADE` |
| `role` | `TEXT` | `CHECK` constrained to `user` / `assistant` / `system` |
| `content` | `TEXT` | the message itself |
| `token_estimate` | `INTEGER` | cached, so budgeting doesn't re-count |
| `created_at` | `TIMESTAMPTZ` | **stored in UTC** |

Indexes: `(session_id, id)` for history reads, `(updated_at DESC)` for the
sidebar.

Deleting a session deletes its messages automatically via the cascade.


### `documents` — one row per uploaded file

| Column | Why it exists |
|---|---|
| `id` | UUID. Also the on-disk filename, so a user's filename never becomes a path |
| `filename` | what the user called it — data, not a path |
| `source_type` | `pdf` / `txt` / `md` / `docx` / `paste` |
| `stored_path` | where the bytes landed under `data/uploads/` |
| `content_sha256` | lets a re-upload of identical bytes reuse the existing embeddings |
| `status` | `uploaded` → `parsing` → `embedding` → `ready` / `failed` |
| `error` | why it failed. The **only** way a background failure reaches you |
| `chunk_count`, `token_estimate` | what this document costs if retrieved |

### `document_chunks` — the pieces, and their vectors

| Column | Why it exists |
|---|---|
| `document_id` | FK, `ON DELETE CASCADE` — deleting a document takes its chunks |
| `chunk_index` | position in the document, unique per document |
| `content` | the text itself. **This is the source of truth** |
| `page` | 1-based for PDFs, `NULL` otherwise. Citations only |
| `embedding` | `REAL[]` — 1024 floats, scaled to length 1. `NULL` until embedded |

There is deliberately **no index on `embedding`**. Every attached chunk is
scored on every question, and at a few hundred chunks a brute-force scan is
genuinely the right algorithm. Past ~100k chunks you would add the pgvector
extension and an HNSW index.

### `session_documents` — which chat may search which document

A composite primary key `(session_id, document_id)`, both foreign keys
cascading. Deleting a chat detaches its documents; the documents survive,
because the library is global.

### `messages.sources`

A JSONB column holding the passages an answer cited, so provenance survives a
reload. Only the first 600 characters of each passage are kept.

### `chunk_browser` — a view for looking at all of this

Joins chunks to their document and adds `embedding_dims` plus the first three
numbers of each vector, so one grid in pgAdmin tells you whether ingestion
worked. See §11.

---

## 9. Redis cache

Redis holds a hot copy of each session so repeated turns don't hit Postgres
every time.

| Key | Holds | TTL |
|---|---|---|
| `session:{id}:messages` | full message list | 1 hour |
| `session:{id}` | the session row | 1 hour |
| `sessions:list` | sidebar list | **60s** — it changes every turn |

### The rule that keeps it correct

- **Read** → Redis first; on a miss, Postgres, then warm the cache.
- **Write** → Postgres always, **then** delete the cached key.

Writing to Postgres first and invalidating *after* means Redis can never serve
history that's out of date. Worst case a key is briefly missing; never wrong.

Measured locally: cache miss ~1.5 ms, cache hit ~0.1 ms (**~14x**).

### Redis is optional by design

Every function in `redis_client.py` no-ops when Redis is unavailable, and the
repositories fall through to Postgres. Postgres is the source of truth, so a
cache outage costs speed, never data. The backend refuses to start without
Postgres; it only warns about Redis.

Prove it:

```bash
redis-cli flushall     # wipe the entire cache
# reload the app — every conversation is still there

brew services stop redis
# chat normally — log says "[redis] unavailable", everything still works
brew services start redis
```

---

## 10. Document search (RAG)

Upload documents, tick them for a chat, and answers come from those documents
instead of the model's memory. RAG is "retrieval-augmented generation": search
first, then let the model write using what the search found.

This whole feature is **optional**. Without `COHERE_API_KEY` the app boots and
chats exactly as before; only uploads are refused, with a message saying why.

### Why a second API key

Groq, which writes the replies, **serves no embedding models**. Its
`/v1/embeddings` route exists but every model returns 404, and the model list
for your key is chat, speech-to-text and text-to-speech only. So embeddings
come from Cohere, and that is the only thing Cohere is used for.

### The two flows

Indexing happens once per document. Retrieval happens on every turn.

```
UPLOAD ─▶ save bytes to data/uploads/<uuid>.pdf
       ─▶ extract text per page        pypdf / python-docx / plain read
       ─▶ split into chunks            1200 chars, 200 overlap
       ─▶ Cohere embed                 input_type=search_document, 96 at a time
       ─▶ scale each vector to length 1
       ─▶ INSERT content + embedding into document_chunks
       ─▶ status: ready

ASK    ─▶ Cohere embed the question    input_type=search_query
       ─▶ SELECT the chunks this chat may see
       ─▶ scores = matrix @ query      ← the entire search, one line
       ─▶ keep the best 5 above RAG_MIN_SCORE
       ─▶ add them to the prompt as one system message
       ─▶ stream the answer + a `sources` event for the citations
```

### How semantic search actually works

An embedding model turns text into a list of 1024 numbers — a point in space.
Texts that *mean* similar things land near each other even with no words in
common, which is why "what were the earnings?" can find a paragraph that only
says "revenue". Closeness is the angle between two points, and the cosine of
that angle is the score.

Cosine similarity is normally:

```
cos(a, b) = (a · b) / (|a| × |b|)
```

But if both vectors are already scaled to length 1, the divisor is 1 and the
formula collapses to a plain dot product. So every vector is normalised once,
on the way in ([`app/utils/vectors.py`](server/app/utils/vectors.py)), and
scoring every chunk you own becomes a single matrix multiply:

```python
scores = matrix @ query_vector      # (n_chunks, 1024) @ (1024,) -> (n_chunks,)
```

You can check that invariant in SQL — every row must read `1.0000`:

```sql
SELECT id, round(sqrt(sum(v * v))::numeric, 4) AS length
FROM document_chunks, unnest(embedding) AS v
GROUP BY id LIMIT 10;
```

If any row is not 1.0000, normalisation is broken and the ranking is quietly
wrong — the one failure mode of this design, and why it lives in one function
used by both the indexing and the search path.

### `input_type` is not optional

Cohere's v3 models embed a **document** and a **question** differently on
purpose, because a question and the paragraph answering it do not look alike:

| When | `input_type` |
|---|---|
| Indexing chunks | `search_document` |
| Searching | `search_query` |

Swapping them raises no error. Retrieval just gets quietly worse, which is the
hardest kind of bug to catch — so both live in exactly one file,
[`cohere_service.py`](server/app/services/cohere_service.py).

### Where the vectors live

In Postgres, in a plain `REAL[]` column next to the text they describe.

No `CREATE EXTENSION`, no pgvector, no separate vector database, nothing new to
run. The README's rule holds everywhere: **Postgres is the source of truth.**
Here it is the *only* store, so nothing can drift out of sync with anything
else, and you can read the vectors in pgAdmin like any other column (see §11).

The search is brute force — every attached chunk is scored on every question.
That is the right algorithm at this size: a few hundred chunks score in well
under a millisecond. Past roughly 100,000 chunks you would want the pgvector
extension and an HNSW index.

### Chunking: 1200 characters, 200 overlap

| Setting | Default | Why |
|---|---|---|
| `RAG_CHUNK_CHARS` | 1200 | ≈300 tokens, comfortably under the model's 512-token input limit |
| `RAG_CHUNK_OVERLAP` | 200 | a sentence split across a boundary still appears whole in one chunk |
| `RAG_MIN_CHUNK_CHARS` | 80 | drops page numbers and running headers, which would be noise |

Splitting follows **paragraphs first** — the author already decided where one
idea ends — and only cuts mid-paragraph when a single paragraph is too long to
embed.

### Documents never crowd out the conversation

Retrieved excerpts get a **fixed share** of the context window, not whatever is
left over:

```
cap = min(RAG_MAX_CONTEXT_TOKENS, CONTEXT_TOKEN_BUDGET × RAG_CONTEXT_SHARE)
    = min(2500, 8000 × 0.25)
    = 2000 tokens for documents, 6000 left for the chat
```

Without that ceiling a long document would fill the whole window, and the model
would answer with flawless citations and no memory of what you said two
messages ago. Excerpts that do not fit are **dropped, not truncated** — half an
excerpt is worse than none, because the model cannot tell it was cut.

Excerpts are charged against the same budget as history, so the context meter
stays honest: attaching documents makes the chat summarise sooner.

### The file types

| Type | Parser | Notes |
|---|---|---|
| `.pdf` | pypdf | Text-based only. A scanned PDF is images of text and fails with a clear message — OCR is out of scope. Page numbers are kept for citations. |
| `.docx` | python-docx | Paragraphs *and* tables; python-docx keeps tables out of `.paragraphs`, so they are collected separately. |
| `.txt` `.md` | built in | Decoded as UTF-8, falling back to latin-1. |
| Pasted text | — | Written out as a `.txt`, so ingestion has one code path and reindex works the same way. |

### Status, and why it exists

Embedding a long PDF takes many seconds and several API round-trips, so it runs
as a background task and the upload returns **202 Accepted** immediately.

A background task's exception reaches nobody. The `documents.status` column is
therefore the *only* channel by which a failure can reach you:

```
uploaded ─▶ parsing ─▶ embedding ─▶ ready
                   └──────┴────────▶ failed   (see documents.error)
```

The browser polls `GET /api/documents` while anything is non-terminal, backing
off 1s → 2.5s → 5s and pausing when the tab is hidden.

If the server restarts mid-ingest, a startup sweep marks anything stuck as
`failed` with "Interrupted by a server restart" — otherwise it would sit at
`embedding` forever, because the task that owned it no longer exists.

### Citations

The answer streams with a `sources` event sent *before* the first word, so the
chips are on screen while the text types itself. Each source carries the
filename, page, chunk index, score and the passage itself.

They are **stored on the message** (`messages.sources`, JSONB), so scrolling
back to an answer weeks later still shows where it came from. Only the first
600 characters of each passage are kept — that is all the UI ever shows, and
storing whole chunks would copy the document into the messages table on every
turn.

The chips report `built.retrieved_used`, not everything retrieval found: only
excerpts that survived the token cap were actually shown to the model, so `[2]`
in the UI is always `[2]` in the prompt.

### Reranking (off by default)

Vector search compares a question to each passage separately. A **reranker**
reads the question and a passage *together* and scores how well one answers the
other — more accurate, but far more expensive, so it only runs on the handful
of candidates vector search already shortlisted.

Turn it on with `RAG_RERANK=true`. It costs one more API round-trip **before
the first token appears**, which is the latency you feel most, so it is off
until you have real documents to judge it against.

One subtlety the code handles: rerank scores are on a completely different
scale from cosine — a genuinely relevant passage might score 0.08. So
`RAG_MIN_SCORE` is **always applied to the cosine score**, before reranking.
Reranking only re-orders what already passed.

### Known limits

- **The search query is your raw message.** "What about the second one?" embeds
  badly, because on its own it means nothing. Rewriting the question using the
  conversation first would fix it, at the cost of an extra LLM call every turn.
- **No OCR.** Scanned PDFs fail.
- **No auth, no tenancy.** The library is global and any chat can attach
  anything in it. Right for a single-user learning project, wrong for a shared one.
- **Your text leaves the machine.** Chunks go to Cohere; retrieved chunks go to
  Groq. Do not upload anything you would not send to either.

---

## 11. Connecting to and inspecting your data

### How the app connects

Both connections are plain URLs in `.env`, read by `server/app/config.py`:

```
DATABASE_URL=postgresql://localhost:5432/chatbot
REDIS_URL=redis://localhost:6379
```

Neither carries a username or password, and that is correct on a local
Homebrew install:

- **Postgres** — Homebrew ships a `pg_hba.conf` with `trust` auth for
  `local`, `127.0.0.1/32` and `::1/128`. Any local connection is accepted
  without a password, and the role defaults to your macOS username. The file
  is at `/opt/homebrew/var/postgresql@18/pg_hba.conf`.
- **Redis** — Homebrew leaves `requirepass` empty, so no AUTH step is needed.
  Config at `/opt/homebrew/etc/redis.conf`.

In code:

| | File | Library |
|---|---|---|
| Postgres | `app/db/pool.py` | `asyncpg.create_pool()` — 1–10 connections, 5s connect timeout |
| Redis | `app/cache/redis_client.py` | `redis.asyncio.from_url()` — 3s connect timeout |

Postgres is opened at startup and the app **refuses to boot** if it fails.
Redis is attempted at startup and **only warns** if it fails. Both are closed
cleanly on shutdown (`lifespan` in `app/main.py`).

Check what the running app thinks:

```bash
curl http://localhost:8787/api/health
# {"ok":true,"model":"openai/gpt-oss-120b","postgres":"connected","redis":"connected",...}
```

---

### pgAdmin 4 — viewing the conversation history

On the **"Let's connect to the server"** screen, fill in:

| Field | Value |
|---|---|
| Existing Server (Optional) | *leave empty* |
| **Server Name** | `chatbot` *(any label you like)* |
| **Host name/address** | `localhost` |
| **Port** | `5432` |
| **Database** | `chatbot` |
| **User** | your macOS username — run `whoami` to get it |
| **Password** | *leave empty* |
| Role | *leave empty* |
| Service | *leave empty* |

Then **Connect & Open Query Tool**.

If pgAdmin insists the password field can't be blank, type anything — `trust`
auth ignores it.

Tables live under
**Servers → chatbot → Databases → chatbot → Schemas → public → Tables**.

Prefer the terminal? Same thing, no setup:

```bash
psql chatbot
```

#### Queries worth keeping

The full conversation history — exactly what gets replayed to the model:

```sql
SELECT s.title, m.id, m.role, m.content, m.token_estimate, m.created_at
FROM messages m
JOIN sessions s ON s.id = m.session_id
ORDER BY m.session_id, m.id;
```

One conversation at a time:

```sql
SELECT role, content, created_at
FROM messages
WHERE session_id = 'paste-a-uuid-here'
ORDER BY id;
```

All conversations with counts:

```sql
SELECT s.id, s.title, count(m.id) AS messages,
       s.summary IS NOT NULL AS compressed, s.updated_at
FROM sessions s
LEFT JOIN messages m ON m.session_id = s.id
GROUP BY s.id
ORDER BY s.updated_at DESC;
```

What got compressed away:

```sql
SELECT title, summarized_through_id, summary
FROM sessions WHERE summary IS NOT NULL;
```

**Timestamps are stored in UTC.** For local time:

```sql
SELECT role, content, created_at AT TIME ZONE 'Asia/Kolkata' AS local_time
FROM messages ORDER BY id;
```

---

### pgAdmin 4 — viewing chunks and embeddings

Uploaded documents live in the same database, so the connection you already
set up shows them too. There is a **view** built for browsing, so you do not
have to type SQL:

> **chatbot → Schemas → public → Views → `chunk_browser` → right-click →
> View/Edit Data → All Rows**

One grid, ordered by filename then chunk number:

| Column | What it tells you |
|---|---|
| `filename` | which document the chunk came from |
| `document_status` | `ready` means searchable |
| `chunk_index` | position in the document, from 0 |
| `page` | 1-based page for PDFs, `NULL` for formats without pages |
| `token_estimate` | what this chunk costs if retrieved |
| `content_preview` | the first 120 characters |
| `embedding_dims` | **1024** when embedded, `NULL` if not |
| `dim_1` `dim_2` `dim_3` | the first three numbers of the vector |
| `full_content` | the entire chunk text |

**To see a whole embedding**, open the table instead — *Tables →
`document_chunks` → View/Edit Data* — and click an `embedding` cell. pgAdmin
expands the full 1024-element array in its value viewer. It renders as a plain
Postgres array literal, `{0.0231,-0.0145,…}`, because `REAL[]` is an ordinary
column type. (Stored as `BYTEA` it would be unreadable hex, and as a pgvector
`vector` column pgAdmin would need the extension loaded to render it at all.)

Useful queries:

```sql
-- every chunk of one document, in order, with the start of its vector
SELECT chunk_index, page, left(content, 90) AS text, embedding[1:5] AS first_5_dims
FROM document_chunks
WHERE document_id = '<uuid>'
ORDER BY chunk_index;
```

```sql
-- ingestion health: did every chunk actually get a vector?
SELECT d.filename, d.status, d.chunk_count,
       count(c.embedding) AS embedded,
       d.chunk_count - count(c.embedding) AS missing
FROM documents d
LEFT JOIN document_chunks c ON c.document_id = d.id
GROUP BY d.id
ORDER BY d.created_at DESC;
```

```sql
-- proof the vectors are normalised: every row must read 1.0000
SELECT id, round(sqrt(sum(v * v))::numeric, 4) AS length
FROM document_chunks, unnest(embedding) AS v
GROUP BY id LIMIT 10;
```

```sql
-- which documents can each chat see?
SELECT s.title, d.filename, d.status
FROM session_documents sd
JOIN sessions s  ON s.id = sd.session_id
JOIN documents d ON d.id = sd.document_id
ORDER BY s.updated_at DESC;
```

```sql
-- the citations stored on past answers
SELECT id, left(content, 60) AS answer,
       jsonb_array_length(sources) AS cited,
       sources -> 0 ->> 'filename' AS first_source
FROM messages
WHERE sources IS NOT NULL
ORDER BY id DESC;
```

**Why there are no vectors in `messages`.** Only `document_chunks` is embedded.
Conversation history is handled by the context window and summarisation, not by
search — the two mechanisms are independent, which is why you can use either
one without the other.

---

### RedisInsight — viewing the cache

```bash
brew install --cask redis-insight
```

It installs as **"Redis Insight.app"**. On first launch macOS may block it —
right-click the app and choose **Open**.

Click **Add Redis Database** and fill in:

| Field | Value |
|---|---|
| **Host** | `127.0.0.1` (or `localhost`) |
| **Port** | `6379` |
| **Database Alias** | `chatbot` *(any label)* |
| **Username** | *leave empty* |
| **Password** | *leave empty* |
| Database Index | `0` |
| TLS | off |

#### Using it

- **Browse** tab lists the keys. They group into folders because RedisInsight
  splits on the `:` in `session:<uuid>:messages`.
- Click a `messages` key, then switch the value viewer from **Unicode** to
  **JSON** to see the cached message array formatted.
- Key size is a quick tell: `96 B` is an empty session (`[]`); the larger ones
  hold real turns.
- **TTL** counts down from 3600s. Keys expiring on their own is why a stale
  cache can never cause lasting trouble.
- **Profiler** (bottom bar) is `MONITOR` with a UI — see below.
- **CLI** (bottom bar) runs commands without leaving the app.

#### Same thing from the terminal

```bash
redis-cli keys 'session:*:messages'
redis-cli get "session:<uuid>:messages" | python3 -m json.tool
redis-cli ttl  "session:<uuid>:messages"
redis-cli info keyspace
```

#### Watch the cache work live

The clearest demo in the whole project:

```bash
redis-cli monitor
```

Leave it running, send a chat message in the browser, and watch the sequence:

```
DEL  session:<id>:messages     ← user message saved to Postgres, cache dropped
DEL  sessions:list
GET  session:<id>:messages     ← MISS (just deleted)
SET  session:<id>:messages     ← warmed from Postgres
DEL  session:<id>:messages     ← bot reply saved, dropped again
```

That is the entire caching rule, visible in real time.

---

### In the app itself

Click **Inspect** under the token meter. It shows the exact message array going
to the model — system prompt, summary and every message, with roles. No SQL
needed, and it's the same data the two tools above show.

### The same conversation, three ways

| | pgAdmin | RedisInsight | App |
|---|---|---|---|
| Shows | every message ever | the cached copy | what the model receives |
| Lifetime | forever | ~1 hour (TTL) | current turn |
| Role | source of truth | speed only | the replay itself |

Delete a key in RedisInsight and chat again — nothing breaks. It refills from
Postgres.

## 12. Troubleshooting

### `Cannot reach PostgreSQL`

```bash
brew services start postgresql@18
createdb chatbot
```

Postgres is required — the backend refuses to start without it, because
without history there is no context-awareness.

### `[redis] unavailable`

Harmless. The app runs without a cache. To fix:
`brew services start redis`

### `Groq rejected the API key (401)`

The key is wrong, revoked, or from another account. Make a fresh one at
https://console.groq.com/keys. A well-formed Groq key starts `gsk_` and is
56 characters.

### `Form data requires "python-multipart" to be installed`

The server will not start at all. Install the dependencies:

```bash
cd server && .venv/bin/python -m pip install -r requirements.txt
```

### `Document search is off: COHERE_API_KEY is not set` (503)

Expected if you have not set up document search. Chatting is unaffected. To
enable it, add `COHERE_API_KEY=...` to `.env` (key from
https://dashboard.cohere.com/api-keys) and restart the backend. The startup
banner tells you which state you are in:

```
[rag] ready -> embed-multilingual-v3.0, files in .../data/uploads
[rag] disabled - COHERE_API_KEY not set, document upload is off
```

### A document is stuck on `Embedding`

It is not stuck — a long PDF genuinely takes a while. Watch it move:

```sql
SELECT filename, status, chunk_count,
       (SELECT count(*) FROM document_chunks c
         WHERE c.document_id = d.id AND c.embedding IS NOT NULL) AS embedded
FROM documents d ORDER BY created_at DESC;
```

If the server restarted mid-ingest, the next startup marks it `failed` with
"Interrupted by a server restart" — press **Try again**.

### `FAILED · No extractable text found`

The PDF is scanned: it holds *images* of text, not text. Nothing can read it
without OCR, which this project does not do. Retrying will not help, which is
why the retry button is hidden for this failure.

### `Rate limited by Cohere (429)`

Embedding retries three times on its own (2s, then 4s) before giving up. If a
large document still fails, wait a minute and press **Try again** — reindexing
re-embeds from the chunks already in Postgres and never re-reads the file.

### The answer ignores my document

Work down this list:

1. **Is it ticked?** The footer strip above the composer says what is in
   scope. An unticked document is invisible to the chat.
2. **Is it `ready`?** The checkbox is disabled until it is.
3. **Did anything clear the relevance floor?** The backend logs
   `[rag] nothing cleared RAG_MIN_SCORE=0.2 (best was 0.173)`. If your
   documents are unusual, lower `RAG_MIN_SCORE`.
4. **Is the question self-contained?** The search uses your message verbatim,
   so "what about the second one?" embeds to nothing useful. Ask the fuller
   question.
5. **Check the vectors are normalised** — the SQL in §11. Every row must
   read `1.0000`.

### Citations show a document I deleted

Expected. Citations are stored with the answer so old replies keep their
provenance; deleting a document does not rewrite history.

### `Groq does not serve the model '...' (404)`

Your key's model list changed. Run:

```bash
cd server && .venv/bin/python -m app.list_models
```

Then set `GROQ_MODEL` in `.env` to one of the names it prints.

### `Rate limited by Groq (429)`

Free tier has per-minute limits. Wait, or lower `CONTEXT_TOKEN_BUDGET` so each
request carries fewer tokens.

### `Request too large for Groq (413)`

Lower `CONTEXT_TOKEN_BUDGET`.

### Bot replies are empty

You're on a reasoning model with too small a `max_tokens` — the whole budget
went to hidden reasoning. Raise `MAX_OUTPUT_TOKENS` or keep
`REASONING_EFFORT=low`. See the warning in §3.

### `Address already in use`

```bash
lsof -ti:8787 | xargs kill
```

### Messages saved but no reply appears

The user message is stored *before* the model is called (deliberately, so a
mid-reply crash can't lose it). A `user` row with no `assistant` row means the
model call failed — check the backend log for the error.

### venv broken after a Homebrew upgrade

```bash
rm -rf server/.venv
python3.13 -m venv server/.venv
server/.venv/bin/pip install -r server/requirements.txt
```

### Bot seems to forget things

Open **Inspect** and look at what's actually being sent. If old messages are
missing, the budget is doing its job — raise `CONTEXT_TOKEN_BUDGET`.

---

## 13. Switching models or providers

### A different Groq model

See what your key can use:

```bash
cd server && .venv/bin/python -m app.list_models
```

Then in `.env`:

```
GROQ_MODEL=openai/gpt-oss-120b     # answers you
SUMMARY_MODEL=openai/gpt-oss-20b   # only compresses old turns
```

Not every model on the list is a chat model — some are speech-to-text
(`whisper`), text-to-speech (`orpheus`), or safety classifiers
(`prompt-guard`). Check the context window column; anything under ~8k tokens is
not useful here.

### A different provider

`server/app/services/groq_service.py` is the only file that talks to the LLM,
and Groq speaks the standard OpenAI-compatible `/chat/completions` API. Most
other providers speak the same shape, so pointing this app at one usually means
changing only three things:

1. `base_url` in `config.py`
2. the API key name
3. the model ids

Nothing outside that one service file and `config.py` knows which provider is
behind the chat.

---

## 14. Persistence: what survives what

### Closing the lid / sleep

Everything survives. Processes stay in memory and resume.

### Restart or shutdown

| | Survives? | Why |
|---|---|---|
| **Chat history** (Postgres) | yes, always | on disk at `/opt/homebrew/var/postgresql@18` |
| **Documents + their vectors** | yes, always | same database, same disk |
| **Uploaded files** | yes | `data/uploads/`, git-ignored but not deleted |
| **Postgres service** | yes, auto-starts | `~/Library/LaunchAgents/sh.brew.postgresql@18.plist` |
| **Redis service** | yes, auto-starts | `~/Library/LaunchAgents/sh.brew.redis.plist` |
| **Redis cache contents** | mostly gone | 1-hour TTL expires overnight anyway |
| **Backend + frontend** | no — restart them | they're terminal processes, not services |

Losing the cache costs microseconds on the first read of each conversation.
It never costs messages.

Document embeddings are **not** a cache: they live in Postgres like everything
else, so you never pay to embed the same document twice. Even if you lost them,
**Try again** re-embeds from the chunk text already stored, without re-reading
the original file.

Redis is configured `save 3600 1 / 300 100 / 60 10000` with `appendonly no`,
so a hard power cut could lose recent cache writes. **This doesn't matter** —
every key is a copy of a Postgres row with an hour TTL.

---

## 15. Coming back after months

Your **data** will be there — Postgres rows have no expiry. Some **tooling**
may have drifted.

```bash
# 1. are the databases still up?
brew services list | grep -E 'postgres|redis'

# 2. start the app
cd ~/Desktop/chatbot/server && .venv/bin/python run.py
cd ~/Desktop/chatbot/client && npm run dev
```

If `curl http://localhost:8787/api/health` reports `postgres: connected`, every
conversation is in the sidebar exactly as you left it.

Most likely things to need a fix, in order:

| Risk | Fix |
|---|---|
| venv broken by `brew upgrade python@3.13` | recreate it — see §11 |
| `GROQ_MODEL` retired by Groq | `python -m app.list_models`, update `.env` |
| API key expired | new key at console.groq.com |

The venv is pinned to one Cellar path, so a Python patch upgrade breaks it.
`requirements.txt` is pinned precisely so recreating it is deterministic.

---

## 16. Backups

### Code

```bash
git init && git add . && git commit -m "Context-aware chatbot"
```

`.gitignore` already excludes `.env`, `.venv/`, `node_modules/`,
`__pycache__/` and `data/`, so neither your API keys nor your uploaded
documents end up in history.

### Conversations and documents

```bash
pg_dump chatbot > ~/chatbot-backup-$(date +%Y%m%d).sql
```

That one file holds everything that matters: chats, messages, documents, every
chunk and **every embedding** — because the vectors are an ordinary column, not
a separate store. Restoring it gives you a working, fully searchable chatbot
with no re-embedding and no API calls.

Restore:

```bash
createdb chatbot            # if it doesn't exist
psql chatbot < ~/chatbot-backup-20260101.sql
```

### The original files

```bash
cp -R data/uploads ~/chatbot-uploads-$(date +%Y%m%d)
```

Strictly optional. The *text* of every document is already in `document_chunks`
inside the dump, so search works perfectly without these. Back them up only if
you want the original PDFs themselves.

Redis needs no backup. It holds nothing that isn't in Postgres.

---

## 17. Testing

There's no automated test suite. What was verified by hand during development:

- conversation history persists in order, with token estimates
- Redis returns identical data and invalidates on write
- trimming keeps the payload under budget while always keeping the newest turns
- a summary replaces dropped messages and they're never re-sent
- deleting a session cascades to its messages
- live multi-turn recall (name, number and employer across three turns)

For document search, verified directly against the live APIs before building:

- Groq serves **no** embedding model — `/v1/embeddings` routes, every model 404s
- `embed-multilingual-v3.0` returns **1024** dimensions
- both `input_type` values are accepted (`search_document`, `search_query`)
- the batch cap is **96** — 97 texts is rejected, not truncated
- `rerank-v3.5` works and ranks correctly ("revenue rose 12%" above "the cat
  sat" for the query "earnings")
- every SQL statement used by the document repository, against the real database

Worth re-running yourself after install — a ranking bug is silent, so pin it
with a case whose answer you know:

```bash
cd server && .venv/bin/python -c "
import asyncio, numpy as np
from app.services.cohere_service import embed_documents, embed_query
from app.utils.vectors import cosine_scores

async def main():
    docs = ['Total revenue for Q3 was 4.2 million dollars',
            'The cat sat on the mat',
            'Our refund policy allows returns within 30 days']
    m = np.array(await embed_documents(docs), dtype=np.float32)
    q = np.asarray(await embed_query('what were the quarterly earnings?'), dtype=np.float32)
    s = cosine_scores(m, q)
    print([round(float(x), 3) for x in s])
    assert s.argmax() == 0, 'the revenue sentence should win'
    print('OK - normalisation and ranking are correct')

asyncio.run(main())"
```

If the scores come out nearly identical, or the cat wins, normalisation is
being applied on only one side — the single way this design breaks.
- streaming, non-streaming and title generation all return real text

To re-check the storage layer yourself:

```bash
cd server
.venv/bin/python -c "
import asyncio
from app.db.pool import connect_postgres, close_postgres
from app.cache.redis_client import connect_redis, close_redis
from app.repositories.session_repository import create_session, delete_session
from app.repositories.message_repository import add_message, get_messages

async def main():
    await connect_postgres(); await connect_redis()
    s = await create_session('probe')
    await add_message(s['id'], 'user', 'hello')
    print(await get_messages(s['id']))
    await delete_session(s['id'])
    await close_postgres(); await close_redis()

asyncio.run(main())"
```

---

## 18. Design decisions and why

**Why a backend at all, instead of calling Groq from React?**
The API key would be shipped to every browser. The key stays server-side; the
frontend only ever talks to `/api`.

**Why Postgres *and* Redis?**
Postgres is the source of truth — the backend refuses to start without it.
Redis is a cache — a warning if missing. That split means a cache outage
degrades speed, not correctness. It was a deliberate choice over "fall back to
in-memory", which would have meant two code paths through every storage call.

**Why is the history assembled on the server, not in the browser?**
The client sends one message. The server owns what the model sees. That keeps
context policy in one place and means a second client (curl, a mobile app)
behaves identically.

**Why summarise instead of just dropping old messages?**
Dropping means the bot genuinely forgets. Summarising keeps the gist at a
fraction of the token cost, and the originals stay in Postgres forever.

**Why is `CONTEXT_TOKEN_BUDGET` so small?**
8,000 against a 131k-token model is deliberate. It makes trimming and
summarisation observable in minutes instead of thousands of messages. Raise it
for real use.

**Why store the user's message before calling the model?**
So a crash or disconnect mid-reply can't lose what you typed. The side effect:
a `user` row with no `assistant` row is a reliable signal that a model call
failed.

**Why `fetch` plus manual SSE parsing instead of `EventSource`?**
`EventSource` can't POST, and we need to send a request body.

**Why is markdown rendered only after a reply finishes?**
Partial markdown is broken markdown. A half-arrived table is one malformed row
that reflows on every token, and an unclosed `**` bolds the rest of the
transcript. The streaming bubble stays plain text and the finished message is
re-rendered — the swap is barely visible, and the alternative thrashes.
(`rehype-raw` is deliberately not used: it would re-enable raw HTML from model
output and undo the escaping the library was chosen for.)

**Why plain JavaScript on the frontend and typed Python on the backend?**
The frontend is small and reads faster without type ceremony. The backend
carries the data contracts, where dataclasses and Pydantic earn their keep.

**Why a second provider just for embeddings?**
Not a choice. Groq serves no embedding models — its `/v1/embeddings` route
exists but every model 404s. Cohere does one job here and nothing else.

**Why vectors in a `REAL[]` column instead of a vector database?**
Because at this size the database is not the hard part. A dedicated vector
store (Chroma, Qdrant, pgvector) would add an install, a second place for data
to live, and a way for the two to drift out of sync — in exchange for speeding
up a search that already takes under a millisecond. Keeping vectors in Postgres
means "Postgres is the source of truth" stays literally true, deleting a
document cascades, a backup captures everything, and you can read the vectors
in pgAdmin. The honest cost: a brute-force scan stops being the right answer
somewhere around 100k chunks. At that point, add pgvector.

**Why normalise the vectors on the way in?**
So cosine similarity becomes a plain dot product and the whole search is
`matrix @ query`. The alternative — dividing by both magnitudes at query
time — is the same answer with more arithmetic and more to get wrong.

**Why does retrieval get a fixed 25% of the context window?**
Given the whole window, a long document fills it, and the bot answers with
perfect citations and no memory of the conversation. Capping it keeps both
abilities working at once. Excerpts that do not fit are dropped rather than
truncated, because the model cannot tell a severed excerpt from a whole one.

**Why does uploading return 202 and ingest in the background?**
Embedding a 40-page PDF is ~120 chunks and several API round-trips. Doing it
inside the request means a dead UI and a gateway timeout on anything large.
The consequence is that `documents.status` is not decoration — a background
task's exception reaches nobody, so the column is the only channel a failure
has.

**Why does the browser poll for upload status instead of streaming it?**
Browsers allow ~6 connections per origin and the chat reply already holds one.
A status stream per document would exhaust that after a few uploads, and it
would be paying streaming's full cost to deliver a status word and a count.
Polling also survives a reload, a second tab, and a mid-upload server restart
for free.

**Why are citations stored instead of being live?**
Scrolling back to an answer you are about to act on and finding its provenance
gone is precisely the failure RAG exists to prevent. Storing 600 characters per
passage is a small price.

**Why is reranking off by default?**
It adds an API round-trip *before the first token*, which is the latency you
notice most, for a quality gain you cannot judge until you have real documents
loaded. The code is there; flip `RAG_RERANK=true` and compare.

---

## 19. Deploying to Render

One web service runs everything: FastAPI serves the API **and** the built
React app, so there is a single URL and no CORS to configure. A managed
Postgres sits behind it. Redis is skipped — the app already degrades to
Postgres with only a log warning.

```
                ┌─────────────────────────────┐
  browser ─────▶│  Render Web Service         │
                │   /api/*   FastAPI          │──▶ Groq    (replies)
                │   /*       client/dist      │──▶ Cohere  (embeddings)
                └──────────────┬──────────────┘
                               └────────────────▶ Render Postgres
                                                  history, documents,
                                                  chunks AND embeddings
```

### Read this before you start: the free tier

| | Reality |
|---|---|
| **Free Postgres expires** | **30 days after creation**, then a 14-day grace period, then it is **deleted with all its data**. Upgrade it or use Neon's free tier (no expiry) |
| **Free web service sleeps** | after 15 minutes with no traffic; the next request waits ~1 minute while it wakes |
| **No persistent disk** | the filesystem resets on every deploy, restart and wake |

The missing disk sounds fatal and is not. Your documents' **text and
embeddings live in Postgres**, and reindexing re-embeds from those rows
without ever re-reading the original file. The upload only needs to survive
the few seconds it takes to ingest, which `/tmp` handles. What you lose is
the ability to download the original PDF back — nothing about search.

The database expiry is the one that actually matters. Decide up front:
upgrade the Render database, or point `DATABASE_URL` at a
[Neon](https://neon.tech) free database instead. The code is identical either
way — it is one connection string.

### 1. Put the code on GitHub

Render deploys from a repository, and this project has no git history yet:

```bash
cd /Users/bkishor/Desktop/chatbot
git init
git add -A
git commit -m "Context-aware chatbot with document search"
```

Check that your keys stayed out of it — this must print **nothing**:

```bash
git ls-files | grep -x ".env"
```

Then create an empty repo on GitHub and push:

```bash
git remote add origin https://github.com/<you>/<repo>.git
git branch -M main
git push -u origin main
```

### 2. Create the service

In Render: **New → Blueprint**, pick the repository. Render reads
`render.yaml` from the repo root and creates both the web service and the
database.

It will prompt for the two secrets, because they are marked `sync: false` in
the blueprint and deliberately kept out of git:

| Variable | Value |
|---|---|
| `GROQ_API_KEY` | your Groq key |
| `COHERE_API_KEY` | your Cohere key |

`DATABASE_URL`, `UPLOAD_DIR` and `CLIENT_DIST` are wired automatically.

*(Prefer clicking? **New → Web Service**, runtime Python, build command
`npm --prefix client ci && npm --prefix client run build && pip install -r
server/requirements.txt`, start command `cd server && python run.py`, health
check path `/api/health`, then add the env vars by hand.)*

### 3. The schema creates itself

`run_migrations()` runs on startup and every statement is `IF NOT EXISTS`, so
the first boot creates all five tables and the `chunk_browser` view. There is
nothing to run manually.

Watch the deploy log for:

```
[postgres] connected -> postgresql://...
[postgres] schema is up to date
[redis] unavailable (...) - running without cache     <- expected, Redis skipped
[rag] ready -> embed-multilingual-v3.0, files in /tmp/uploads
[web] serving the frontend from /opt/render/project/src/client/dist
```

Then check it:

```bash
curl https://<your-service>.onrender.com/api/health
```

### Connecting pgAdmin 4 to the deployed database

Exactly like the local one in §11, with three differences: a real password,
a remote host, and SSL.

In Render: **your database → Connect → External Connection**. It gives you a
URL shaped like
`postgresql://USER:PASSWORD@HOST.oregon-postgres.render.com/DBNAME`.

In pgAdmin, **Register → Server**:

| Tab | Field | Value |
|---|---|---|
| General | Name | `chatbot on render` (any label) |
| Connection | Host name/address | the `HOST...render.com` part |
| Connection | Port | `5432` |
| Connection | Maintenance database | the `DBNAME` part |
| Connection | Username | the `USER` part |
| Connection | Password | the `PASSWORD` part — tick **Save password** |
| **Parameters** | **SSL mode** | **`require`** |

That SSL mode is the one people miss. Render refuses unencrypted
connections, and without it pgAdmin fails with a connection error that does
not mention SSL.

Everything from §11 then works unchanged against production: `chunk_browser`,
the embedding cells, the normalisation check, all of it. Use the **external**
URL — the internal one only resolves from inside Render's network.

### Keeping a free database alive past 30 days

`pg_dump` works against the external URL, so nothing is ever trapped:

```bash
pg_dump "postgresql://USER:PASSWORD@HOST.oregon-postgres.render.com/DBNAME" \
  > ~/chatbot-render-$(date +%Y%m%d).sql
```

That one file holds the chats, the documents, every chunk and **every
embedding** — because the vectors are an ordinary `REAL[]` column, not a
separate service. Restoring it elsewhere gives you a working, fully
searchable chatbot with no re-embedding and no API calls.

### Deployment troubleshooting

**Build fails on `npm ci`** — `client/package-lock.json` must be committed.
`git ls-files client/package-lock.json` should print it.

**`Form data requires "python-multipart"`** — `server/requirements.txt` was
not installed. Check the build command includes the `pip install` step.

**Blank page, API works** — `client/dist` did not reach the server. The log
line `[web] no client/dist` confirms it; the build command must run
`npm --prefix client run build` *before* the service starts.

**First request after a break takes a minute** — that is the free tier
waking up, not a bug. A paid instance does not sleep.

**Uploads vanish after a redeploy** — expected on the free tier, and harmless:
the chunks and embeddings are in Postgres. Only the original files are gone.

**`connection refused` from pgAdmin** — you used the internal URL. Use the
external one, and set SSL mode to `require`.

### What is different in production

| | Local | On Render |
|---|---|---|
| Frontend | Vite dev server on `:5173` | built once, served by FastAPI |
| CORS | needed, for the Vite port | not needed, same origin |
| Auto-reload | on | off (`RENDER` is set) |
| Uploads | `data/uploads/` | `/tmp/uploads`, ephemeral |
| Redis | local Homebrew | absent; the app degrades as designed |
| Secrets | `.env` | Render environment variables |

---

## 20. FAQ

**Does it really remember, or is it re-reading a file?**
It re-reads Postgres. The model is stateless — "memory" is the server
replaying the conversation on every request. **Inspect** shows you the replay.

**Where do I see my chats?**
In the app sidebar, or `SELECT * FROM messages` in pgAdmin, or
`GET /api/sessions/{id}`.

**Can I run it without Redis?** Yes. It warns and uses Postgres directly.

**Can I run it without Postgres?** No. That's where the memory lives.

**Will it work offline?** The UI loads and your history displays, but replies
need network access to Groq.

**How much does it cost?** Groq's free tier covers casual use; limits are
per-minute. Watch the token meter — that's roughly your cost per turn.

**Can I use Claude?** Not through Groq — it serves Llama, Qwen and GPT-OSS.
You would need to point `groq_service.py` at a provider that offers Claude.

**Why are the timestamps wrong?** They're UTC. See §11 for converting.

**Why does my first message show no reply?** The model call failed. Check the
backend log — most often a 401 (key) or 404 (model name).

**How do I start over?** Delete chats with the × in the sidebar, or:

```sql
DELETE FROM sessions;   -- messages cascade
```

**How do I change the bot's personality?** Set `SYSTEM_PROMPT` in `.env`.

**Does the frontend need building to deploy?**
`npm --prefix client run build` produces `client/dist/`. The setup here uses
Vite's dev server with a proxy to `:8787`.

### Document search

**Do I have to use document search?** No. Leave `COHERE_API_KEY` empty and the
app behaves exactly as it did before — only uploads are refused.

**Why Cohere and not Groq?** Groq serves no embedding models. Verified: the
`/v1/embeddings` route exists but every model returns 404.

**Do I need a vector database?** No. The vectors are a `REAL[]` column in the
same Postgres database. Nothing extra to install, nothing extra to run.

**Why is my document not being used?** Most often it is simply not ticked —
the strip above the composer tells you what is in scope. See §12 for the
full checklist.

**Can it read scanned PDFs?** No. A scanned PDF is images of text; reading it
needs OCR, which is out of scope. Ingestion fails with a message saying so.

**How big can a file be?** 10 MB by default (`MAX_UPLOAD_BYTES`). The real
limit in practice is patience: every 1200 characters is one chunk, and chunks
are embedded 96 at a time.

**Does a document belong to one chat?** No — the library is global. Each chat
ticks the subset it is allowed to search, so a PDF is uploaded once and reused
anywhere.

**What happens if I upload the same file twice?** It is matched on a SHA-256 of
the bytes and the existing document is returned, so you do not pay to embed it
again. A renamed copy still counts as the same file.

**Does my document leave my machine?** Yes. Chunks go to Cohere to be embedded,
and retrieved passages go to Groq as part of the prompt. Do not upload anything
you would not send to either.

**What does the score next to a citation mean?** Cosine similarity between your
question and that passage, 0 to 1. Anything below `RAG_MIN_SCORE` (0.20) was
discarded as noise. With `RAG_RERANK=true` it is the reranker's relevance score
instead, which is on a different and much lower scale.

**Why did my context meter fill up faster after attaching documents?**
Because excerpts are charged against the same budget as history — up to 25% of
it. That is the honest accounting: documents and conversation compete for one
window, so the chat summarises sooner.

**Can I change the embedding model?** Yes, `COHERE_EMBED_MODEL` in `.env`. But
reindex every document afterwards: vectors from two different models are not
comparable, and mixing them silently produces nonsense rankings.

**How do I delete everything document-related?**

```sql
DELETE FROM documents;   -- chunks, vectors and attachments all cascade
```

```bash
rm -rf data/uploads/*    -- and the original files
```
