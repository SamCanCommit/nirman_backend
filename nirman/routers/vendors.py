import logging
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response
from pydantic import BaseModel, Field

from nirman.services.pdf_service import build_purchase_order_pdf
from nirman.supabase_client import get_supabase

log = logging.getLogger("nirman.vendors")
router = APIRouter(prefix="/api/v1/vendors", tags=["Nirman Vendors"])


class VendorIn(BaseModel):
    vendor_name: str
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    tax_id: Optional[str] = None
    rating: Optional[int] = Field(default=None, ge=1, le=5)


class VendorOut(VendorIn):
    id: str


@router.get("/list", response_model=list[VendorOut])
async def list_vendors():
    supabase = get_supabase()
    result = supabase.table("nirman_vendors").select("*").order("vendor_name").execute()
    return result.data


@router.post("/create", response_model=VendorOut, status_code=status.HTTP_201_CREATED)
async def create_vendor(payload: VendorIn):
    supabase = get_supabase()
    try:
        inserted = supabase.table("nirman_vendors").insert(payload.model_dump()).execute()
    except Exception as exc:
        log.error("Vendor insert failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return inserted.data[0]


class RateCardIn(BaseModel):
    vendor_id: str
    material_id: str
    negotiated_unit_price: float = Field(ge=0)
    tax_override_percentage: Optional[float] = Field(default=None, ge=0)


@router.post("/rate-card", status_code=status.HTTP_201_CREATED)
async def upsert_rate_card(payload: RateCardIn):
    """Vendor-specific negotiated price. If it already exists for this
    (vendor, material) pair it's updated in place — the PO engine always
    reads the latest negotiated rate, never a stale/duplicate one."""
    supabase = get_supabase()
    row = payload.model_dump()
    try:
        result = (
            supabase.table("nirman_vendor_rate_cards")
            .upsert(row, on_conflict="vendor_id,material_id")
            .execute()
        )
    except Exception as exc:
        log.error("Rate card upsert failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return result.data[0]


@router.get("/{vendor_id}/rate-card")
async def get_vendor_rate_card(vendor_id: str):
    """Every material this vendor has a negotiated price for, with tax
    already applied by the nirman_vendor_rate_cards_priced DB view."""
    supabase = get_supabase()
    result = (
        supabase.table("nirman_vendor_rate_cards_priced")
        .select("*")
        .eq("vendor_id", vendor_id)
        .execute()
    )
    return result.data


class POLineItemIn(BaseModel):
    material_id: str
    quantity: float = Field(gt=0)


class PurchaseOrderRequest(BaseModel):
    vendor_id: str
    line_items: list[POLineItemIn]
    project_site_tag: Optional[str] = None


@router.post("/po/pdf")
async def generate_purchase_order_pdf(payload: PurchaseOrderRequest):
    """Builds Subtotal/Tax/Grand Total purely from this vendor's rate card
    rows — if a requested material has no negotiated rate with this vendor,
    the request fails loudly instead of silently falling back to a made-up
    or default price."""
    supabase = get_supabase()

    vendor_res = (
        supabase.table("nirman_vendors").select("*").eq("id", payload.vendor_id).limit(1).execute()
    )
    if not vendor_res.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vendor not found.")
    vendor = vendor_res.data[0]

    rate_card_res = (
        supabase.table("nirman_vendor_rate_cards_priced")
        .select("*")
        .eq("vendor_id", payload.vendor_id)
        .execute()
    )
    rate_by_material = {row["material_id"]: row for row in rate_card_res.data}

    missing = [li.material_id for li in payload.line_items if li.material_id not in rate_by_material]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No negotiated rate card entry for material_id(s): {missing}",
        )

    line_items_for_pdf = []
    subtotal = 0.0
    tax_amount = 0.0
    for li in payload.line_items:
        rate_row = rate_by_material[li.material_id]
        unit_rate = float(rate_row["negotiated_unit_price"])
        tax_pct = float(rate_row["effective_tax_percentage"])
        line_subtotal = unit_rate * li.quantity
        line_tax = line_subtotal * tax_pct / 100.0
        subtotal += line_subtotal
        tax_amount += line_tax
        line_items_for_pdf.append(
            {
                "material_name": rate_row["material_name"],
                "quantity": li.quantity,
                "unit": rate_row["unit_of_measurement"],
                "rate": unit_rate,
                "tax_percentage": tax_pct,
                "amount": round(line_subtotal + line_tax, 2),
            }
        )

    grand_total = subtotal + tax_amount
    po_number = f"PO-{uuid.uuid4().hex[:8].upper()}"

    pdf_bytes = build_purchase_order_pdf(
        po_number=po_number,
        vendor_name=vendor["vendor_name"],
        vendor_gstin=vendor.get("tax_id"),
        vendor_contact=vendor.get("contact_person") or vendor.get("phone"),
        line_items=line_items_for_pdf,
        subtotal=round(subtotal, 2),
        tax_amount=round(tax_amount, 2),
        grand_total=round(grand_total, 2),
    )

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{po_number}.pdf"'},
    )
