import io
from datetime import datetime
from typing import Any, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet

_STYLES = getSampleStyleSheet()
_TITLE_STYLE = ParagraphStyle(
    "NirmanTitle", parent=_STYLES["Title"], fontSize=18, textColor=colors.HexColor("#0F172A")
)
_SUBTITLE_STYLE = ParagraphStyle(
    "NirmanSubtitle", parent=_STYLES["Normal"], fontSize=10, textColor=colors.HexColor("#475569")
)
_H2_STYLE = ParagraphStyle(
    "NirmanH2", parent=_STYLES["Heading2"], fontSize=12, textColor=colors.HexColor("#0F172A")
)


def _inr(value: Any) -> str:
    try:
        return f"Rs. {float(value):,.2f}"
    except (TypeError, ValueError):
        return "Rs. 0.00"


def build_purchase_order_pdf(
    *,
    po_number: str,
    vendor_name: str,
    vendor_gstin: Optional[str],
    vendor_contact: Optional[str],
    line_items: list[dict[str, Any]],
    subtotal: float,
    tax_amount: float,
    grand_total: float,
    company_name: str = "Nirman Enterprises",
    company_tagline: str = "Powered by ConstructOS",
) -> bytes:
    """Every rate/tax/total passed in here comes from the caller (which reads
    it from nirman_vendor_rate_cards_priced) — no rate is computed or
    assumed inside the PDF layer itself."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
    )

    story: list[Any] = []
    story.append(Paragraph(company_name, _TITLE_STYLE))
    story.append(Paragraph(company_tagline, _SUBTITLE_STYLE))
    story.append(Spacer(1, 10 * mm))

    story.append(Paragraph(f"Purchase Order — {po_number}", _H2_STYLE))
    story.append(Paragraph(f"Date: {datetime.now().strftime('%d %b %Y')}", _SUBTITLE_STYLE))
    story.append(Spacer(1, 4 * mm))

    story.append(Paragraph(f"<b>Vendor:</b> {vendor_name}", _STYLES["Normal"]))
    if vendor_contact:
        story.append(Paragraph(f"<b>Contact:</b> {vendor_contact}", _STYLES["Normal"]))
    if vendor_gstin:
        story.append(Paragraph(f"<b>GSTIN:</b> {vendor_gstin}", _STYLES["Normal"]))
    story.append(Spacer(1, 8 * mm))

    table_data = [["Material", "Qty", "Unit", "Rate (Rs.)", "Tax %", "Amount (Rs.)"]]
    for item in line_items:
        table_data.append(
            [
                str(item.get("material_name", "")),
                str(item.get("quantity", "")),
                str(item.get("unit", "")),
                f"{float(item.get('rate', 0)):,.2f}",
                f"{float(item.get('tax_percentage', 0)):.2f}",
                f"{float(item.get('amount', 0)):,.2f}",
            ]
        )

    table = Table(table_data, colWidths=[55 * mm, 18 * mm, 18 * mm, 28 * mm, 18 * mm, 32 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("ALIGN", (0, 0), (0, -1), "LEFT"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 6 * mm))

    totals_data = [
        ["Subtotal", _inr(subtotal)],
        ["Tax", _inr(tax_amount)],
        ["Grand Total", _inr(grand_total)],
    ]
    totals_table = Table(totals_data, colWidths=[140 * mm, 39 * mm])
    totals_table.setStyle(
        TableStyle(
            [
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold"),
                ("LINEABOVE", (0, 2), (-1, 2), 0.75, colors.HexColor("#0F172A")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(totals_table)

    doc.build(story)
    return buffer.getvalue()


def build_takeoff_report_pdf(
    *,
    project_name: str,
    takeoff_items: list[dict[str, Any]],
    grand_total: float,
    company_name: str = "Nirman Enterprises",
    company_tagline: str = "Powered by ConstructOS — Estimations AI",
) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=18 * mm, bottomMargin=18 * mm)

    story: list[Any] = [
        Paragraph(company_name, _TITLE_STYLE),
        Paragraph(company_tagline, _SUBTITLE_STYLE),
        Spacer(1, 8 * mm),
        Paragraph(f"Material Takeoff Report — {project_name}", _H2_STYLE),
        Paragraph(f"Date: {datetime.now().strftime('%d %b %Y')}", _SUBTITLE_STYLE),
        Spacer(1, 6 * mm),
    ]

    table_data = [["Material", "Qty", "Unit", "Base Rate (Rs.)", "Tax %", "Subtotal (Rs.)"]]
    for item in takeoff_items:
        table_data.append(
            [
                str(item.get("material", "")),
                str(item.get("quantity", "")),
                str(item.get("unit", "")),
                f"{float(item.get('base_rate', 0)):,.2f}",
                f"{float(item.get('tax_rate', 0)):.2f}",
                f"{float(item.get('subtotal', 0)):,.2f}",
            ]
        )

    table = Table(table_data, colWidths=[55 * mm, 18 * mm, 18 * mm, 28 * mm, 18 * mm, 32 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(f"<b>Grand Total: {_inr(grand_total)}</b>", _STYLES["Normal"]))

    doc.build(story)
    return buffer.getvalue()
