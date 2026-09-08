import logging
from typing import Any, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel

from nirman.services.pdf_service import build_takeoff_report_pdf
from nirman.services.vision_service import extract_takeoff_quantities
from nirman.supabase_client import get_supabase

log = logging.getLogger("nirman.estimations")
router = APIRouter(prefix="/api/v1/estimations", tags=["Nirman Estimations AI"])


def _normalize(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


def _match_material(category: str, description: str, materials: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Matches an extracted takeoff item to a real nirman_materials row by
    category/name — never by inventing a rate. Returns None (no match) if
    nothing in the database corresponds to what was extracted."""
    needle_category = _normalize(category)
    needle_desc = _normalize(description or "")

    for m in materials:
        if _normalize(m.get("category") or "") == needle_category:
            return m

    for m in materials:
        m_name = _normalize(m.get("name") or "")
        m_category = _normalize(m.get("category") or "")
        if needle_category and (needle_category in m_name or m_name in needle_category):
            return m
        if needle_category and needle_category in m_category:
            return m
        if needle_desc and (needle_desc in m_name or m_name in needle_desc):
            return m

    return None


@router.post("/parse-plan")
async def parse_plan(file: UploadFile = File(...)):
    """Vision extraction gives raw quantities only (see vision_service.py —
    the model is explicitly forbidden from inventing prices). Every rate,
    tax %, and subtotal below is then looked up from nirman_materials_priced
    — a quantity that has no matching material in the database is reported
    honestly as unmatched with a zero subtotal, never assigned a fabricated
    rate.
    """
    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")

    try:
        extracted = await extract_takeoff_quantities(file_bytes)
    except Exception as exc:
        log.error("Takeoff extraction failed: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Plan parsing failed: {exc}",
        )

    if not extracted:
        return {
            "takeoff_items": [],
            "grand_total": 0,
            "status": "NO_ELEMENTS_DETECTED",
        }

    supabase = get_supabase()
    materials = supabase.table("nirman_materials_priced").select("*").execute().data or []

    takeoff_items: list[dict[str, Any]] = []
    grand_total = 0.0

    for item in extracted:
        category = str(item.get("category") or "")
        description = str(item.get("description") or category)
        quantity = item.get("quantity")
        unit = item.get("unit") or ""

        try:
            quantity = float(quantity)
        except (TypeError, ValueError):
            continue
        if quantity <= 0:
            continue

        match = _match_material(category, description, materials)

        if match is None:
            takeoff_items.append(
                {
                    "material": description,
                    "quantity": quantity,
                    "unit": unit,
                    "base_rate": None,
                    "tax_rate": None,
                    "subtotal": 0,
                    "matched_in_database": False,
                    "matched_material_id": None,
                }
            )
            continue

        base_rate = float(match["base_unit_cost"])
        tax_rate = float(match["tax_percentage"])
        subtotal = round(quantity * base_rate * (1 + tax_rate / 100.0), 2)
        grand_total += subtotal

        takeoff_items.append(
            {
                "material": match["name"],
                "quantity": quantity,
                "unit": match["unit_of_measurement"],
                "base_rate": base_rate,
                "tax_rate": tax_rate,
                "subtotal": subtotal,
                "matched_in_database": True,
                "matched_material_id": match["id"],
            }
        )

    return {
        "takeoff_items": takeoff_items,
        "grand_total": round(grand_total, 2),
        "status": "ESTIMATION_CONCLUDED",
    }


class TakeoffPdfRequest(BaseModel):
    project_name: str = "Blueprint Estimation"
    takeoff_items: list[dict[str, Any]]
    grand_total: float


@router.post("/takeoff/pdf")
async def export_takeoff_pdf(payload: TakeoffPdfRequest):
    pdf_bytes = build_takeoff_report_pdf(
        project_name=payload.project_name,
        takeoff_items=payload.takeoff_items,
        grand_total=payload.grand_total,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="takeoff-report.pdf"'},
    )


class ImportToRequisitionRequest(BaseModel):
    takeoff_items: list[dict[str, Any]]


@router.post("/takeoff/import-to-inventory")
async def import_to_inventory_requisition(payload: ImportToRequisitionRequest):
    """Converts matched takeoff line items into a ready-to-order
    (material_id, quantity) list the Flutter app feeds straight into the
    Module II Purchase Order engine (POST /api/v1/vendors/po/pdf) for a
    chosen vendor — unmatched items (no database rate) are returned
    separately so the user can add them as new materials first rather than
    silently dropping them."""
    ready_for_po = []
    unmatched = []
    for item in payload.takeoff_items:
        if item.get("matched_in_database") and item.get("matched_material_id"):
            ready_for_po.append(
                {
                    "material_id": item["matched_material_id"],
                    "material_name": item.get("material"),
                    "quantity": item.get("quantity"),
                    "unit": item.get("unit"),
                }
            )
        else:
            unmatched.append(item)

    return {"ready_for_purchase_order": ready_for_po, "unmatched_items": unmatched}
