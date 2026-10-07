-- ═══════════════════════════════════════════════════════════════════════════
-- Nirman Enterprises & ConstructOS — Subtasks, Project Linking & Schema Parity
-- Migration: 20260803_nirman_subtasks_and_project_linking.sql
-- ═══════════════════════════════════════════════════════════════════════════

create extension if not exists "pgcrypto";

-- ── 1. nirman_task_subtasks & nirman_project_subtasks ─────────────────────

create table if not exists nirman_task_subtasks (
  id                  uuid primary key default gen_random_uuid(),
  task_id             uuid not null references nirman_project_tasks(id) on delete cascade,
  title               varchar(255) not null,
  is_completed        boolean not null default false,
  completed_at        timestamptz,
  photo_url           text,
  sort_order          integer not null default 0,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now()
);

create index if not exists idx_nirman_task_subtasks_task on nirman_task_subtasks (task_id);
create index if not exists idx_nirman_task_subtasks_order on nirman_task_subtasks (task_id, sort_order);

-- Compatibility alias view for nirman_project_subtasks
create or replace view nirman_project_subtasks as
  select
    id,
    task_id,
    title,
    is_completed,
    completed_at,
    photo_url,
    sort_order,
    created_at,
    updated_at
  from nirman_task_subtasks;

-- ── 2. Project & Vendor linking columns on nirman_materials ───────────────

alter table if exists nirman_materials
  add column if not exists project_id uuid references nirman_projects(id) on delete cascade;

alter table if exists nirman_materials
  add column if not exists primary_vendor_id uuid references nirman_vendors(id) on delete set null;

create index if not exists idx_nirman_materials_project on nirman_materials (project_id);
create index if not exists idx_nirman_materials_vendor on nirman_materials (primary_vendor_id);

-- ── 3. Site Inventory Unique Constraints & Indexes ─────────────────────────

do $$
begin
  if not exists (
    select 1 from pg_constraint where conname = 'uq_site_material'
  ) then
    alter table nirman_site_inventory add constraint uq_site_material unique (site_id, material_id);
  end if;
exception when others then null;
end $$;

-- ── 4. RLS & Permissions ──────────────────────────────────────────────────

alter table if exists nirman_task_subtasks enable row level security;

do $$
begin
  drop policy if exists "allow_anon_all_subtasks" on nirman_task_subtasks;
  create policy "allow_anon_all_subtasks"
    on nirman_task_subtasks for all
    using (true) with check (true);
exception when others then null;
end $$;

-- Enable Realtime publication
do $$
begin
  alter publication supabase_realtime add table nirman_task_subtasks;
exception when others then null;
end $$;
