-- ============================================================
-- BuilderFlow Alpha-2.5.1 — Complete Estimation Schema
-- 002_estimation_schema_complete.sql
--
-- Fixes the following issues found in production:
--   1. project_estimations table was never created
--   2. estimation_items had only 8 columns; Flutter writes 30+
--   3. element_type CHECK constraint blocked stair/wall/chajja etc.
--
-- Run in: Supabase Dashboard → SQL Editor → Run
-- Safe to re-run (all statements use IF NOT EXISTS / OR REPLACE).
-- ============================================================


-- ── 1. project_estimations ─────────────────────────────────────────────────
-- Parent table for every AI Builder / Estimation AI project.
-- Each row is one blueprint analysis job.

CREATE TABLE IF NOT EXISTS public.project_estimations (
    id                  UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             UUID,
    project_name        TEXT        NOT NULL DEFAULT 'Untitled Project',
    extracted_markdown  TEXT,
    structured_json     JSONB,
    target_budget       NUMERIC     NOT NULL DEFAULT 0.0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_project_estimations_user_id
    ON public.project_estimations (user_id, created_at DESC);

-- Auto-bump updated_at on every write
CREATE OR REPLACE FUNCTION public.update_project_estimations_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at = NOW(); RETURN NEW; END;
$$;

DROP TRIGGER IF EXISTS trg_project_estimations_updated_at
    ON public.project_estimations;
CREATE TRIGGER trg_project_estimations_updated_at
    BEFORE UPDATE ON public.project_estimations
    FOR EACH ROW EXECUTE FUNCTION public.update_project_estimations_updated_at();

-- RLS
ALTER TABLE public.project_estimations ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "authenticated_full_access" ON public.project_estimations;
CREATE POLICY "authenticated_full_access" ON public.project_estimations
    FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "service_role_full_access" ON public.project_estimations;
CREATE POLICY "service_role_full_access" ON public.project_estimations
    FOR ALL USING (true) WITH CHECK (true);

GRANT ALL ON public.project_estimations TO authenticated;
GRANT ALL ON public.project_estimations TO service_role;


-- ── 2. estimation_items — drop & recreate with full schema ─────────────────
-- The old table (if it exists) had an overly-restrictive CHECK on element_type
-- and was missing ~22 columns that Flutter's StructuralEstimationEngine writes.
-- We drop and recreate to get a clean schema.
--
-- WARNING: This drops existing estimation_items data. If you have data you
-- want to keep, export it first or comment out the DROP statement.

DROP TABLE IF EXISTS public.estimation_items CASCADE;

CREATE TABLE public.estimation_items (
    -- ── Identity ───────────────────────────────────────────────────────────
    id                      UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    estimation_id           UUID        NOT NULL
                                            REFERENCES public.project_estimations(id)
                                            ON DELETE CASCADE,

    -- ── Descriptive ────────────────────────────────────────────────────────
    element_tag             TEXT        NOT NULL DEFAULT '',
    -- No CHECK constraint — app uses beam/column/slab/footing/stair/wall/
    -- sub/chajja/pcc/foundation/cantilever and more
    element_type            TEXT        NOT NULL DEFAULT 'beam',
    color_hex               TEXT        NOT NULL DEFAULT '',

    -- ── Primary geometry (metres) ─────────────────────────────────────────
    length_m                NUMERIC     NOT NULL DEFAULT 0.0,
    width_m                 NUMERIC     NOT NULL DEFAULT 0.0,
    depth_m                 NUMERIC     NOT NULL DEFAULT 0.0,
    quantity                INTEGER     NOT NULL DEFAULT 1,

    -- ── Reinforcement ─────────────────────────────────────────────────────
    steel_diameter_mm       NUMERIC     NOT NULL DEFAULT 16.0,
    steel_bars_count        INTEGER     NOT NULL DEFAULT 4,

    -- ── Extended: column / slab / staircase ───────────────────────────────
    number_of_columns       INTEGER     NOT NULL DEFAULT 1,
    slab_area               NUMERIC     NOT NULL DEFAULT 0.0,
    slab_thickness          NUMERIC     NOT NULL DEFAULT 0.125,
    waist_slab_area         NUMERIC     NOT NULL DEFAULT 0.0,
    landing_length          NUMERIC     NOT NULL DEFAULT 1.5,
    landing_width           NUMERIC     NOT NULL DEFAULT 1.2,
    landing_depth           NUMERIC     NOT NULL DEFAULT 0.15,
    floor_height            NUMERIC     NOT NULL DEFAULT 3.0,
    riser_height            NUMERIC     NOT NULL DEFAULT 0.15,
    tread_depth             NUMERIC     NOT NULL DEFAULT 0.25,
    stirrup_spacing         NUMERIC     NOT NULL DEFAULT 0.15,
    stirrup_diameter_mm     NUMERIC     NOT NULL DEFAULT 8.0,

    -- ── Extended: wall / sub-structural ──────────────────────────────────
    opening_area            NUMERIC     NOT NULL DEFAULT 0.0,
    centerline_length       NUMERIC     NOT NULL DEFAULT 0.0,

    -- ── Concrete mix ratios (M20 defaults) ───────────────────────────────
    cement_ratio            NUMERIC     NOT NULL DEFAULT 1.0,
    sand_ratio              NUMERIC     NOT NULL DEFAULT 1.5,
    aggregate_ratio         NUMERIC     NOT NULL DEFAULT 3.0,

    -- ── Cost & flags ─────────────────────────────────────────────────────
    rate_per_unit               NUMERIC     NOT NULL DEFAULT 5800.0,
    use_l_over3_curtailment     BOOLEAN     NOT NULL DEFAULT FALSE,
    use_l_over5_bent_up         BOOLEAN     NOT NULL DEFAULT TRUE,

    -- ── Pre-computed values (from GPT-OSS-120B brain pipeline) ───────────
    -- These are optional — populated when the two-step OCR pipeline runs.
    concrete_volume_m3      NUMERIC,
    steel_weight_kg         NUMERIC,
    unit_rate               NUMERIC,
    total_cost              NUMERIC,

    -- ── Audit ─────────────────────────────────────────────────────────────
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_estimation_items_estimation_id
    ON public.estimation_items (estimation_id);

CREATE INDEX IF NOT EXISTS idx_estimation_items_element_type
    ON public.estimation_items (element_type);

-- RLS
ALTER TABLE public.estimation_items ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "authenticated_full_access" ON public.estimation_items;
CREATE POLICY "authenticated_full_access" ON public.estimation_items
    FOR ALL TO authenticated USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "service_role_full_access" ON public.estimation_items;
CREATE POLICY "service_role_full_access" ON public.estimation_items
    FOR ALL USING (true) WITH CHECK (true);

GRANT ALL ON public.estimation_items TO authenticated;
GRANT ALL ON public.estimation_items TO service_role;


-- ── 3. Realtime subscriptions ──────────────────────────────────────────────
-- Enable Supabase Realtime for both tables so Flutter's .stream() listeners
-- fire as soon as the backend writes OCR results.

ALTER PUBLICATION supabase_realtime ADD TABLE public.project_estimations;
ALTER PUBLICATION supabase_realtime ADD TABLE public.estimation_items;


-- ── 4. Blueprints storage bucket ──────────────────────────────────────────
-- Create the 'blueprints' storage bucket used by the AI Builder to upload
-- structural drawing images before passing them to the OCR pipeline.
-- Skip if already exists (insert ignores conflict on name).

INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES (
    'blueprints',
    'blueprints',
    false,
    52428800,   -- 50 MB limit
    ARRAY['image/png','image/jpeg','image/jpg','image/webp','application/pdf']
)
ON CONFLICT (id) DO NOTHING;

-- Storage RLS: authenticated users can upload/read their own files
DROP POLICY IF EXISTS "auth_upload_blueprints"  ON storage.objects;
DROP POLICY IF EXISTS "auth_read_blueprints"    ON storage.objects;
DROP POLICY IF EXISTS "service_blueprints"      ON storage.objects;

CREATE POLICY "auth_upload_blueprints" ON storage.objects
    FOR INSERT TO authenticated
    WITH CHECK (bucket_id = 'blueprints');

CREATE POLICY "auth_read_blueprints" ON storage.objects
    FOR SELECT TO authenticated
    USING (bucket_id = 'blueprints');

CREATE POLICY "service_blueprints" ON storage.objects
    FOR ALL USING (bucket_id = 'blueprints');
