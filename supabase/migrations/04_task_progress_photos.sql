-- ==============================================================================
-- Migration 04: Task Progress Photo Evidence & Dashboard Sync
-- Enables in-tile progress photo attachment and auto-syncing to dashboard streams
-- ==============================================================================

-- 1. Optional photo_url on nirman_project_tasks for quick caching
ALTER TABLE public.nirman_project_tasks 
ADD COLUMN IF NOT EXISTS photo_url TEXT;

-- 2. Ensure nirman_project_photos has site_id and index on task_id
ALTER TABLE public.nirman_project_photos 
ADD COLUMN IF NOT EXISTS site_id UUID REFERENCES public.nirman_project_sites(id) ON DELETE CASCADE;

CREATE INDEX IF NOT EXISTS idx_nirman_project_photos_task_id 
ON public.nirman_project_photos(task_id);

CREATE INDEX IF NOT EXISTS idx_nirman_project_photos_tag_created 
ON public.nirman_project_photos(tag, created_at DESC);

-- 3. Add comment
COMMENT ON COLUMN public.nirman_project_photos.task_id IS 'Links photo evidence to a specific project checklist task';
