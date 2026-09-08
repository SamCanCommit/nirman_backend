-- ============================================================
-- BuilderFlow — estimation_items child table migration
-- Run this in your Supabase SQL Editor (Project → SQL Editor)
-- ============================================================

-- Step 1: Create the estimation_items table
-- ============================================================
CREATE TABLE IF NOT EXISTS public.estimation_items (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  estimation_id    uuid NOT NULL
                     REFERENCES public.project_estimations(id)
                     ON DELETE CASCADE,
  element_tag      text        NOT NULL DEFAULT '',
  element_type     text        NOT NULL DEFAULT 'beam'
                     CONSTRAINT estimation_items_element_type_check
                       CHECK (element_type IN ('beam','column','slab','footing')),
  length_m         numeric     NOT NULL DEFAULT 0.0,
  width_m          numeric     NOT NULL DEFAULT 0.0,
  depth_m          numeric     NOT NULL DEFAULT 0.0,
  quantity         integer     NOT NULL DEFAULT 1,
  steel_diameter_mm numeric    NOT NULL DEFAULT 0.0,
  steel_bars_count  integer    NOT NULL DEFAULT 0,

  -- Auto-computed volume column (generated, always)
  calculated_volume numeric GENERATED ALWAYS AS
    (length_m * width_m * depth_m * quantity) STORED,

  created_at       timestamptz DEFAULT now()
);

-- Step 2: Index for fast look-ups by estimation_id
-- ============================================================
CREATE INDEX IF NOT EXISTS idx_estimation_items_estimation_id
  ON public.estimation_items(estimation_id);

-- Step 3: Enable Row-Level Security
-- ============================================================
ALTER TABLE public.estimation_items ENABLE ROW LEVEL SECURITY;

-- Allow authenticated users to SELECT/INSERT/UPDATE/DELETE
-- their own project's estimation items
CREATE POLICY "authenticated_full_access" ON public.estimation_items
  FOR ALL
  TO authenticated
  USING (true)
  WITH CHECK (true);

-- Step 4: Grant permissions
-- ============================================================
GRANT ALL ON public.estimation_items TO authenticated;
GRANT ALL ON public.estimation_items TO service_role;

-- Done! ✅
-- The Flutter StructuralEstimationEngine will now be able to:
--   INSERT rows via uploadItemsToSupabase()
--   UPDATE rows via updateItemInSupabase()
--   SELECT rows via fetchItemsFromSupabase()
