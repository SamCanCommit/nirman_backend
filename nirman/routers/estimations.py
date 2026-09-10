import logging
from typing import Any, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel

from nirman.services.document_reader_service import analyze_document_with_gpt_oss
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


@router.post("/analyze-document")
async def analyze_document(file: UploadFile = File(...)):
    """LangChain + GPT-OSS-120B Document Reader.

    Extracts text from PDF/CSV/XLSX/TXT using LangChain document loaders
    (PyPDFLoader, CSVLoader, TextLoader) then sends the extracted text to
    openai/gpt-oss-120b for construction-domain analysis and BOQ extraction.

    Returns:
        markdown_summary: AI-generated document analysis (display in flutter_markdown)
        takeoff_items:    list of {category, description, quantity, unit_of_measurement}
        loader_used:      which LangChain loader was used
        file_type:        detected file type
        model:            always 'openai/gpt-oss-120b'
    """
    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")

    filename = file.filename or "document"
    log.info("DocumentReader: analyzing '%s' (%d bytes)", filename, len(file_bytes))

    try:
        result = await analyze_document_with_gpt_oss(
            file_bytes=file_bytes,
            filename=filename,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except Exception as exc:
        log.error("DocumentReader failed for '%s': %s", filename, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Document analysis failed: {exc}",
        )

    # Enrich with live Supabase prices (same as /parse-plan)
    supabase = get_supabase()
    materials = supabase.table("nirman_materials_priced").select("*").execute().data or []

    takeoff_items_enriched: list[dict[str, Any]] = []
    grand_total = 0.0

    for item in result["takeoff_items"]:
        category = str(item.get("category") or "")
        description = str(item.get("description") or category)
        raw_qty = item.get("quantity") or item.get("quantity_value")
        unit = str(item.get("unit_of_measurement") or item.get("unit") or "Units")

        try:
            quantity = float(raw_qty)
        except (TypeError, ValueError):
            continue
        if quantity <= 0:
            continue

        match = _match_material(category, description, materials)

        if match is None:
            takeoff_items_enriched.append({
                "description": description,
                "category": category,
                "quantity": quantity,
                "unit_of_measurement": unit,
                "base_rate": None,
                "tax_pct": None,
                "effective_rate": 0,
                "subtotal": 0.0,
                "matched_in_database": False,
                "needs_price_input": True,
                "matched_material_id": None,
                "matched_material_name": None,
            })
        else:
            base_rate = float(match["base_unit_cost"])
            tax_pct = float(match["tax_percentage"])
            effective_rate = base_rate * (1 + tax_pct / 100.0)
            subtotal = round(quantity * effective_rate, 2)
            grand_total += subtotal

            takeoff_items_enriched.append({
                "description": match["name"],
                "category": category,
                "quantity": quantity,
                "unit_of_measurement": match["unit_of_measurement"],
                "base_rate": base_rate,
                "tax_pct": tax_pct,
                "effective_rate": effective_rate,
                "subtotal": subtotal,
                "matched_in_database": True,
                "needs_price_input": False,
                "matched_material_id": match["id"],
                "matched_material_name": match["name"],
            })

    return {
        "status": "success",
        "source": "gpt_oss_120b_document_reader",
        "document_name": filename,
        "markdown_summary": result["markdown_summary"],
        "loader_used": result["loader_used"],
        "file_type": result["file_type"],
        "model": result["model"],
        "takeoff_items": takeoff_items_enriched,
        "grand_total": round(grand_total, 2),
        "has_missing_prices": any(i["needs_price_input"] for i in takeoff_items_enriched),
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
