-- ============================================================
--  Conversation storage
--
--  Two tables, one relationship:
--    sessions  - one row per conversation (a "chat")
--    messages  - one row per turn, belonging to a session
--
--  Postgres is the SOURCE OF TRUTH. Redis only ever holds copies.
-- ============================================================

CREATE TABLE IF NOT EXISTS sessions (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  title       TEXT NOT NULL DEFAULT 'New chat',

  -- CONTEXT WINDOW MANAGEMENT -------------------------------
  -- When the history grows past our token budget, the oldest turns are
  -- compressed into `summary` and we record how far that compression
  -- reached in `summarized_through_id`. Messages at or below that id are
  -- never sent to the model again - the summary stands in for them.
  summary                 TEXT,
  summarized_through_id   BIGINT,

  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS messages (
  id          BIGSERIAL PRIMARY KEY,
  session_id  UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,

  -- MESSAGE ROLES -------------------------------------------
  -- 'user'      - what the human typed
  -- 'assistant' - what the model replied
  -- 'system'    - instructions that shape the model's behaviour
  role        TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),

  content     TEXT NOT NULL,
  -- Cached token estimate so we can budget context without re-counting.
  token_estimate INTEGER NOT NULL DEFAULT 0,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- History is always read as "this session, in id order", so index that.
CREATE INDEX IF NOT EXISTS messages_session_id_idx
  ON messages (session_id, id);

-- The sidebar lists sessions most-recently-used first.
CREATE INDEX IF NOT EXISTS sessions_updated_at_idx
  ON sessions (updated_at DESC);

-- ============================================================
--  Document retrieval (RAG)
--
--  Same rule as Redis: POSTGRES IS THE SOURCE OF TRUTH.
--  Here it is the ONLY truth - the embeddings live in a plain
--  REAL[] column beside the text they describe, so there is no
--  second store to drift out of sync and nothing extra to run.
--
--  Three tables:
--    documents          one row per uploaded file
--    document_chunks    the pieces, each with its 1024-float vector
--    session_documents  which documents a given chat is allowed to see
-- ============================================================

CREATE TABLE IF NOT EXISTS documents (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  filename      TEXT NOT NULL,
  source_type   TEXT NOT NULL CHECK (source_type IN ('pdf', 'txt', 'md', 'docx', 'paste')),
  byte_size     BIGINT NOT NULL DEFAULT 0,

  -- Where the original bytes landed. Pasted text is written out as a .txt
  -- so that every document has a file and ingestion has only one code path.
  stored_path   TEXT,
  -- Lets us notice the same file uploaded twice and skip paying to embed it again.
  content_sha256 TEXT,

  -- INGESTION STATUS ----------------------------------------
  -- Embedding a long PDF takes many seconds and several API calls, so it
  -- happens in the background. This column is how the browser finds out
  -- how it went: a background task's exception reaches nobody otherwise.
  --
  --   uploaded  - bytes are on disk, nothing read yet
  --   parsing   - extracting text (CPU only)
  --   embedding - calling Cohere, the slow part
  --   ready     - searchable
  --   failed    - see `error`; press Reindex to try again
  status        TEXT NOT NULL DEFAULT 'uploaded'
                CHECK (status IN ('uploaded', 'parsing', 'embedding', 'ready', 'failed')),
  error         TEXT,

  chunk_count    INTEGER NOT NULL DEFAULT 0,
  token_estimate INTEGER NOT NULL DEFAULT 0,

  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS document_chunks (
  id             BIGSERIAL PRIMARY KEY,
  document_id    UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  chunk_index    INTEGER NOT NULL,

  content        TEXT NOT NULL,
  token_estimate INTEGER NOT NULL DEFAULT 0,
  -- 1-based page number for PDFs, NULL for formats without pages. Citations only.
  page           INTEGER,

  -- THE EMBEDDING -------------------------------------------
  -- 1024 floats from Cohere's embed-multilingual-v3.0, already scaled to
  -- length 1. Because both sides are length 1, cosine similarity is just
  -- the dot product - see app/utils/vectors.py.
  --
  -- REAL[] is a core Postgres type: no extension to install, and you can
  -- read it in pgAdmin like any other column. NULL until embedding finishes.
  embedding      REAL[],

  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (document_id, chunk_index)
);

-- Documents are a GLOBAL library: uploaded once, reusable in any chat.
-- This table records which subset a given chat is allowed to search.
CREATE TABLE IF NOT EXISTS session_documents (
  session_id   UUID NOT NULL REFERENCES sessions(id)  ON DELETE CASCADE,
  document_id  UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  attached_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (session_id, document_id)
);

-- Which passages an answer was built from, kept so that scrolling back to an
-- old reply still shows its sources. CREATE TABLE IF NOT EXISTS will not alter
-- a table that already exists, so this column needs its own statement.
ALTER TABLE messages ADD COLUMN IF NOT EXISTS sources JSONB;

CREATE INDEX IF NOT EXISTS documents_created_at_idx
  ON documents (created_at DESC);

CREATE INDEX IF NOT EXISTS document_chunks_document_idx
  ON document_chunks (document_id, chunk_index);

CREATE INDEX IF NOT EXISTS session_documents_doc_idx
  ON session_documents (document_id);

-- Deliberately NO index on `embedding`. We score a few hundred rows per
-- question with one matrix multiply; a brute-force scan IS the right
-- algorithm at this size. Past ~100k chunks you would want the pgvector
-- extension and an HNSW index instead.


-- ============================================================
--  A view for looking at your data
--
--  Open pgAdmin -> chatbot -> Schemas -> public -> Views ->
--  chunk_browser -> right-click -> View/Edit Data -> All Rows
--  and every chunk of every document is there, with proof that
--  its embedding exists and is the right size.
-- ============================================================

CREATE OR REPLACE VIEW chunk_browser AS
SELECT
  c.id,
  d.filename,
  d.status                           AS document_status,
  c.chunk_index,
  c.page,
  c.token_estimate,
  left(c.content, 120)               AS content_preview,
  -- 1024 once embedded, NULL while still ingesting or after a failure.
  array_length(c.embedding, 1)       AS embedding_dims,
  -- The first three numbers, so you can see the vector is real data.
  round(c.embedding[1]::numeric, 4)  AS dim_1,
  round(c.embedding[2]::numeric, 4)  AS dim_2,
  round(c.embedding[3]::numeric, 4)  AS dim_3,
  c.content                          AS full_content,
  c.created_at
FROM document_chunks c
JOIN documents d ON d.id = c.document_id
ORDER BY d.filename, c.chunk_index;
