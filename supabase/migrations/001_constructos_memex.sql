-- ConstructOS Alpha-2.5.1 — Supabase Migration
-- 001_constructos_memex.sql
-- ================================================================
-- Establishes the persistent memory and RAG vector tables required
-- by the Enterprise Agent Workspace (openai/gpt-oss-120b engine).
--
-- Run in: Supabase Dashboard → SQL Editor → New Query → Run
-- ================================================================

-- ── Prerequisites ──────────────────────────────────────────────────────────

-- Enable the pgvector extension (required for vector similarity search).
-- Must be enabled once per Supabase project.
CREATE EXTENSION IF NOT EXISTS vector;

-- ── 1. Agent Memory Sessions ───────────────────────────────────────────────
-- Stores persistent chat session state for the Constructor GPT enterprise agent.
-- Each row represents one conversation thread with its full message history.

CREATE TABLE IF NOT EXISTS public.agent_memory_sessions (
    id          UUID            PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID            NOT NULL,
    title       TEXT            NOT NULL DEFAULT 'New Conversation',
    messages    JSONB           NOT NULL DEFAULT '[]'::JSONB,
    created_at  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- Index for fast user-scoped session queries (most recent first)
CREATE INDEX IF NOT EXISTS idx_agent_memory_sessions_user_id
    ON public.agent_memory_sessions (user_id, updated_at DESC);

-- Auto-update updated_at on row modification
CREATE OR REPLACE FUNCTION public.update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_agent_memory_sessions_updated_at ON public.agent_memory_sessions;
CREATE TRIGGER trg_agent_memory_sessions_updated_at
    BEFORE UPDATE ON public.agent_memory_sessions
    FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();

-- Row-level security: users can only see their own sessions.
ALTER TABLE public.agent_memory_sessions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can manage their own sessions" ON public.agent_memory_sessions;
CREATE POLICY "Users can manage their own sessions"
    ON public.agent_memory_sessions
    FOR ALL
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

-- Service role bypass (used by FastAPI backend with SERVICE_ROLE_KEY)
DROP POLICY IF EXISTS "Service role full access sessions" ON public.agent_memory_sessions;
CREATE POLICY "Service role full access sessions"
    ON public.agent_memory_sessions
    FOR ALL
    USING (true)
    WITH CHECK (true);


-- ── 2. Project Knowledge Vectors (RAG) ────────────────────────────────────
-- Stores text chunks and their vector embeddings for Retrieval-Augmented
-- Generation. Populated via POST /api/agent/upload_document.
-- Cosine similarity search powered by pgvector.

CREATE TABLE IF NOT EXISTS public.project_knowledge_vectors (
    id               UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id       UUID        NOT NULL,
    source_filename  TEXT        NOT NULL,
    chunk_index      INTEGER     NOT NULL DEFAULT 0,
    chunk_text       TEXT        NOT NULL,
    -- Embedding dimension: 1536 (nomic-embed-text-v1.5 via Groq)
    embedding        vector(1536),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Index on project_id for fast per-project filtering
CREATE INDEX IF NOT EXISTS idx_project_knowledge_vectors_project_id
    ON public.project_knowledge_vectors (project_id);

-- IVFFlat index for approximate nearest-neighbour search (cosine distance)
-- NOTE: Requires at least 100 rows before the index becomes beneficial.
-- Set lists = ceil(sqrt(total_rows)). Starting at 10 for small datasets.
CREATE INDEX IF NOT EXISTS idx_project_knowledge_vectors_embedding
    ON public.project_knowledge_vectors
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 10);

-- RLS: project vectors accessible by any authenticated user (project-level auth
-- is enforced at the application layer via project_id).
ALTER TABLE public.project_knowledge_vectors ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Authenticated users can read vectors" ON public.project_knowledge_vectors;
CREATE POLICY "Authenticated users can read vectors"
    ON public.project_knowledge_vectors
    FOR SELECT
    USING (auth.role() = 'authenticated');

DROP POLICY IF EXISTS "Service role full access vectors" ON public.project_knowledge_vectors;
CREATE POLICY "Service role full access vectors"
    ON public.project_knowledge_vectors
    FOR ALL
    USING (true)
    WITH CHECK (true);


-- ── 3. Cosine Similarity Search Function ──────────────────────────────────
-- Called by the FastAPI /api/agent/retrieve_context endpoint.
-- Returns the top-K most relevant chunks for a given project and query vector.

CREATE OR REPLACE FUNCTION public.match_project_documents(
    query_embedding   vector(1536),
    filter_project_id UUID,
    match_count       INTEGER DEFAULT 5
)
RETURNS TABLE (
    id               UUID,
    project_id       UUID,
    source_filename  TEXT,
    chunk_index      INTEGER,
    chunk_text       TEXT,
    similarity       FLOAT
)
LANGUAGE sql STABLE
AS $$
    SELECT
        pkv.id,
        pkv.project_id,
        pkv.source_filename,
        pkv.chunk_index,
        pkv.chunk_text,
        1 - (pkv.embedding <=> query_embedding) AS similarity
    FROM public.project_knowledge_vectors pkv
    WHERE pkv.project_id = filter_project_id
    ORDER BY pkv.embedding <=> query_embedding
    LIMIT match_count;
$$;

-- ── 4. Realtime Publication (for Flutter Supabase Realtime) ───────────────
-- Allow the Flutter client to subscribe to session changes in real-time.

ALTER PUBLICATION supabase_realtime ADD TABLE public.agent_memory_sessions;

-- ── Done ───────────────────────────────────────────────────────────────────
-- Migration complete. Verify with:
--   SELECT table_name FROM information_schema.tables
--   WHERE table_schema = 'public'
--   AND table_name IN ('agent_memory_sessions', 'project_knowledge_vectors');
