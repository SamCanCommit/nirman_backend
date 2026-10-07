import base64
import io
import json
import logging
import re
from typing import Any

import httpx
from PIL import Image

from nirman.config import get_settings

log = logging.getLogger("nirman.vision")

# The model's ONLY job is to measure quantities off the drawing. It is
# explicitly forbidden from inventing a rate, tax, or cost — those always
# come from nirman_materials / nirman_vendor_rate_cards in the database,
# never from the model. This is what makes "zero hardcoded business values"
# a structural guarantee rather than a prompting hope.
_TAKEOFF_EXTRACTION_PROMPT = """\
You are a construction blueprint quantity takeoff engine — not a cost estimator. Your ONLY job is to visually measure and extract raw material quantities from this blueprint/structural drawing.

ABSOLUTE RULES:
1. Extract ONLY quantities you can physically derive from dimensions, schedules, and notes actually present in the image.
2. Do NOT invent rates, prices, tax percentages, or costs.
3. Do NOT invent quantities not derivable from the image — omit that line item rather than guessing.
4. Do NOT write <think> blocks, narrative, or explanation. Output ONLY the JSON array, starting with '['.

STEEL REINFORCEMENT RULES (critical — extract each bar diameter separately):
- Read the reinforcement schedule table carefully. Extract EACH bar diameter separately.
- Common sizes: 8mm, 10mm, 12mm, 16mm, 20mm, 25mm, 32mm TMT Fe500/Fe415.
- Count actual bars shown, multiply by their spacing and length as per drawing dimensions.
- Unit must be "MT" (metric tonnes) for steel; 1 MT ≈ 162 pieces of 12m 12mm TMT bars.
- Example: if schedule shows "10 nos. 12mm @ 200mm c/c for 6m span" → calculate that steel weight correctly.
- NEVER lump all steel into one "Steel Reinforcement" entry if multiple diameters are present.

CEMENT RULES (critical — real-world norms):
- RCC M20 mix: approximately 6.5 bags (50kg each) per cubic metre of concrete.
- RCC M25 mix: approximately 8 bags per cubic metre.
- Plastering (12mm thick): approximately 0.024 cubic metres mortar per sqm → roughly 0.30 bags cement per sqm.
- Brickwork mortar: approximately 0.25 bags cement per cubic metre of brickwork.
- NEVER output cement bags in hundreds unless the volume clearly justifies it.

CONCRETE/RCC RULES:
- Calculate volume = Length × Width × Depth from actual drawing dimensions. Unit must be "m³" or "Cu.m".
- Grade of concrete (M15/M20/M25) affects cement ratio — note the grade shown.

READY MIX CONCRETE (RMC) RULES:
- RMC is an ALTERNATIVE to manual mixing of cement+aggregate+sand. Output RMC OR cement/aggregate/sand — NOT both.
- RMC quantity = calculated concrete volume in cubic metres (m³).
- A typical residential slab (e.g., 6m × 4m × 0.15m) = 3.6 m³ of RMC, NOT 300 m³.

REALISTIC QUANTITY SANITY CHECKS (if your calculated quantity exceeds these, re-check):
- Cement: a single residential floor slab rarely needs more than 30-50 bags.
- RMC: a typical ground-floor residential slab is 3-10 m³, a large commercial slab is 50-200 m³.
- Steel: a 1,000 sqft residential building uses approximately 3-5 MT total steel.
- Sand: use ratios to cement (1:2 for plaster, 1:1.5 for concrete).

CATEGORY REFERENCE (only include what you can actually derive from this drawing):
Cement | Steel Reinforcement 8mm TMT | Steel Reinforcement 10mm TMT | Steel Reinforcement 12mm TMT |
Steel Reinforcement 16mm TMT | Steel Reinforcement 20mm TMT | Steel Reinforcement 25mm TMT |
Concrete / RCC | Ready Mix Concrete (RMC) | Bricks / Masonry Blocks | River Sand | Coarse Aggregate |
Tiles / Flooring | Paint | Plaster | Shuttering Formwork | Waterproofing

Output ONLY this JSON array format:
[
  {
    "category": "Cement",
    "description": "50kg OPC Cement bags for M20 RCC slab and footings",
    "quantity": 48,
    "unit": "Bags"
  },
  {
    "category": "Steel Reinforcement 12mm TMT",
    "description": "12mm Fe500D TMT bars for main column reinforcement",
    "quantity": 1.2,
    "unit": "MT"
  }
]
"""


def _strip_think(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    return re.sub(r"<think>.*", "", text, flags=re.DOTALL)


def _parse_json_array(text: str) -> list[dict[str, Any]]:
    text = _strip_think(text).strip()
    bracket_idx = text.find("[")
    if bracket_idx != -1:
        text = text[bracket_idx:]

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        objects = re.findall(r"\{[^{}]*\}", text, re.DOTALL)
        repaired: list[dict[str, Any]] = []
        for obj_str in objects:
            try:
                repaired.append(json.loads(obj_str))
            except json.JSONDecodeError:
                continue
        if repaired:
            log.warning("Takeoff JSON truncated — recovered %d item(s) via repair.", len(repaired))
        return repaired

    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        for v in parsed.values():
            if isinstance(v, list):
                return v
    return []


def _prepare_image_bytes(raw: bytes) -> tuple[bytes, str]:
    if raw.startswith(b"%PDF"):
        import fitz  # PyMuPDF

        doc = fitz.open(stream=raw, filetype="pdf")
        if len(doc) == 0:
            raise ValueError("PDF has no pages.")
        pix = doc[0].get_pixmap(dpi=150)
        return pix.tobytes("png"), "png"

    img = Image.open(io.BytesIO(raw))
    if img.mode in ("RGBA", "P"):
        img = img.convert("RGB")
    img.thumbnail((1600, 1600))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue(), "jpg"


async def extract_takeoff_quantities(file_bytes: bytes) -> list[dict[str, Any]]:
    """Vision-only quantity extraction — no reasoning, no pricing. Mirrors
    the reliability pattern established for ConstructOS's estimation
    pipeline: a reasoning-capable model left unchecked burns its whole
    token budget on visible chain-of-thought and can get cut off before
    ever emitting the JSON, so reasoning is disabled outright for this
    single-purpose extraction call."""
    settings = get_settings()
    if not settings.groq_api_key:
        raise RuntimeError("GROQ_API_KEY is not configured.")

    image_bytes, fmt = _prepare_image_bytes(file_bytes)
    mime = f"image/{'jpeg' if fmt == 'jpg' else fmt}"
    b64 = base64.b64encode(image_bytes).decode("utf-8")
    data_url = f"data:{mime};base64,{b64}"

    payload = {
        "model": settings.groq_vision_model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _TAKEOFF_EXTRACTION_PROMPT},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            }
        ],
        "temperature": 0.0,
        "max_completion_tokens": 4096,
        "top_p": 0.9,
        "stream": False,
        "reasoning_effort": "none",
    }

    async with httpx.AsyncClient(timeout=120.0) as client:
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
        raw = data["choices"][0]["message"]["content"] or ""

    return _parse_json_array(raw)
