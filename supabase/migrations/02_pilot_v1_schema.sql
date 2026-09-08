-- ═══════════════════════════════════════════════════════════════════════════
-- Nirman Enterprises + ConstructOS — Pilot v1 Schema Extension
-- migrations/02_pilot_v1_schema.sql
--
-- Adds: nirman_projects, nirman_project_tasks, nirman_project_photos,
--        updates nirman_materials (column aliases), nirman_stock_transactions
--        with all the new columns from the v1 spec.
-- Also: nirman_project_metrics view, project-daily-logs storage bucket,
--        Supabase Realtime publication for all nirman_* tables.
-- ═══════════════════════════════════════════════════════════════════════════

create extension if not exists "pgcrypto";

-- ── updated_at trigger helper (idempotent) ──────────────────────────────
create or replace function nirman_set_updated_at()
returns trigger as $$
begin
  new.updated_at = now();
  return new;
end;
$$ language plpgsql;

-- ═══════════════════════════════════════════════════════════════════════════
-- 0. nirman_user_profiles — Field user profiles linked to auth.users
-- ═══════════════════════════════════════════════════════════════════════════

create table if not exists nirman_user_profiles (
  user_id    uuid primary key references auth.users(id) on delete cascade,
  email      text not null default '',
  full_name  text not null default '',
  role       text not null default 'Field Supervisor',
    -- Field Supervisor | Site Engineer | Store Keeper | Foreman | Admin
  company    text not null default '',
  phone      text not null default '',
  avatar_url text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create or replace trigger trg_nirman_user_profiles_updated_at
  before update on nirman_user_profiles
  for each row execute function nirman_set_updated_at();

alter table nirman_user_profiles enable row level security;

-- Each user can read/write only their own profile
drop policy if exists "nirman_profile_select_own" on nirman_user_profiles;
create policy "nirman_profile_select_own"
  on nirman_user_profiles for select
  using (auth.uid() = user_id);

drop policy if exists "nirman_profile_insert_own" on nirman_user_profiles;
create policy "nirman_profile_insert_own"
  on nirman_user_profiles for insert
  with check (auth.uid() = user_id);

drop policy if exists "nirman_profile_update_own" on nirman_user_profiles;
create policy "nirman_profile_update_own"
  on nirman_user_profiles for update
  using (auth.uid() = user_id);



create table if not exists nirman_projects (
  id                 uuid primary key default gen_random_uuid(),
  project_name       varchar(255) not null,
  site_location      varchar(255) not null,
  total_area_sqft    numeric(12, 2) not null default 0,
  estimated_budget   numeric(14, 2) not null default 0.00,
  status             varchar(50)  not null default 'ACTIVE',  -- ACTIVE | ON_HOLD | COMPLETED
  created_at         timestamptz  not null default now(),
  updated_at         timestamptz  not null default now()
);

create index if not exists idx_nirman_projects_status on nirman_projects (status);

create or replace trigger trg_nirman_projects_updated_at
  before update on nirman_projects
  for each row execute function nirman_set_updated_at();

-- ── Row-Level Security ──────────────────────────────────────────────────
alter table nirman_projects enable row level security;

drop policy if exists "nirman_projects_select_all" on nirman_projects;
create policy "nirman_projects_select_all"
  on nirman_projects for select using (true);

drop policy if exists "nirman_projects_insert_auth" on nirman_projects;
create policy "nirman_projects_insert_auth"
  on nirman_projects for insert with check (auth.role() = 'authenticated');

drop policy if exists "nirman_projects_update_auth" on nirman_projects;
create policy "nirman_projects_update_auth"
  on nirman_projects for update using (auth.role() = 'authenticated');

drop policy if exists "nirman_projects_delete_auth" on nirman_projects;
create policy "nirman_projects_delete_auth"
  on nirman_projects for delete using (auth.role() = 'authenticated');


-- ═══════════════════════════════════════════════════════════════════════════
-- 2. nirman_project_tasks — Dynamic checklists & work packages
-- ═══════════════════════════════════════════════════════════════════════════

create table if not exists nirman_project_tasks (
  id                    uuid primary key default gen_random_uuid(),
  project_id            uuid not null references nirman_projects(id) on delete cascade,
  title                 varchar(255) not null,
  category              varchar(100) not null default 'General',
    -- RCC | Masonry | Finishing | Plumbing | Electrical | General
  is_completed          boolean not null default false,
  completed_at          timestamptz,
  completed_by_user_id  uuid,
  created_at            timestamptz not null default now()
);

create index if not exists idx_nirman_tasks_project   on nirman_project_tasks (project_id);
create index if not exists idx_nirman_tasks_completed on nirman_project_tasks (is_completed);

alter table nirman_project_tasks enable row level security;

drop policy if exists "nirman_tasks_select_all" on nirman_project_tasks;
create policy "nirman_tasks_select_all"
  on nirman_project_tasks for select using (true);

drop policy if exists "nirman_tasks_insert_auth" on nirman_project_tasks;
create policy "nirman_tasks_insert_auth"
  on nirman_project_tasks for insert with check (auth.role() = 'authenticated');

drop policy if exists "nirman_tasks_update_auth" on nirman_project_tasks;
create policy "nirman_tasks_update_auth"
  on nirman_project_tasks for update using (auth.role() = 'authenticated');

drop policy if exists "nirman_tasks_delete_auth" on nirman_project_tasks;
create policy "nirman_tasks_delete_auth"
  on nirman_project_tasks for delete using (auth.role() = 'authenticated');


-- ═══════════════════════════════════════════════════════════════════════════
-- 3. nirman_project_photos — Daily site photo logs & progress stream
-- ═══════════════════════════════════════════════════════════════════════════

create table if not exists nirman_project_photos (
  id            uuid primary key default gen_random_uuid(),
  project_id    uuid not null references nirman_projects(id) on delete cascade,
  task_id       uuid references nirman_project_tasks(id) on delete set null,
  photo_url     text not null,              -- Supabase Storage public URL
  caption       text,
  tag           varchar(100) not null default 'DAILY_PROGRESS',
    -- DAILY_PROGRESS | RCC | MASONRY | FINISHING | PLUMBING | ELECTRICAL
  uploaded_by   uuid,
  created_at    timestamptz not null default now()
);

create index if not exists idx_nirman_photos_project on nirman_project_photos (project_id);
create index if not exists idx_nirman_photos_created on nirman_project_photos (created_at desc);

alter table nirman_project_photos enable row level security;

drop policy if exists "nirman_photos_select_all" on nirman_project_photos;
create policy "nirman_photos_select_all"
  on nirman_project_photos for select using (true);

drop policy if exists "nirman_photos_insert_auth" on nirman_project_photos;
create policy "nirman_photos_insert_auth"
  on nirman_project_photos for insert with check (auth.role() = 'authenticated');

drop policy if exists "nirman_photos_update_auth" on nirman_project_photos;
create policy "nirman_photos_update_auth"
  on nirman_project_photos for update using (auth.role() = 'authenticated');

drop policy if exists "nirman_photos_delete_auth" on nirman_project_photos;
create policy "nirman_photos_delete_auth"
  on nirman_project_photos for delete using (auth.role() = 'authenticated');


-- ═══════════════════════════════════════════════════════════════════════════
-- 4. nirman_stock_transactions — Add project_id + new cost columns
--    (The base table was created in 20260802 migration with nirman_stock_txn_type.
--     Here we add missing columns for pilot v1.)
-- ═══════════════════════════════════════════════════════════════════════════

-- Add project_id FK if it doesn't exist
do $$ begin
  alter table nirman_stock_transactions
    add column project_id uuid references nirman_projects(id) on delete set null;
exception when duplicate_column then null; end $$;

-- Add cost columns tracked at transaction time for audit immutability
do $$ begin
  alter table nirman_stock_transactions
    add column unit_cost_at_transaction     numeric(12, 2) not null default 0;
exception when duplicate_column then null; end $$;

do $$ begin
  alter table nirman_stock_transactions
    add column tax_pct_at_transaction       numeric(5, 2) not null default 0;
exception when duplicate_column then null; end $$;

-- quantity column rename: old migrations use 'quantity', spec uses 'quantity_delta'
-- Add quantity_delta as alias if not present (keep quantity for backwards compat)
do $$ begin
  alter table nirman_stock_transactions
    add column quantity_delta numeric(12, 2) generated always as (quantity) stored;
exception when duplicate_column then null; end $$;

create index if not exists idx_nirman_stx_project  on nirman_stock_transactions (project_id);
create index if not exists idx_nirman_stx_material on nirman_stock_transactions (material_id);
create index if not exists idx_nirman_stx_type     on nirman_stock_transactions (transaction_type);


-- ═══════════════════════════════════════════════════════════════════════════
-- 5. nirman_project_metrics — Live Supabase view
--    Aggregates task completion and material consumption per project.
-- ═══════════════════════════════════════════════════════════════════════════

create or replace view nirman_project_metrics as
select
  p.id                                                                   as project_id,
  p.project_name,
  p.site_location,
  p.total_area_sqft,
  p.estimated_budget,
  p.status,
  p.created_at,
  -- Task completion
  count(t.id)                                                            as total_tasks,
  count(t.id) filter (where t.is_completed)                             as completed_tasks,
  case
    when count(t.id) = 0 then 0
    else round(
      (count(t.id) filter (where t.is_completed))::numeric / count(t.id) * 100,
      1
    )
  end                                                                    as completion_pct,
  -- Material spend: sum of outward dispatches at logged cost
  coalesce((
    select sum(abs(st.quantity) * st.unit_cost_at_transaction)
    from   nirman_stock_transactions st
    where  st.project_id = p.id
      and  st.transaction_type in ('OUTWARD_DISPATCH', 'EMERGENCY_OVERRIDE')
  ), 0)                                                                  as material_spend,
  -- Photo count
  (select count(*) from nirman_project_photos ph where ph.project_id = p.id)
                                                                         as photo_count
from nirman_projects p
left join nirman_project_tasks t on t.project_id = p.id
group by p.id;


-- ═══════════════════════════════════════════════════════════════════════════
-- 6. nirman_overall_kpis — Single-row aggregate for executive dashboard
-- ═══════════════════════════════════════════════════════════════════════════

create or replace view nirman_overall_kpis as
select
  -- Inventory valuation: Σ(stock × base_cost × (1 + tax/100))
  coalesce(sum(m.current_stock * m.base_unit_cost * (1 + m.tax_percentage / 100.0)), 0)
    as inventory_valuation_inr,
  -- Low stock count
  count(*) filter (where m.current_stock <= m.reorder_threshold)
    as low_stock_count,
  count(*)
    as total_materials
from nirman_materials m;


-- ═══════════════════════════════════════════════════════════════════════════
-- 7. Supabase Realtime — Enable for all nirman_* tables
-- ═══════════════════════════════════════════════════════════════════════════

do $$
declare
  t text;
begin
  foreach t in array array[
    'nirman_projects',
    'nirman_project_tasks',
    'nirman_project_photos',
    'nirman_materials',
    'nirman_stock_transactions',
    'nirman_vendors',
    'nirman_contractors'
  ] loop
    begin
      execute format(
        'alter publication supabase_realtime add table %I', t
      );
    exception when others then null; end;
  end loop;
end $$;


-- ═══════════════════════════════════════════════════════════════════════════
-- 8. Storage bucket: project-daily-logs
--    Run via Supabase Dashboard > Storage or service-role client.
--    SQL below creates the bucket config — the actual bucket must also be
--    created via the Dashboard or Admin API (INSERT into storage.buckets).
-- ═══════════════════════════════════════════════════════════════════════════

-- Only runs if the storage schema exists (Supabase hosted projects)
do $$ begin
  insert into storage.buckets (id, name, public)
  values ('project-daily-logs', 'project-daily-logs', true)
  on conflict (id) do nothing;
exception when undefined_table then null; end $$;

-- Storage RLS policies
do $$ begin
  -- Public read
  create policy "project_photos_public_read"
    on storage.objects for select
    using (bucket_id = 'project-daily-logs');
exception when others then null; end $$;

do $$ begin
  -- Authenticated upload
  create policy "project_photos_auth_upload"
    on storage.objects for insert
    with check (
      bucket_id = 'project-daily-logs'
      and auth.role() = 'authenticated'
    );
exception when others then null; end $$;

do $$ begin
  create policy "project_photos_auth_delete"
    on storage.objects for delete
    using (
      bucket_id = 'project-daily-logs'
      and auth.role() = 'authenticated'
    );
exception when others then null; end $$;
