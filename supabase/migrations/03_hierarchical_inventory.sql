-- ═══════════════════════════════════════════════════════════════════════════
-- ConstructOS & Nirman Enterprises — Multi-Project / Multi-Site Inventory
-- migrations/03_hierarchical_inventory.sql
--
-- Hierarchy:
--   nirman_projects
--      └── nirman_project_sites
--             ├── nirman_site_inventory (scoped stock balances)
--             ├── nirman_stock_transactions (scoped ledger entries)
--             └── nirman_project_tasks (scoped site milestones)
--
-- Features:
--   • Cascading foreign keys (ON DELETE CASCADE) to prevent orphaned rows
--   • Automatic ledger-to-stock trigger (INWARD/OUTWARD/OVERRIDE)
--   • Realtime publication & full RLS policies
-- ═══════════════════════════════════════════════════════════════════════════

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ── 1. Projects Master ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nirman_projects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_name VARCHAR(255) NOT NULL,
    client_name VARCHAR(255),
    description TEXT,
    site_location VARCHAR(255),
    total_area_sqft NUMERIC(12, 2) DEFAULT 0.00,
    estimated_budget NUMERIC(14, 2) DEFAULT 0.00,
    status VARCHAR(50) DEFAULT 'ACTIVE',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

-- Ensure optional columns exist if table was already created
ALTER TABLE nirman_projects ADD COLUMN IF NOT EXISTS client_name VARCHAR(255);
ALTER TABLE nirman_projects ADD COLUMN IF NOT EXISTS description TEXT;

-- ── 2. Project Sites / Sub-Locations ────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nirman_project_sites (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES nirman_projects(id) ON DELETE CASCADE,
    site_name VARCHAR(255) NOT NULL,
    site_location VARCHAR(255),
    site_supervisor_id UUID,
    status VARCHAR(50) DEFAULT 'ACTIVE', -- ACTIVE, COMPLETED, ON_HOLD
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_project_sites_project_id ON nirman_project_sites(project_id);
CREATE INDEX IF NOT EXISTS idx_project_sites_status ON nirman_project_sites(status);

-- ── 3. Dynamic Materials Master (Global / Project Catalog) ──────────────────
CREATE TABLE IF NOT EXISTS nirman_materials (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID REFERENCES nirman_projects(id) ON DELETE CASCADE,
    sku VARCHAR(100) NOT NULL,
    name VARCHAR(255) NOT NULL,
    category VARCHAR(100) NOT NULL,
    base_unit_cost NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    tax_percentage NUMERIC(5, 2) NOT NULL DEFAULT 18.00,
    unit_of_measurement VARCHAR(50) NOT NULL,
    current_stock NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    reorder_threshold NUMERIC(12, 2) NOT NULL DEFAULT 10.00,
    icon_key VARCHAR(50),
    photo_url TEXT,
    primary_vendor_id UUID,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

ALTER TABLE nirman_materials ADD COLUMN IF NOT EXISTS project_id UUID REFERENCES nirman_projects(id) ON DELETE CASCADE;

-- ── 4. Site-Specific Inventory Balances ─────────────────────────────────────
CREATE TABLE IF NOT EXISTS nirman_site_inventory (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id UUID NOT NULL REFERENCES nirman_project_sites(id) ON DELETE CASCADE,
    material_id UUID NOT NULL REFERENCES nirman_materials(id) ON DELETE CASCADE,
    current_stock NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    last_updated_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL,
    CONSTRAINT uq_site_material UNIQUE(site_id, material_id)
);

CREATE INDEX IF NOT EXISTS idx_site_inventory_site_id ON nirman_site_inventory(site_id);
CREATE INDEX IF NOT EXISTS idx_site_inventory_material_id ON nirman_site_inventory(material_id);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'uq_site_material'
    ) THEN
        ALTER TABLE nirman_site_inventory ADD CONSTRAINT uq_site_material UNIQUE(site_id, material_id);
    END IF;
END $$;

-- ── 5. Site-Scoped Transactions ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS nirman_stock_transactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id UUID REFERENCES nirman_project_sites(id) ON DELETE CASCADE,
    material_id UUID NOT NULL REFERENCES nirman_materials(id) ON DELETE CASCADE,
    transaction_type VARCHAR(50) NOT NULL, -- INWARD_PURCHASE, OUTWARD_DISPATCH, EMERGENCY_OVERRIDE
    quantity_delta NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    unit_cost_at_transaction NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    tax_percentage_at_transaction NUMERIC(5, 2) NOT NULL DEFAULT 18.00,
    reason_note TEXT,
    logged_by UUID,
    requires_audit BOOLEAN DEFAULT FALSE,
    project_site VARCHAR(255),
    challan_photo_url TEXT,
    vendor_id UUID,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

ALTER TABLE nirman_stock_transactions ADD COLUMN IF NOT EXISTS site_id UUID REFERENCES nirman_project_sites(id) ON DELETE CASCADE;
ALTER TABLE nirman_stock_transactions ADD COLUMN IF NOT EXISTS quantity_delta NUMERIC(12, 2) DEFAULT 0.00;
ALTER TABLE nirman_stock_transactions ADD COLUMN IF NOT EXISTS unit_cost_at_transaction NUMERIC(12, 2) DEFAULT 0.00;
ALTER TABLE nirman_stock_transactions ADD COLUMN IF NOT EXISTS tax_percentage_at_transaction NUMERIC(5, 2) DEFAULT 18.00;

CREATE INDEX IF NOT EXISTS idx_stock_txns_site_id ON nirman_stock_transactions(site_id);
CREATE INDEX IF NOT EXISTS idx_stock_txns_material_id ON nirman_stock_transactions(material_id);

-- ── 6. Site-Specific Tasks & Milestones ─────────────────────────────────────
CREATE TABLE IF NOT EXISTS nirman_project_tasks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id UUID REFERENCES nirman_project_sites(id) ON DELETE CASCADE,
    project_id UUID REFERENCES nirman_projects(id) ON DELETE CASCADE,
    title VARCHAR(255) NOT NULL,
    category VARCHAR(100) NOT NULL DEFAULT 'General',
    is_completed BOOLEAN NOT NULL DEFAULT FALSE,
    status VARCHAR(50) NOT NULL DEFAULT 'PENDING',
    due_date DATE,
    assigned_to VARCHAR(255),
    notes TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

ALTER TABLE nirman_project_tasks ADD COLUMN IF NOT EXISTS site_id UUID REFERENCES nirman_project_sites(id) ON DELETE CASCADE;
CREATE INDEX IF NOT EXISTS idx_project_tasks_site_id ON nirman_project_tasks(site_id);

-- ── 7. Trigger: Update Site Stock on Transaction ────────────────────────────
CREATE OR REPLACE FUNCTION trg_sync_site_inventory_stock()
RETURNS TRIGGER AS $$
DECLARE
    v_delta NUMERIC(12, 2);
    v_cost NUMERIC(12, 2);
    v_tax NUMERIC(5, 2);
BEGIN
    -- Determine delta sign based on transaction type
    IF NEW.transaction_type = 'INWARD_PURCHASE' THEN
        v_delta := ABS(COALESCE(NEW.quantity_delta, NEW.quantity, 0));
    ELSIF NEW.transaction_type = 'OUTWARD_DISPATCH' THEN
        v_delta := -ABS(COALESCE(NEW.quantity_delta, NEW.quantity, 0));
    ELSIF NEW.transaction_type = 'EMERGENCY_OVERRIDE' THEN
        v_delta := COALESCE(NEW.quantity_delta, NEW.quantity, 0);
    ELSE
        v_delta := COALESCE(NEW.quantity_delta, NEW.quantity, 0);
    END IF;

    -- Pull material rates if not supplied
    IF COALESCE(NEW.unit_cost_at_transaction, 0) = 0 THEN
        SELECT base_unit_cost, tax_percentage INTO v_cost, v_tax
        FROM nirman_materials WHERE id = NEW.material_id;
        NEW.unit_cost_at_transaction := COALESCE(v_cost, 0);
        NEW.tax_percentage_at_transaction := COALESCE(v_tax, 18.00);
    END IF;

    -- Only maintain site balance if site_id is present
    IF NEW.site_id IS NOT NULL THEN
        INSERT INTO nirman_site_inventory (site_id, material_id, current_stock, last_updated_at)
        VALUES (NEW.site_id, NEW.material_id, GREATEST(0, v_delta), now())
        ON CONFLICT (site_id, material_id)
        DO UPDATE SET
            current_stock = GREATEST(0, nirman_site_inventory.current_stock + v_delta),
            last_updated_at = now();
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_stock_txns_sync_site_inventory ON nirman_stock_transactions;
CREATE TRIGGER trg_stock_txns_sync_site_inventory
    BEFORE INSERT ON nirman_stock_transactions
    FOR EACH ROW EXECUTE FUNCTION trg_sync_site_inventory_stock();

-- ── 8. Priced Site Inventory View ───────────────────────────────────────────
CREATE OR REPLACE VIEW nirman_site_inventory_priced AS
SELECT
    si.id AS inventory_id,
    si.site_id,
    ps.site_name,
    ps.project_id,
    np.project_name,
    m.id AS material_id,
    m.sku,
    m.name AS material_name,
    m.category,
    m.unit_of_measurement,
    m.base_unit_cost,
    m.tax_percentage,
    ROUND((m.base_unit_cost * (1 + m.tax_percentage / 100.0)), 2) AS effective_landing_cost,
    si.current_stock,
    m.reorder_threshold,
    ROUND((si.current_stock * m.base_unit_cost * (1 + m.tax_percentage / 100.0)), 2) AS total_inventory_value,
    (si.current_stock <= m.reorder_threshold) AS is_low_stock,
    si.last_updated_at
FROM nirman_site_inventory si
JOIN nirman_materials m ON m.id = si.material_id
JOIN nirman_project_sites ps ON ps.id = si.site_id
JOIN nirman_projects np ON np.id = ps.project_id;

-- ── 9. Row-Level Security ───────────────────────────────────────────────────
ALTER TABLE nirman_projects ENABLE ROW LEVEL SECURITY;
ALTER TABLE nirman_project_sites ENABLE ROW LEVEL SECURITY;
ALTER TABLE nirman_materials ENABLE ROW LEVEL SECURITY;
ALTER TABLE nirman_site_inventory ENABLE ROW LEVEL SECURITY;
ALTER TABLE nirman_stock_transactions ENABLE ROW LEVEL SECURITY;
ALTER TABLE nirman_project_tasks ENABLE ROW LEVEL SECURITY;

-- Allow unrestricted access for authenticated / service operations (matching current app RLS)
DROP POLICY IF EXISTS "nirman_projects_all" ON nirman_projects;
CREATE POLICY "nirman_projects_all" ON nirman_projects FOR ALL USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "nirman_project_sites_all" ON nirman_project_sites;
CREATE POLICY "nirman_project_sites_all" ON nirman_project_sites FOR ALL USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "nirman_materials_all" ON nirman_materials;
CREATE POLICY "nirman_materials_all" ON nirman_materials FOR ALL USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "nirman_site_inventory_all" ON nirman_site_inventory;
CREATE POLICY "nirman_site_inventory_all" ON nirman_site_inventory FOR ALL USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "nirman_stock_transactions_all" ON nirman_stock_transactions;
CREATE POLICY "nirman_stock_transactions_all" ON nirman_stock_transactions FOR ALL USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "nirman_project_tasks_all" ON nirman_project_tasks;
CREATE POLICY "nirman_project_tasks_all" ON nirman_project_tasks FOR ALL USING (true) WITH CHECK (true);

-- ── 10. Enable Supabase Realtime Publication (Idempotent) ───────────────────
DO $$
DECLARE
    tbl TEXT;
    tbls TEXT[] := ARRAY[
        'nirman_projects',
        'nirman_project_sites',
        'nirman_materials',
        'nirman_site_inventory',
        'nirman_stock_transactions',
        'nirman_project_tasks'
    ];
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_publication WHERE pubname = 'supabase_realtime') THEN
        CREATE PUBLICATION supabase_realtime;
    END IF;

    FOREACH tbl IN ARRAY tbls LOOP
        IF NOT EXISTS (
            SELECT 1
            FROM pg_publication_tables
            WHERE pubname = 'supabase_realtime'
              AND schemaname = 'public'
              AND tablename = tbl
        ) THEN
            EXECUTE format('ALTER PUBLICATION supabase_realtime ADD TABLE public.%I;', tbl);
        END IF;
    END LOOP;
END $$;
