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
1. Extract ONLY quantities you can derive from what is actually drawn, labeled, or dimensioned in the image (wall lengths/heights → wall area, column/beam/slab/footing dimensions → concrete volume, reinforcement schedules → steel weight, room areas → tile/flooring coverage, wall/ceiling area → paint area).
2. Do NOT invent a rate, price, tax percentage, or cost anywhere in your response — you do not have access to pricing data, so never guess it.
3. Do NOT invent a quantity that cannot be derived from the image — omit that line item entirely rather than guessing a "typical" value.
4. Do NOT write a <think> block, narrative, or explanation. Output ONLY the JSON array below, starting with the '[' character as the very first character of your response.

Only include categories you can actually derive from this specific drawing (do not list every category below by default — this is a reference list, not a checklist to fill in): Cement, Steel Reinforcement (TMT Bars), Concrete / RCC, Bricks / Masonry Blocks, Sand, Aggregate, Tiles / Flooring, Paint, Plaster, Shuttering.

Output ONLY this JSON array:
[
  {
    "category": "Cement",
    "description": "50kg OPC cement bags for RCC work",
    "quantity": 450,
    "unit": "Bags"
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
