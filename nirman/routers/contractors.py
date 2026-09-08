import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from nirman.supabase_client import get_supabase

log = logging.getLogger("nirman.contractors")
router = APIRouter(prefix="/api/v1/contractors", tags=["Nirman Contractors"])

_TRADE_TYPES = {"RCC", "MASONRY", "PLASTERING", "PLUMBING", "ELECTRICAL", "TILING"}
_BILL_STATUSES = {"SUBMITTED", "AUDITED_APPROVED", "PAID"}


class ContractorIn(BaseModel):
    contractor_name: str
    trade_type: str
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    rate_per_unit: float = Field(ge=0, default=0)
    rate_unit_label: str = "Sq Ft"
    active_site_tag: Optional[str] = None


class ContractorOut(ContractorIn):
    id: str
    current_balance_due: float


@router.get("/list", response_model=list[ContractorOut])
async def list_contractors(trade_type: Optional[str] = None):
    supabase = get_supabase()
    query = supabase.table("nirman_contractors").select("*")
    if trade_type:
        query = query.eq("trade_type", trade_type)
    result = query.order("contractor_name").execute()
    return result.data


@router.post("/create", response_model=ContractorOut, status_code=status.HTTP_201_CREATED)
async def create_contractor(payload: ContractorIn):
    if payload.trade_type not in _TRADE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"trade_type must be one of {sorted(_TRADE_TYPES)}",
        )
    supabase = get_supabase()
    try:
        inserted = supabase.table("nirman_contractors").insert(payload.model_dump()).execute()
    except Exception as exc:
        log.error("Contractor insert failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return inserted.data[0]


class RunningBillIn(BaseModel):
    contractor_id: str
    project_site_tag: Optional[str] = None
    work_claimed_description: str
    claimed_amount: float = Field(gt=0)


class RunningBillOut(BaseModel):
    id: str
    contractor_id: str
    project_site_tag: Optional[str] = None
    work_claimed_description: Optional[str] = None
    claimed_amount: float
    verified_approved_amount: Optional[float] = None
    status: str
    verified_by: Optional[str] = None
    verification_note: Optional[str] = None
    created_at: str


@router.post("/bill/submit", response_model=RunningBillOut, status_code=status.HTTP_201_CREATED)
async def submit_running_bill(payload: RunningBillIn):
    """Subcontractor logs a running bill / advance demand. Starts in
    SUBMITTED — it carries no weight against current_balance_due until a
    site supervisor audits and approves it via /bill/audit."""
    supabase = get_supabase()
    row = {**payload.model_dump(), "status": "SUBMITTED"}
    try:
        inserted = supabase.table("nirman_contractor_running_bills").insert(row).execute()
    except Exception as exc:
        log.error("Running bill insert failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return inserted.data[0]


class BillAuditRequest(BaseModel):
    bill_id: str
    verified_approved_amount: float = Field(ge=0)
    verified_by: str
    verification_note: Optional[str] = None
    mark_paid: bool = False


@router.post("/bill/audit", response_model=RunningBillOut)
async def audit_running_bill(payload: BillAuditRequest):
    """Records site-supervisor-verified work against what the contractor
    claimed — this is the leakage-prevention control: verified_approved_amount
    is stored separately from claimed_amount, and a DB trigger recomputes the
    contractor's current_balance_due from AUDITED_APPROVED bills only, so
    unverified claims never inflate what's owed."""
    supabase = get_supabase()

    existing = (
        supabase.table("nirman_contractor_running_bills")
        .select("*")
        .eq("id", payload.bill_id)
        .limit(1)
        .execute()
    )
    if not existing.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Running bill not found.")

    new_status = "PAID" if payload.mark_paid else "AUDITED_APPROVED"
    updates = {
        "verified_approved_amount": payload.verified_approved_amount,
        "verified_by": payload.verified_by,
        "verification_note": payload.verification_note,
        "status": new_status,
    }

    result = (
        supabase.table("nirman_contractor_running_bills")
        .update(updates)
        .eq("id", payload.bill_id)
        .execute()
    )
    return result.data[0]


@router.get("/{contractor_id}/bills", response_model=list[RunningBillOut])
async def list_contractor_bills(contractor_id: str, status_filter: Optional[str] = None):
    supabase = get_supabase()
    query = (
        supabase.table("nirman_contractor_running_bills")
        .select("*")
        .eq("contractor_id", contractor_id)
    )
    if status_filter:
        if status_filter not in _BILL_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"status_filter must be one of {sorted(_BILL_STATUSES)}",
            )
        query = query.eq("status", status_filter)
    result = query.order("created_at", desc=True).execute()
    return result.data
