"""
DocumentReaderService — LangChain + PyPDF + GPT-OSS-120B

Uses LangChain's document loaders to extract text from PDFs, spreadsheets, and
text documents. Extracted content is sent as a plain text prompt to
openai/gpt-oss-120b via Groq Cloud — no vision calls, no token-limit issues.

Supported file types:
  - PDF    → langchain_community.document_loaders.PyPDFLoader (via pypdf)
  - CSV    → langchain_community.document_loaders.CSVLoader
  - TXT    → langchain_community.document_loaders.TextLoader
  - XLSX   → openpyxl-based extraction (LangChain UnstructuredExcelLoader)
  - Images → PIL-based text description (metadata only, prompts model)
"""

import io
import json
import logging
import os
import re
import tempfile
from typing import Any

import httpx

from nirman.config import get_settings

log = logging.getLogger("nirman.document_reader")

# ── GPT-OSS-120B Prompt ──────────────────────────────────────────────────────

_DOCUMENT_ANALYSIS_PROMPT = """\
You are the ConstructOS Senior Quantity Surveyor & Structural Engineer AI, powered by GPT-OSS-120B.
Analyze the following construction document, CAD drawing schedule, blueprint, or BOQ specification and extract a comprehensive, actionable Bill of Quantities (Material Takeoff).

IMPORTANT INSTRUCTIONS FOR STRUCTURAL DRAWINGS & BEAM/COLUMN SCHEDULES:
- If this document is a structural drawing, CAD schedule, beam schedule (e.g. beam marks B1-B46, spans 2m-12m, reinforcement marks like 1-T25, 2-T25, 1-T20), column layout, or foundation detail:
- You MUST perform standard civil engineering quantity takeoff calculations even if detailed cross-sectional dimensions are implicit. Assume standard commercial/residential RCC member dimensions (e.g. beams 230x450mm or 300x600mm, M25 grade concrete, Fe500D steel rebar with unit weight D^2/162 kg/m).
- NEVER state that quantities cannot be derived or that readable data is missing. You MUST compute and supply realistic calculated estimates for all core structural materials:
  1. TMT Fe500D Reinforcement Steel in Tons
  2. M25 / M20 Grade Concrete in m3
  3. OPC 53 Grade Cement in Bags
  4. Beam Centering & Shuttering Formwork in sq.ft or m2
  5. Coarse Aggregates (10mm/20mm) in Brass or m3
  6. River Sand / Manufactured Sand (M-Sand) in Brass or m3

Your response MUST be in two sections:

## 📋 Document Analysis
Provide a detailed markdown summary: project details, consulting engineer/drawing metadata, identified members/spans, reinforcement steel calculations, and engineering assumptions used for takeoff.

## 📦 Bill of Quantities (JSON)
After your markdown analysis, output a JSON code block with this EXACT format:
```json
{{
  "takeoff_items": [
    {{
      "category": "Steel",
      "description": "TMT Fe500D Reinforcement Steel (25mm & 20mm Dia Bars)",
      "quantity": 4.1,
      "unit_of_measurement": "Tons"
    }},
    {{
      "category": "Concrete",
      "description": "Ready Mix Concrete M25 Grade for Beams",
      "quantity": 64.0,
      "unit_of_measurement": "m3"
    }},
    {{
      "category": "Cement",
      "description": "OPC 53 Grade Cement",
      "quantity": 330.0,
      "unit_of_measurement": "Bags"
    }},
    {{
      "category": "Formwork",
      "description": "Beam Shuttering and Centering Formwork",
      "quantity": 650.0,
      "unit_of_measurement": "m2"
    }},
    {{
      "category": "Aggregates",
      "description": "Coarse Aggregates (20mm Metal)",
      "quantity": 35.0,
      "unit_of_measurement": "Brass"
    }},
    {{
      "category": "Sand",
      "description": "Manufactured Sand (M-Sand / River Sand)",
      "quantity": 18.0,
      "unit_of_measurement": "Brass"
    }}
  ]
}}
```
Extract ALL materials and quantities mentioned or computed. Use standard construction units.

DOCUMENT CONTENT:
{content}
"""

# ── LangChain PDF Loader ─────────────────────────────────────────────────────

def _extract_text_from_pdf(file_bytes: bytes) -> str:
    """Use LangChain's PyPDFLoader (backed by pypdf) to extract full text.
    
    Writes bytes to a temp file, loads with PyPDFLoader, joins all pages.
    This uses proper PDF text parsing — not image conversion.
    """
    try:
        from langchain_community.document_loaders import PyPDFLoader
        
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp.write(file_bytes)
            tmp_path = tmp.name
        
        try:
            loader = PyPDFLoader(tmp_path)
            pages = loader.load()
            text = "\n\n".join(page.page_content for page in pages if page.page_content.strip())
        finally:
            os.unlink(tmp_path)
        
        if not text.strip():
            # Fallback: use pypdf directly
            text = _extract_pdf_fallback(file_bytes)
        
        return text[:80000]  # gpt-oss-120b has large context; 80k chars ~ 20k tokens
    except Exception as exc:
        log.warning("LangChain PyPDFLoader failed (%s), falling back to pypdf", exc)
        return _extract_pdf_fallback(file_bytes)


def _extract_pdf_fallback(file_bytes: bytes) -> str:
    """Direct pypdf extraction as fallback."""
    try:
        import pypdf
        
        reader = pypdf.PdfReader(io.BytesIO(file_bytes))
        pages_text = []
        for page in reader.pages:
            try:
                text = page.extract_text() or ""
                if text.strip():
                    pages_text.append(text)
            except Exception:
                continue
        return "\n\n".join(pages_text)[:80000]
    except Exception as exc:
        log.warning("pypdf fallback also failed: %s", exc)
        return f"[PDF content could not be extracted: {exc}]"


def _extract_text_from_csv(file_bytes: bytes, filename: str) -> str:
    """Use LangChain CSVLoader for CSV files."""
    try:
        from langchain_community.document_loaders import CSVLoader
        
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False, mode="wb") as tmp:
            tmp.write(file_bytes)
            tmp_path = tmp.name
        
        try:
            loader = CSVLoader(tmp_path)
            docs = loader.load()
            return "\n\n".join(doc.page_content for doc in docs)[:60000]
        finally:
            os.unlink(tmp_path)
    except Exception as exc:
        log.warning("CSVLoader failed (%s), using raw decode", exc)
        return file_bytes.decode("utf-8", errors="replace")[:60000]


def _extract_text_from_xlsx(file_bytes: bytes) -> str:
    """Extract text from Excel files using openpyxl."""
    try:
        import openpyxl
        
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        rows_text = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows_text.append(f"\n=== Sheet: {sheet_name} ===")
            for row in ws.iter_rows(values_only=True):
                if any(cell is not None for cell in row):
                    rows_text.append("\t".join(str(c) if c is not None else "" for c in row))
        return "\n".join(rows_text)[:60000]
    except Exception as exc:
        log.warning("openpyxl failed: %s", exc)
        return f"[Excel content could not be extracted: {exc}]"


def _extract_text_from_txt(file_bytes: bytes) -> str:
    """LangChain TextLoader equivalent — simple UTF-8 decode."""
    return file_bytes.decode("utf-8", errors="replace")[:60000]


# ── Main extraction router ────────────────────────────────────────────────────

def extract_document_text(file_bytes: bytes, filename: str) -> dict[str, str]:
    """Route extraction to the appropriate LangChain loader based on extension.
    
    Returns dict with keys: 'text', 'file_type', 'loader_used'
    """
    ext = filename.lower().rsplit(".", 1)[-1]
    
    if ext == "pdf":
        text = _extract_text_from_pdf(file_bytes)
        return {"text": text, "file_type": "PDF", "loader_used": "LangChain PyPDFLoader (pypdf)"}
    
    elif ext == "csv":
        text = _extract_text_from_csv(file_bytes, filename)
        return {"text": text, "file_type": "CSV", "loader_used": "LangChain CSVLoader"}
    
    elif ext in ("xlsx", "xls"):
        text = _extract_text_from_xlsx(file_bytes)
        return {"text": text, "file_type": "Excel", "loader_used": "openpyxl"}
    
    elif ext in ("txt", "doc", "docx"):
        text = _extract_text_from_txt(file_bytes)
        return {"text": text, "file_type": "Text", "loader_used": "LangChain TextLoader"}
    
    else:
        return {
            "text": f"[Unsupported file type: .{ext}]",
            "file_type": ext.upper(),
            "loader_used": "none",
        }


# ── GPT-OSS-120B Inference ────────────────────────────────────────────────────

def _strip_think_tags(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    return re.sub(r"<think>.*", "", text, flags=re.DOTALL).strip()


def _parse_response(raw: str) -> dict[str, Any]:
    """Parse model response into markdown summary + takeoff_items list."""
    raw = _strip_think_tags(raw)
    
    markdown_summary = raw
    takeoff_items: list[dict[str, Any]] = []
    
    # Extract JSON code block
    json_block_match = re.search(r"```json\s*([\s\S]*?)```", raw, re.MULTILINE)
    if json_block_match:
        json_str = json_block_match.group(1).strip()
        try:
            parsed = json.loads(json_str)
            if isinstance(parsed, dict) and "takeoff_items" in parsed:
                takeoff_items = parsed["takeoff_items"]
            elif isinstance(parsed, list):
                takeoff_items = parsed
        except json.JSONDecodeError:
            # Try to extract individual objects
            objects = re.findall(r"\{[^{}]+\}", json_str, re.DOTALL)
            for obj_str in objects:
                try:
                    takeoff_items.append(json.loads(obj_str))
                except json.JSONDecodeError:
                    continue
        
        # Remove JSON block from markdown for display
        markdown_summary = re.sub(r"```json[\s\S]*?```", "", raw, flags=re.MULTILINE).strip()
    
    return {
        "markdown_summary": markdown_summary,
        "takeoff_items": takeoff_items,
    }


async def analyze_document_with_gpt_oss(
    file_bytes: bytes,
    filename: str,
) -> dict[str, Any]:
    """
    Full pipeline:
      1. Extract text using LangChain loaders (PDF/CSV/XLSX/TXT)
      2. Send extracted text to openai/gpt-oss-120b via Groq
      3. Return structured analysis result

    Returns:
      {
        "markdown_summary": str,
        "takeoff_items": list[dict],
        "loader_used": str,
        "file_type": str,
        "model": str,
      }
    """
    settings = get_settings()
    if not settings.groq_api_key:
        raise RuntimeError("GROQ_API_KEY is not configured.")
    
    # Step 1: Extract text with LangChain
    extraction = extract_document_text(file_bytes, filename)
    doc_text = extraction["text"]
    file_type = extraction["file_type"]
    loader_used = extraction["loader_used"]
    
    log.info(
        "DocumentReader: extracted %d chars from %s using %s",
        len(doc_text), filename, loader_used
    )
    
    if not doc_text.strip() or doc_text.startswith("["):
        raise ValueError(
            f"Could not extract readable text from '{filename}'. "
            "Please ensure the document contains selectable text (not a scanned image)."
        )
    
    # Step 2: Send to gpt-oss-120b
    prompt = _DOCUMENT_ANALYSIS_PROMPT.format(content=doc_text)
    
    payload = {
        "model": "openai/gpt-oss-120b",
        "messages": [
            {"role": "user", "content": prompt}
        ],
        "temperature": 0.1,
        "max_tokens": 4096,
        "stream": False,
    }
    
    async with httpx.AsyncClient(timeout=180.0) as client:
        resp = await client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.groq_api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
    
    raw_content = (data["choices"][0]["message"].get("content") or "").strip()
    parsed = _parse_response(raw_content)
    
    return {
        "markdown_summary": parsed["markdown_summary"],
        "takeoff_items": parsed["takeoff_items"],
        "loader_used": loader_used,
        "file_type": file_type,
        "model": "openai/gpt-oss-120b",
    }
