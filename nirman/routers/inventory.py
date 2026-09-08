import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from nirman.supabase_client import get_supabase

log = logging.getLogger("nirman.inventory")
router = APIRouter(prefix="/api/v1/inventory", tags=["Nirman Inventory"])

_VALID_TXN_TYPES = {"INWARD_PURCHASE", "OUTWARD_DISPATCH", "EMERGENCY_OVERRIDE"}


class StockTransactionOut(BaseModel):
    id: str
    material_id: str
    site_id: Optional[str] = None
    transaction_type: str
    quantity: float
    project_site: Optional[str] = None
    vendor_id: Optional[str] = None
    reason_note: Optional[str] = None
    challan_photo_url: Optional[str] = None
    requires_audit: bool
    created_at: str


class StockTransactionCreate(BaseModel):
    material_id: str
    site_id: Optional[str] = None
    transaction_type: str
    quantity: float = Field(gt=0)
    project_site: Optional[str] = None
    vendor_id: Optional[str] = None
    reason_note: Optional[str] = None
    created_by: Optional[str] = None
    challan_photo_path: Optional[str] = None


@router.post("/transaction", response_model=StockTransactionOut, status_code=status.HTTP_201_CREATED)
async def record_stock_transaction(payload: StockTransactionCreate):
    """Inserts one immutable ledger row. `current_stock` on nirman_materials
    is updated automatically by a DB trigger — this endpoint never writes
    the stock figure itself. `challan_photo_path` is a device-local file
    path (photos are managed locally, not uploaded to Supabase Storage).

    EMERGENCY_OVERRIDE entries (the "Zero-Stock Override Protocol" — physical
    stock exists on site but was never logged as received) are flagged with
    requires_audit=true and require a reason_note, so an admin can review
    every one of them later.
    """
    if payload.transaction_type not in _VALID_TXN_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"transaction_type must be one of {sorted(_VALID_TXN_TYPES)}",
        )

    if payload.transaction_type == "EMERGENCY_OVERRIDE" and not (
        payload.reason_note and payload.reason_note.strip()
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="EMERGENCY_OVERRIDE entries require a reason_note for the audit trail.",
        )

    supabase = get_supabase()

    row = {
        "material_id": payload.material_id,
        "site_id": payload.site_id,
        "transaction_type": payload.transaction_type,
        "quantity": payload.quantity,
        "project_site": payload.project_site,
        "vendor_id": payload.vendor_id or None,
        "reason_note": payload.reason_note,
        "challan_photo_url": payload.challan_photo_path,
        "requires_audit": payload.transaction_type == "EMERGENCY_OVERRIDE",
        "created_by": payload.created_by,
    }

    try:
        inserted = supabase.table("nirman_stock_transactions").insert(row).execute()
    except Exception as exc:
        log.error("Stock transaction insert failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    return inserted.data[0]


@router.get("/transactions", response_model=list[StockTransactionOut])
async def list_transactions(
    material_id: Optional[str] = None,
    site_id: Optional[str] = None,
    audit_only: bool = False,
    limit: int = 100,
):
    supabase = get_supabase()
    query = supabase.table("nirman_stock_transactions").select("*")
    if material_id:
        query = query.eq("material_id", material_id)
    if site_id:
        query = query.eq("site_id", site_id)
    if audit_only:
        query = query.eq("requires_audit", True)
    result = query.order("created_at", desc=True).limit(limit).execute()
    return result.data


@router.get("/kpis")
async def inventory_kpis():
    """Total stock value and low-stock count — both computed from the
    nirman_materials_priced view, never a hardcoded figure."""
    supabase = get_supabase()
    result = supabase.table("nirman_materials_priced").select(
        "stock_value_with_tax, is_low_stock"
    ).execute()
    rows = result.data or []
    total_stock_value = sum(float(r["stock_value_with_tax"] or 0) for r in rows)
    low_stock_count = sum(1 for r in rows if r["is_low_stock"])
    return {
        "total_stock_value_inr": round(total_stock_value, 2),
        "low_stock_items_count": low_stock_count,
        "total_materials_count": len(rows),
    }
