"""
ConstructOS Admin Dashboard API — Nirman Enterprises monitoring endpoints.

Aggregates data from all nirman_* tables to power the ConstructOS Desktop
Admin Command Dashboard. Every figure returned here is computed from live
database rows (nirman_materials_priced, nirman_contractor_running_bills,
nirman_stock_transactions, nirman_vendors) — nothing is hardcoded.
"""

import logging
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from nirman.supabase_client import get_supabase

log = logging.getLogger("nirman.admin")
router = APIRouter(prefix="/api/v1/admin", tags=["Nirman Admin Dashboard"])


# ── Response models ──────────────────────────────────────────────────────────


class DashboardSummary(BaseModel):
    total_inventory_asset_value_inr: float
    total_materials_count: int
    low_stock_items_count: int
    emergency_override_pending_audit_count: int
    pending_contractor_bills_count: int
    pending_contractor_bills_total_inr: float
    active_vendors_count: int
    total_rate_card_entries: int


class EmergencyOverrideOut(BaseModel):
    id: str
    material_id: str
    material_name: Optional[str] = None
    quantity: float
    project_site: Optional[str] = None
    reason_note: Optional[str] = None
    challan_photo_url: Optional[str] = None
    created_by: Optional[str] = None
    created_at: str


class PendingBillOut(BaseModel):
    id: str
    contractor_id: str
    contractor_name: Optional[str] = None
    contractor_trade: Optional[str] = None
    project_site_tag: Optional[str] = None
    work_claimed_description: Optional[str] = None
    claimed_amount: float
    verified_approved_amount: Optional[float] = None
    status: str
    verified_by: Optional[str] = None
    verification_note: Optional[str] = None
    created_at: str


class BillApproveRequest(BaseModel):
    verified_approved_amount: float = Field(ge=0)
    verified_by: str
    verification_note: Optional[str] = None


class BillFlagRequest(BaseModel):
    flag_note: str


class MaterialLedgerOut(BaseModel):
    id: str
    name: str
    sku: str
    category: Optional[str] = None
    icon_key: Optional[str] = None
    base_unit_cost: float
    tax_percentage: float
    unit_of_measurement: str
    current_stock: float
    reorder_threshold: float
    unit_price_with_tax: float
    stock_value_with_tax: float
    is_low_stock: bool


# ── Endpoints ────────────────────────────────────────────────────────────────


@router.get("/dashboard-summary", response_model=DashboardSummary)
async def dashboard_summary():
    """Computes aggregate KPIs for the ConstructOS Admin Command Dashboard.
    Every figure is derived from the live database — never hardcoded."""
    supabase = get_supabase()

    # ── Inventory KPIs (from the DB view that already computes tax-inclusive values)
    materials_result = (
        supabase.table("nirman_materials_priced")
        .select("stock_value_with_tax, is_low_stock")
        .execute()
    )
    materials_rows = materials_result.data or []
    total_asset_value = sum(float(r.get("stock_value_with_tax") or 0) for r in materials_rows)
    low_stock_count = sum(1 for r in materials_rows if r.get("is_low_stock"))

    # ── Emergency override audit queue
    audit_result = (
        supabase.table("nirman_stock_transactions")
        .select("id", count="exact")
        .eq("requires_audit", True)
        .execute()
    )
    audit_pending = audit_result.count if audit_result.count is not None else len(audit_result.data or [])

    # ── Pending contractor bills (SUBMITTED, not yet approved)
    bills_result = (
        supabase.table("nirman_contractor_running_bills")
        .select("claimed_amount")
        .eq("status", "SUBMITTED")
        .execute()
    )
    bills_rows = bills_result.data or []
    pending_bills_total = sum(float(r.get("claimed_amount") or 0) for r in bills_rows)

    # ── Vendors
    vendors_result = (
        supabase.table("nirman_vendors")
        .select("id", count="exact")
        .execute()
    )
    vendors_count = vendors_result.count if vendors_result.count is not None else len(vendors_result.data or [])

    # ── Rate card entries
    rate_cards_result = (
        supabase.table("nirman_vendor_rate_cards")
        .select("id", count="exact")
        .execute()
    )
    rate_cards_count = rate_cards_result.count if rate_cards_result.count is not None else len(rate_cards_result.data or [])

    return DashboardSummary(
        total_inventory_asset_value_inr=round(total_asset_value, 2),
        total_materials_count=len(materials_rows),
        low_stock_items_count=low_stock_count,
        emergency_override_pending_audit_count=audit_pending,
        pending_contractor_bills_count=len(bills_rows),
        pending_contractor_bills_total_inr=round(pending_bills_total, 2),
        active_vendors_count=vendors_count,
        total_rate_card_entries=rate_cards_count,
    )


@router.get("/stock-ledger", response_model=list[MaterialLedgerOut])
async def stock_ledger(category: Optional[str] = None, low_stock_only: bool = False):
    """Real-time stock ledger across all sites — used by the Admin Inventory
    Audit Monitor tab. All prices/taxes are from the nirman_materials_priced
    DB view, never recomputed here."""
    supabase = get_supabase()
    query = supabase.table("nirman_materials_priced").select("*")
    if category:
        query = query.eq("category", category)
    if low_stock_only:
        query = query.eq("is_low_stock", True)
    result = query.order("name").execute()
    return result.data


@router.get("/emergency-overrides", response_model=list[EmergencyOverrideOut])
async def emergency_overrides(limit: int = 50):
    """Returns EMERGENCY_OVERRIDE stock transactions with reason notes
    for the admin audit verification feed. Enriches each row with the
    material name from nirman_materials."""
    supabase = get_supabase()

    txn_result = (
        supabase.table("nirman_stock_transactions")
        .select("*")
        .eq("transaction_type", "EMERGENCY_OVERRIDE")
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )
    txn_rows = txn_result.data or []

    if not txn_rows:
        return []

    # Fetch material names for enrichment
    material_ids = list({r["material_id"] for r in txn_rows})
    mat_result = (
        supabase.table("nirman_materials")
        .select("id, name")
        .in_("id", material_ids)
        .execute()
    )
    mat_names: dict[str, str] = {m["id"]: m["name"] for m in (mat_result.data or [])}

    enriched: list[dict[str, Any]] = []
    for txn in txn_rows:
        enriched.append({
            **txn,
            "material_name": mat_names.get(txn["material_id"]),
        })
    return enriched


@router.get("/pending-bills", response_model=list[PendingBillOut])
async def pending_bills():
    """Returns all SUBMITTED contractor running bills with contractor names
    for the Approval Matrix tab."""
    supabase = get_supabase()

    bills_result = (
        supabase.table("nirman_contractor_running_bills")
        .select("*")
        .eq("status", "SUBMITTED")
        .order("created_at", desc=True)
        .execute()
    )
    bills_rows = bills_result.data or []

    if not bills_rows:
        return []

    # Fetch contractor details for enrichment
    contractor_ids = list({r["contractor_id"] for r in bills_rows})
    con_result = (
        supabase.table("nirman_contractors")
        .select("id, contractor_name, trade_type")
        .in_("id", contractor_ids)
        .execute()
    )
    contractors: dict[str, dict[str, str]] = {
        c["id"]: {"name": c["contractor_name"], "trade": c.get("trade_type", "")}
        for c in (con_result.data or [])
    }

    enriched: list[dict[str, Any]] = []
    for bill in bills_rows:
        con = contractors.get(bill["contractor_id"], {})
        enriched.append({
            **bill,
            "contractor_name": con.get("name"),
            "contractor_trade": con.get("trade"),
        })
    return enriched


@router.post("/bill/{bill_id}/approve", response_model=PendingBillOut)
async def approve_bill(bill_id: str, payload: BillApproveRequest):
    """Admin approves a contractor running bill — transitions status from
    SUBMITTED to AUDITED_APPROVED. The nirman_recalc_contractor_balance
    DB trigger automatically updates the contractor's current_balance_due."""
    supabase = get_supabase()

    existing = (
        supabase.table("nirman_contractor_running_bills")
        .select("*")
        .eq("id", bill_id)
        .limit(1)
        .execute()
    )
    if not existing.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bill not found.")

    updates = {
        "verified_approved_amount": payload.verified_approved_amount,
        "verified_by": payload.verified_by,
        "verification_note": payload.verification_note,
        "status": "AUDITED_APPROVED",
    }

    result = (
        supabase.table("nirman_contractor_running_bills")
        .update(updates)
        .eq("id", bill_id)
        .execute()
    )

    # Enrich with contractor name
    bill = result.data[0]
    con_result = (
        supabase.table("nirman_contractors")
        .select("contractor_name, trade_type")
        .eq("id", bill["contractor_id"])
        .limit(1)
        .execute()
    )
    con = con_result.data[0] if con_result.data else {}
    bill["contractor_name"] = con.get("contractor_name")
    bill["contractor_trade"] = con.get("trade_type")
    return bill


@router.post("/bill/{bill_id}/flag", response_model=PendingBillOut)
async def flag_bill(bill_id: str, payload: BillFlagRequest):
    """Admin flags a bill for re-inspection — keeps status as SUBMITTED
    but records the flag note for the field supervisor to review."""
    supabase = get_supabase()

    existing = (
        supabase.table("nirman_contractor_running_bills")
        .select("*")
        .eq("id", bill_id)
        .limit(1)
        .execute()
    )
    if not existing.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bill not found.")

    updates = {
        "verification_note": f"⚠ FLAGGED FOR RE-INSPECTION: {payload.flag_note}",
        "status": "SUBMITTED",
    }

    result = (
        supabase.table("nirman_contractor_running_bills")
        .update(updates)
        .eq("id", bill_id)
        .execute()
    )

    bill = result.data[0]
    con_result = (
        supabase.table("nirman_contractors")
        .select("contractor_name, trade_type")
        .eq("id", bill["contractor_id"])
        .limit(1)
        .execute()
    )
    con = con_result.data[0] if con_result.data else {}
    bill["contractor_name"] = con.get("contractor_name")
    bill["contractor_trade"] = con.get("trade_type")
    return bill


# ── User & Role Management + Direct Quantity Overrides ───────────────────────


class AssignRoleRequest(BaseModel):
    user_id: str
    role: str


class UpdateStockRequest(BaseModel):
    new_stock: float
    reason: Optional[str] = "Admin direct adjustment via ConstructOS"


@router.get("/users")
async def list_users():
    """Lists all user profiles with assigned roles."""
    supabase = get_supabase()
    try:
        res = (
            supabase.table("nirman_user_profiles")
            .select("user_id, email, full_name, role, company, phone, created_at")
            .order("created_at", desc=True)
            .execute()
        )
        return res.data or []
    except Exception as exc:
        log.warning("Failed to list users from nirman_user_profiles: %s", exc)
        return []


@router.post("/users/assign-role")
async def assign_user_role(payload: AssignRoleRequest):
    """Admin assigns or updates a user's role in the organization."""
    supabase = get_supabase()
    valid_roles = [
        "Admin",
        "Field Supervisor",
        "Site Engineer",
        "Store Keeper",
        "Client",
        "Contractor",
        "Foreman",
    ]
    normalized_role = next(
        (r for r in valid_roles if r.lower() == payload.role.strip().lower()),
        payload.role.strip(),
    )

    try:
        res = (
            supabase.table("nirman_user_profiles")
            .update({"role": normalized_role})
            .eq("user_id", payload.user_id)
            .execute()
        )
        if not res.data:
            supabase.table("nirman_user_profiles").upsert(
                {"user_id": payload.user_id, "role": normalized_role}
            ).execute()
        return {"status": "SUCCESS", "user_id": payload.user_id, "role": normalized_role}
    except Exception as exc:
        log.error("Failed to assign role: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


@router.post("/material/{material_id}/update-stock")
async def update_material_stock(material_id: str, payload: UpdateStockRequest):
    """Admin directly overrides material stock quantity from ConstructOS Desktop."""
    supabase = get_supabase()
    mat_res = (
        supabase.table("nirman_materials")
        .select("id, name, current_stock, unit_of_measurement")
        .eq("id", material_id)
        .limit(1)
        .execute()
    )
    if not mat_res.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found.")

    old_stock = float(mat_res.data[0].get("current_stock") or 0.0)
    delta = payload.new_stock - old_stock

    supabase.table("nirman_materials").update(
        {"current_stock": payload.new_stock}
    ).eq("id", material_id).execute()

    try:
        supabase.table("nirman_stock_transactions").insert(
            {
                "material_id": material_id,
                "transaction_type": "AUDIT_ADJUSTMENT",
                "quantity": delta,
                "reason_note": f"ConstructOS Admin Adjustment: {payload.reason or 'Quantity updated directly'}",
            }
        ).execute()
    except Exception as exc:
        log.warning("Stock audit transaction insertion skipped: %s", exc)

    return {
        "status": "SUCCESS",
        "material_id": material_id,
        "old_stock": old_stock,
        "new_stock": payload.new_stock,
        "delta": delta,
    }
