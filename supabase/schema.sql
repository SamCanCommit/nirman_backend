-- ═══════════════════════════════════════════════════════════════════════════
-- Nirman Enterprises (Powered by ConstructOS) — Supabase Schema
-- 100% dynamic, database-driven. No business values are hardcoded anywhere
-- in the app or API layer — every rate, tax %, unit, and threshold below is
-- a column, never a constant in application code.
-- ═══════════════════════════════════════════════════════════════════════════

create extension if not exists "pgcrypto";

-- ── Enums ─────────────────────────────────────────────────────────────────

do $$ begin
  create type nirman_trade_type as enum (
    'RCC', 'MASONRY', 'PLASTERING', 'PLUMBING', 'ELECTRICAL', 'TILING'
  );
exception when duplicate_object then null; end $$;

do $$ begin
  create type nirman_bill_status as enum (
    'SUBMITTED', 'AUDITED_APPROVED', 'PAID'
  );
exception when duplicate_object then null; end $$;

do $$ begin
  create type nirman_stock_txn_type as enum (
    'INWARD_PURCHASE', 'OUTWARD_DISPATCH', 'EMERGENCY_OVERRIDE'
  );
exception when duplicate_object then null; end $$;

-- ── updated_at trigger helper ────────────────────────────────────────────

create or replace function nirman_set_updated_at()
returns trigger as $$
begin
  new.updated_at = now();
  return new;
end;
$$ language plpgsql;

-- ═══════════════════════════════════════════════════════════════════════════
-- 1. nirman_vendors (created before materials — materials FKs into it)
-- ═══════════════════════════════════════════════════════════════════════════

create table if not exists nirman_vendors (
  id               uuid primary key default gen_random_uuid(),
  vendor_name      varchar(200) not null,
  contact_person   varchar(150),
  phone            varchar(20),
  email            varchar(200),
  tax_id           varchar(30),                       -- GSTIN
  rating           integer check (rating between 1 and 5),
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now()
);

create trigger trg_nirman_vendors_updated_at
  before update on nirman_vendors
  for each row execute function nirman_set_updated_at();

create index if not exists idx_nirman_vendors_name on nirman_vendors (vendor_name);

-- ═══════════════════════════════════════════════════════════════════════════
-- 2. nirman_materials
-- ═══════════════════════════════════════════════════════════════════════════

create table if not exists nirman_materials (
  id                  uuid primary key default gen_random_uuid(),
  name                varchar(200) not null,
  sku                 varchar(60) not null unique,
  category            varchar(100),
  icon_key            varchar(60),
  photo_url           text,                             -- Supabase Storage public URL
  base_unit_cost      numeric(14, 2) not null default 0 check (base_unit_cost >= 0),
  tax_percentage      numeric(5, 2) not null default 0 check (tax_percentage >= 0),
  unit_of_measurement varchar(30) not null,              -- Bags, Tons, Sq Ft, Boxes, ...
  current_stock       numeric(14, 3) not null default 0 check (current_stock >= 0),
  reorder_threshold   numeric(14, 3) not null default 0 check (reorder_threshold >= 0),
  primary_vendor_id   uuid references nirman_vendors(id) on delete set null,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now()
);

create trigger trg_nirman_materials_updated_at
  before update on nirman_materials
  for each row execute function nirman_set_updated_at();

create index if not exists idx_nirman_materials_category on nirman_materials (category);
create index if not exists idx_nirman_materials_vendor on nirman_materials (primary_vendor_id);
create index if not exists idx_nirman_materials_low_stock
  on nirman_materials (current_stock, reorder_threshold);

-- ═══════════════════════════════════════════════════════════════════════════
-- 3. nirman_vendor_rate_cards (per-vendor negotiated price per material)
-- ═══════════════════════════════════════════════════════════════════════════

create table if not exists nirman_vendor_rate_cards (
  id                       uuid primary key default gen_random_uuid(),
  vendor_id                uuid not null references nirman_vendors(id) on delete cascade,
  material_id              uuid not null references nirman_materials(id) on delete cascade,
  negotiated_unit_price    numeric(14, 2) not null check (negotiated_unit_price >= 0),
  tax_override_percentage  numeric(5, 2),               -- null = use material's tax_percentage
  created_at               timestamptz not null default now(),
  updated_at               timestamptz not null default now(),
  unique (vendor_id, material_id)
);

create trigger trg_nirman_rate_cards_updated_at
  before update on nirman_vendor_rate_cards
  for each row execute function nirman_set_updated_at();

create index if not exists idx_nirman_rate_cards_vendor on nirman_vendor_rate_cards (vendor_id);
create index if not exists idx_nirman_rate_cards_material on nirman_vendor_rate_cards (material_id);

-- ═══════════════════════════════════════════════════════════════════════════
-- 4. nirman_contractors
-- ═══════════════════════════════════════════════════════════════════════════

create table if not exists nirman_contractors (
  id                    uuid primary key default gen_random_uuid(),
  contractor_name       varchar(200) not null,
  trade_type            nirman_trade_type not null,
  contact_person        varchar(150),
  phone                 varchar(20),
  rate_per_unit         numeric(14, 2) not null default 0 check (rate_per_unit >= 0),
  rate_unit_label       varchar(40) not null default 'Sq Ft',   -- e.g. "Sq Ft", "Day"
  active_site_tag       varchar(120),
  current_balance_due   numeric(14, 2) not null default 0,
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now()
);

create trigger trg_nirman_contractors_updated_at
  before update on nirman_contractors
  for each row execute function nirman_set_updated_at();

create index if not exists idx_nirman_contractors_trade on nirman_contractors (trade_type);

-- ═══════════════════════════════════════════════════════════════════════════
-- 5. nirman_contractor_running_bills
-- ═══════════════════════════════════════════════════════════════════════════

create table if not exists nirman_contractor_running_bills (
  id                       uuid primary key default gen_random_uuid(),
  contractor_id            uuid not null references nirman_contractors(id) on delete cascade,
  project_site_tag         varchar(120),
  work_claimed_description text,
  claimed_amount           numeric(14, 2) not null check (claimed_amount >= 0),
  verified_approved_amount numeric(14, 2) check (verified_approved_amount >= 0),
  status                   nirman_bill_status not null default 'SUBMITTED',
  verified_by              varchar(150),
  verification_note        text,
  created_at               timestamptz not null default now(),
  updated_at               timestamptz not null default now()
);

create trigger trg_nirman_running_bills_updated_at
  before update on nirman_contractor_running_bills
  for each row execute function nirman_set_updated_at();

create index if not exists idx_nirman_running_bills_contractor
  on nirman_contractor_running_bills (contractor_id);
create index if not exists idx_nirman_running_bills_status
  on nirman_contractor_running_bills (status);

-- Keep nirman_contractors.current_balance_due in sync whenever a bill is
-- approved or paid, instead of trusting the client to compute/send it.
create or replace function nirman_recalc_contractor_balance()
returns trigger as $$
declare
  v_contractor_id uuid := coalesce(new.contractor_id, old.contractor_id);
begin
  update nirman_contractors c
  set current_balance_due = coalesce((
    select sum(b.verified_approved_amount)
    from nirman_contractor_running_bills b
    where b.contractor_id = v_contractor_id
      and b.status = 'AUDITED_APPROVED'
  ), 0)
  where c.id = v_contractor_id;
  return null;
end;
$$ language plpgsql;

create trigger trg_nirman_running_bills_balance
  after insert or update or delete on nirman_contractor_running_bills
  for each row execute function nirman_recalc_contractor_balance();

-- ═══════════════════════════════════════════════════════════════════════════
-- 6. nirman_stock_transactions
-- ═══════════════════════════════════════════════════════════════════════════

create table if not exists nirman_stock_transactions (
  id                uuid primary key default gen_random_uuid(),
  material_id       uuid not null references nirman_materials(id) on delete cascade,
  transaction_type  nirman_stock_txn_type not null,
  quantity          numeric(14, 3) not null check (quantity > 0),
  project_site      varchar(120),
  vendor_id         uuid references nirman_vendors(id) on delete set null,
  reason_note       text,
  challan_photo_url text,
  requires_audit    boolean not null default false,      -- true for EMERGENCY_OVERRIDE
  created_by        varchar(150),
  created_at        timestamptz not null default now()
);

create index if not exists idx_nirman_stock_txn_material on nirman_stock_transactions (material_id);
create index if not exists idx_nirman_stock_txn_type on nirman_stock_transactions (transaction_type);
create index if not exists idx_nirman_stock_txn_audit
  on nirman_stock_transactions (requires_audit) where requires_audit = true;

-- Every transaction adjusts nirman_materials.current_stock automatically —
-- the app/API only ever inserts a transaction row, it never writes
-- current_stock directly, so stock can't drift out of sync with its ledger.
create or replace function nirman_apply_stock_transaction()
returns trigger as $$
begin
  if new.transaction_type = 'INWARD_PURCHASE' then
    update nirman_materials
      set current_stock = current_stock + new.quantity
      where id = new.material_id;
  elsif new.transaction_type in ('OUTWARD_DISPATCH', 'EMERGENCY_OVERRIDE') then
    update nirman_materials
      set current_stock = greatest(0, current_stock - new.quantity)
      where id = new.material_id;
  end if;
  return new;
end;
$$ language plpgsql;

create trigger trg_nirman_stock_txn_apply
  after insert on nirman_stock_transactions
  for each row execute function nirman_apply_stock_transaction();

-- ═══════════════════════════════════════════════════════════════════════════
-- Convenience views — keep tax/total math in one place (the DB), not
-- duplicated across FastAPI and Flutter.
-- ═══════════════════════════════════════════════════════════════════════════

create or replace view nirman_materials_priced as
select
  m.*,
  round(m.base_unit_cost * (1 + m.tax_percentage / 100.0), 2) as unit_price_with_tax,
  round(m.current_stock * m.base_unit_cost * (1 + m.tax_percentage / 100.0), 2) as stock_value_with_tax,
  (m.current_stock <= m.reorder_threshold) as is_low_stock
from nirman_materials m;

create or replace view nirman_vendor_rate_cards_priced as
select
  rc.*,
  m.name as material_name,
  m.unit_of_measurement,
  coalesce(rc.tax_override_percentage, m.tax_percentage) as effective_tax_percentage,
  round(
    rc.negotiated_unit_price
      * (1 + coalesce(rc.tax_override_percentage, m.tax_percentage) / 100.0),
    2
  ) as unit_price_with_tax
from nirman_vendor_rate_cards rc
join nirman_materials m on m.id = rc.material_id;

-- ═══════════════════════════════════════════════════════════════════════════
-- Row Level Security — enabled with an authenticated-access policy.
-- Tighten per-role policies at the application/organization level as needed;
-- this baseline just ensures RLS is not left off entirely.
-- ═══════════════════════════════════════════════════════════════════════════

alter table nirman_vendors enable row level security;
alter table nirman_materials enable row level security;
alter table nirman_vendor_rate_cards enable row level security;
alter table nirman_contractors enable row level security;
alter table nirman_contractor_running_bills enable row level security;
alter table nirman_stock_transactions enable row level security;

do $$
declare
  t text;
begin
  foreach t in array array[
    'nirman_vendors', 'nirman_materials', 'nirman_vendor_rate_cards',
    'nirman_contractors', 'nirman_contractor_running_bills', 'nirman_stock_transactions'
  ]
  loop
    execute format(
      'create policy %I on %I for all to authenticated using (true) with check (true);',
      t || '_authenticated_all', t
    );
  end loop;
exception when duplicate_object then null;
end $$;

-- ═══════════════════════════════════════════════════════════════════════════
-- Supabase Storage buckets used by the app (idempotent).
-- ═══════════════════════════════════════════════════════════════════════════

insert into storage.buckets (id, name, public)
values ('nirman-material-photos', 'nirman-material-photos', true)
on conflict (id) do nothing;

insert into storage.buckets (id, name, public)
values ('nirman-challan-photos', 'nirman-challan-photos', true)
on conflict (id) do nothing;

-- ═══════════════════════════════════════════════════════════════════════════
-- 7. nirman_task_subtasks & Project Scoping Parity
-- ═══════════════════════════════════════════════════════════════════════════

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

alter table if exists nirman_materials
  add column if not exists project_id uuid references nirman_projects(id) on delete cascade;

alter table if exists nirman_materials
  add column if not exists primary_vendor_id uuid references nirman_vendors(id) on delete set null;

alter table if exists nirman_task_subtasks enable row level security;
do $$ begin
  create policy "allow_anon_all_subtasks" on nirman_task_subtasks for all using (true) with check (true);
exception when others then null; end $$;

