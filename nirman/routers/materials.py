import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from nirman.supabase_client import get_supabase

log = logging.getLogger("nirman.materials")
router = APIRouter(prefix="/api/v1/materials", tags=["Nirman Materials"])


class MaterialOut(BaseModel):
    id: str
    name: str
    sku: str
    category: Optional[str] = None
    icon_key: Optional[str] = None
    photo_url: Optional[str] = None
    base_unit_cost: float
    tax_percentage: float
    unit_of_measurement: str
    current_stock: float
    reorder_threshold: float
    primary_vendor_id: Optional[str] = None
    unit_price_with_tax: float
    stock_value_with_tax: float
    is_low_stock: bool


@router.get("/list", response_model=list[MaterialOut])
async def list_materials(category: Optional[str] = None, low_stock_only: bool = False):
    """Every price/tax figure here is computed by the `nirman_materials_priced`
    DB view (see supabase/migrations) — the API never re-derives or hardcodes it."""
    supabase = get_supabase()
    query = supabase.table("nirman_materials_priced").select("*")
    if category:
        query = query.eq("category", category)
    if low_stock_only:
        query = query.eq("is_low_stock", True)
    result = query.order("name").execute()
    return result.data


@router.get("/{material_id}", response_model=MaterialOut)
async def get_material(material_id: str):
    supabase = get_supabase()
    result = (
        supabase.table("nirman_materials_priced")
        .select("*")
        .eq("id", material_id)
        .limit(1)
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found.")
    return result.data[0]


class MaterialCreate(BaseModel):
    name: str
    sku: str
    category: Optional[str] = None
    icon_key: Optional[str] = None
    base_unit_cost: float = Field(ge=0)
    tax_percentage: float = Field(default=0, ge=0)
    unit_of_measurement: str
    current_stock: float = Field(default=0, ge=0)
    reorder_threshold: float = Field(default=0, ge=0)
    primary_vendor_id: Optional[str] = None
    photo_path: Optional[str] = None


@router.post("/create", response_model=MaterialOut, status_code=status.HTTP_201_CREATED)
async def create_material(payload: MaterialCreate):
    """`photo_path` is a device-local file path chosen in the Flutter app
    (file_picker / image_picker) — photos are managed locally, not uploaded
    to Supabase Storage, so this is stored as-is rather than resolved/
    uploaded here."""
    supabase = get_supabase()

    row = {
        "name": payload.name,
        "sku": payload.sku,
        "category": payload.category,
        "icon_key": payload.icon_key,
        "photo_url": payload.photo_path,
        "base_unit_cost": payload.base_unit_cost,
        "tax_percentage": payload.tax_percentage,
        "unit_of_measurement": payload.unit_of_measurement,
        "current_stock": payload.current_stock,
        "reorder_threshold": payload.reorder_threshold,
        "primary_vendor_id": payload.primary_vendor_id or None,
    }

    try:
        inserted = supabase.table("nirman_materials").insert(row).execute()
    except Exception as exc:
        log.error("Material insert failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    new_id = inserted.data[0]["id"]
    priced = (
        supabase.table("nirman_materials_priced").select("*").eq("id", new_id).limit(1).execute()
    )
    return priced.data[0]


class MaterialUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    icon_key: Optional[str] = None
    photo_path: Optional[str] = None
    base_unit_cost: Optional[float] = Field(default=None, ge=0)
    tax_percentage: Optional[float] = Field(default=None, ge=0)
    unit_of_measurement: Optional[str] = None
    reorder_threshold: Optional[float] = Field(default=None, ge=0)
    primary_vendor_id: Optional[str] = None


@router.patch("/{material_id}", response_model=MaterialOut)
async def update_material(material_id: str, payload: MaterialUpdate):
    """Note: current_stock is intentionally NOT editable here — it only ever
    moves via /api/v1/inventory/transaction so the stock ledger can never
    drift from the transaction history."""
    supabase = get_supabase()
    updates = payload.model_dump(exclude_none=True)
    if "photo_path" in updates:
        updates["photo_url"] = updates.pop("photo_path")
    if not updates:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields to update.")

    result = supabase.table("nirman_materials").update(updates).eq("id", material_id).execute()
    if not result.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Material not found.")

    priced = (
        supabase.table("nirman_materials_priced")
        .select("*")
        .eq("id", material_id)
        .limit(1)
        .execute()
    )
    return priced.data[0]
