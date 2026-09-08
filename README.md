# Nirman Enterprises — Mobile Cloud Backend

This is the standalone, lightweight FastAPI backend powering the **Nirman Enterprises Mobile Application** (Powered by ConstructOS). It is designed to be hosted on any cloud provider with your custom domain, maintaining permanent 24/7 connectivity with **Supabase** and **Groq AI Cloud**.

---

## 🌟 Included Services & Endpoints

- **Materials & Inventory**:
  - `GET /api/v1/materials/list` — Real-time material inventory with live calculated tax & prices.
  - `POST /api/v1/materials/create` — Add new construction materials.
  - `PATCH /api/v1/materials/{id}` — Update material rates, thresholds, and suppliers.
  - `POST /api/v1/inventory/transaction` — Inward purchases, outward dispatches, site stock transfers.
- **Vendors & Contractors**:
  - `GET /api/v1/vendors/list` & `POST /api/v1/vendors/create` — Manage vendors & negotiated rate cards.
  - `POST /api/v1/vendors/po/pdf` — Generates formatted PDF Purchase Orders via ReportLab.
  - `GET /api/v1/contractors/list` & `POST /api/v1/contractors/running-bill` — Contractor running bills & audit.
- **AI Copilot & Drawing Estimations**:
  - `POST /api/v1/chat/completions` — OpenAI-compatible Copilot chat proxy powered by **`openai/gpt-oss-120b`**.
  - `POST /api/v1/estimations/parse-plan` — Blueprint takeoff extraction using **`qwen/qwen3.6-27b`** vision.
  - `POST /api/v1/estimations/takeoff/pdf` — PDF takeoff report generation.
- **Monitoring & Probes**:
  - `GET /health` & `GET /` — Production health check probes for zero-downtime hosting.
  - `GET /docs` — Interactive Swagger OpenAPI UI.

- **Database & Supabase Connectivity**:
  - Direct PostgreSQL queries & triggers via Supabase Python SDK.
  - Complete SQL schemas & migrations in `supabase/` (`schema.sql` and `migrations/`).

---

## 🚀 Quick Local Start

```bash
# 1. Create a virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Verify connectivity
python test_backend.py

# 4. Start the server
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

---

## 📦 Push to GitHub & Deploy to Domain

```bash
git init
git add .
git commit -m "Initial commit of Nirman Mobile Cloud Backend"
git branch -M main
git remote add origin https://github.com/<YOUR_USERNAME>/nirman-mobile-backend.git
git push -u origin main
```

See [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) for full cloud hosting and custom domain DNS setup.
