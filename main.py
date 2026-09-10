"""Nirman Enterprises Mobile Backend API (Cloud & Domain Edition)
================================================================
Standalone, lightweight cloud-ready backend service providing:
  - Supabase database access (Materials, Inventory, Vendors, Contractors, Bills)
  - Groq AI Copilot reasoning & completions (openai/gpt-oss-120b)
  - Groq Vision plan takeoff extraction (qwen/qwen3.6-27b)
  - ReportLab PDF generation (Purchase Orders, Takeoff reports)
  - Native Health checks for Render, Railway, AWS, Fly.io, and custom domain HTTPS.
"""

from __future__ import annotations

import logging
import os
import sys
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from groq import AsyncGroq

# Load environment
load_dotenv()

from nirman.config import get_settings
from nirman.routers import (
    admin as nirman_admin_router,
    contractors as nirman_contractors_router,
    estimations as nirman_estimations_router,
    inventory as nirman_inventory_router,
    materials as nirman_materials_router,
    vendors as nirman_vendors_router,
)

# ── Logging Setup ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("nirman.mobile.backend")

# ── Global AI Client ──────────────────────────────────────────────────────────
_groq_client: Optional[AsyncGroq] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _groq_client
    settings = get_settings()

    log.info("=" * 60)
    log.info("Starting Nirman Mobile Cloud Backend...")
    log.info(f"Supabase Target: {settings.supabase_url or 'NOT CONFIGURED'}")

    if settings.groq_api_key:
        _groq_client = AsyncGroq(api_key=settings.groq_api_key)
        log.info("Groq Cloud AI Client: ONLINE (openai/gpt-oss-120b ready)")
    else:
        log.warning("GROQ_API_KEY is not set. AI Copilot endpoints will be disabled.")

    log.info("Nirman routers loaded: materials, inventory, vendors, contractors, estimations, admin")
    log.info("=" * 60)

    yield

    # Clean shutdown
    if _groq_client is not None:
        await _groq_client.close()
    log.info("Nirman Mobile Backend shutdown complete.")


# ── FastAPI App Instance ──────────────────────────────────────────────────────
app = FastAPI(
    title="Nirman Mobile Backend API",
    version="1.0.0",
    description="Standalone Cloud Backend for Nirman Enterprises Flutter Mobile App (Powered by ConstructOS)",
    lifespan=lifespan,
)

# ── CORS Configuration (Permits mobile APK, web clients, and cloud tunnels) ───
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://.*$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Mount Nirman Feature Routers ──────────────────────────────────────────────
app.include_router(nirman_materials_router.router)
app.include_router(nirman_inventory_router.router)
app.include_router(nirman_vendors_router.router)
app.include_router(nirman_contractors_router.router)
app.include_router(nirman_estimations_router.router)
app.include_router(nirman_admin_router.router)


# ── Health & Probe Endpoints ──────────────────────────────────────────────────
@app.get("/", tags=["Health"])
async def root_status():
    settings = get_settings()
    return {
        "status": "online",
        "service": "Nirman Mobile Backend API",
        "version": "1.0.0",
        "supabase_connected": bool(settings.supabase_url and settings.supabase_service_role_key),
        "groq_configured": bool(settings.groq_api_key),
        "docs_url": "/docs",
    }


@app.get("/health", tags=["Health"])
async def health_check():
    settings = get_settings()
    is_healthy = bool(settings.supabase_url and settings.supabase_service_role_key)
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_healthy else status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "status": "healthy" if is_healthy else "degraded",
            "database": "configured" if is_healthy else "missing_credentials",
            "ai_copilot": "available" if bool(settings.groq_api_key) else "unavailable",
        },
    )


# ── AI Copilot Proxy (Groq MaaS Inference) ───────────────────────────────────
@app.post("/api/v1/chat/completions", tags=["Nirman AI Copilot"])
async def nirman_chat_completions(req: Request):
    """OpenAI-compatible chat completion proxy using Groq Cloud.
    
    Used directly by the Flutter mobile app Copilot with full tool-calling
    and reasoning capabilities.
    """
    body = await req.json()
    messages = body.get("messages", [])
    model = body.get("model", "openai/gpt-oss-120b")
    requested_max_tokens = min(int(body.get("max_tokens", 8000)), 16000)

    _MODEL_CHAIN = [
        "openai/gpt-oss-120b",
        "groq/compound",
        "openai/gpt-oss-20b",
    ]

    if model not in _MODEL_CHAIN:
        _MODEL_CHAIN.insert(0, model)

    settings = get_settings()
    client = _groq_client or (AsyncGroq(api_key=settings.groq_api_key) if settings.groq_api_key else None)

    if not client:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GROQ_API_KEY is not configured on the backend.",
        )

    last_error = None
    for try_model in _MODEL_CHAIN:
        try:
            completion = await client.chat.completions.create(
                model=try_model,
                messages=messages,
                temperature=0.3,
                max_tokens=requested_max_tokens,
            )
            content = completion.choices[0].message.content
            return {
                "choices": [{"message": {"role": "assistant", "content": content}}],
                "response": content,
                "model_used": try_model,
                "status": "success",
            }
        except Exception as exc:
            last_error = exc
            log.warning("Chat completion model %s failed: %s — trying fallback...", try_model, exc)
            continue

    log.error("All AI Copilot models failed: %s", last_error)
    raise HTTPException(status_code=500, detail=f"All models failed: {last_error}")


if __name__ == "__main__":
    import uvicorn
    settings = get_settings()
    uvicorn.run("main:app", host="0.0.0.0", port=settings.port, reload=True)
