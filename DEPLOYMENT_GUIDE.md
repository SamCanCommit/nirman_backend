# Nirman Enterprises Mobile Backend — Cloud & Domain Deployment Guide

This guide details how to take the standalone **`nirman_mobile_backend`** bundle, push it to **GitHub**, host it on any cloud provider with a **custom domain (HTTPS)**, and connect your **Flutter Android APK** so users can use the app from anywhere without needing your local computer or Wi-Fi.

---

## 🏗️ 1. Architecture Overview

```
┌────────────────────────────────────────────────────────┐
│             Android Phone (Nirman APK)                │
│             Connected to 4G / 5G / Any Wi-Fi           │
└──────────────────────────┬─────────────────────────────┘
                           │ HTTPS Requests
                           ▼
┌────────────────────────────────────────────────────────┐
│     Your Custom Domain: api.nirman.yourdomain.com      │
│          (Hosted on Render / Railway / VPS)            │
│         FastAPI Cloud Service (nirman_mobile_backend)  │
└──────────────┬──────────────────────────┬──────────────┘
               │                          │
               ▼                          ▼
┌──────────────────────────────┐  ┌──────────────────────────────┐
│       Supabase Cloud         │  │       Groq AI Cloud          │
│   (PostgreSQL / Auth / Data) │  │ (openai/gpt-oss-120b & Vision)│
└──────────────────────────────┘  └──────────────────────────────┘
```

---

## 📦 2. Bundle Structure (`nirman_mobile_backend`)

The **`nirman_mobile_backend`** folder has been created specifically for this purpose. It contains only the essential mobile backend services:

```text
nirman_mobile_backend/
├── main.py                     # FastAPI application & Groq AI copilot proxy
├── nirman/
│   ├── config.py               # Cloud environment variable reader
│   ├── supabase_client.py      # Thread-safe Supabase connection
│   ├── routers/
│   │   ├── materials.py        # Material CRUD & price calculation
│   │   ├── inventory.py        # Stock ledger & emergency overrides
│   │   ├── vendors.py          # Vendors & rate cards
│   │   ├── contractors.py      # Contractor work logs & running bills
│   │   ├── estimations.py      # Blueprint takeoff parser
│   │   └── admin.py            # Admin summary & audit metrics
│   └── services/
│       ├── pdf_service.py      # PO & Takeoff PDF generation (ReportLab)
│       └── vision_service.py   # Groq Vision drawing analysis (Qwen 27B)
├── supabase/                   # All Supabase database schemas & connectivity
│   ├── schema.sql              # Consolidated complete production SQL schema
│   └── migrations/             # All versioned database migrations
├── requirements.txt            # Minimal cloud dependencies (FastAPI, Groq, Supabase, ReportLab)
├── Dockerfile                  # Container definition for Docker/Kubernetes/Fly.io
├── docker-compose.yml          # Local container testing & VPS deployment
├── render.yaml                 # 1-click deployment blueprint for Render.com
├── Procfile                    # Railway / Heroku process definition
├── test_backend.py             # Pre-deployment self-diagnostic script
├── .env.example                # Configuration template
├── .gitignore                  # Prevents committing secrets
└── README.md
```

---

## 🚀 3. Step-by-Step Workflow

### Step 1: Verify Locally

Before pushing, verify that all backend services connect properly to Supabase and Groq:

```cmd
cd c:\ConstructOS\Construct-OS-main\nirman_mobile_backend
python test_backend.py
```
*You should see `[OK] Supabase connected successfully!` and `DIAGNOSTIC PASSED`.*

---

### Step 2: Push to a New GitHub Repository

1. Go to [GitHub.com](https://github.com) and click **New Repository**.
2. Name it (e.g., `nirman-mobile-backend`).
3. Set visibility to **Private** (recommended to protect business logic).
4. Do **not** initialize with README or .gitignore (they are already included).
5. Run the following commands in your terminal:

```bash
cd c:\ConstructOS\Construct-OS-main\nirman_mobile_backend

git init
git add .
git commit -m "Initial commit of Nirman Mobile Cloud Backend"
git branch -M main
git remote add origin https://github.com/<YOUR-GITHUB-USERNAME>/nirman-mobile-backend.git
git push -u origin main
```

---

### Step 3: Deploy on a Cloud Provider

You can deploy on **Render.com** (easiest & free/low-cost) or **Railway.app**:

#### Option A: Deploy on Render.com (Recommended)
1. Sign in to [Render.com](https://render.com) with GitHub.
2. Click **New +** → **Web Service**.
3. Select your repository: `nirman-mobile-backend`.
4. Configure the settings:
   - **Name**: `nirman-mobile-api`
   - **Environment**: `Python 3`
   - **Region**: Choose closest to your users (e.g., Singapore or Frankfurt).
   - **Branch**: `main`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn main:app --host 0.0.0.0 --port $PORT`
5. Scroll down to **Environment Variables** and add:
   | Key | Value |
   |---|---|
   | `SUPABASE_URL` | `https://mpzncrshicipmfdswfqe.supabase.co` |
   | `SUPABASE_SERVICE_ROLE_KEY` | *(Your Supabase Service Role Key from `.env`)* |
   | `GROQ_API_KEY` | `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` |
   | `PYTHON_VERSION` | `3.11.9` |
6. Click **Create Web Service**. Render will automatically build and start the server.
7. Once live, Render gives you an onrender URL: `https://nirman-mobile-api.onrender.com`.

---

#### Option B: Deploy on Railway.app
1. Go to [Railway.app](https://railway.app) and click **New Project** → **Deploy from GitHub repo**.
2. Select `nirman-mobile-backend`.
3. Under **Variables**, add `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, and `GROQ_API_KEY`.
4. Under **Settings**, click **Generate Domain** or add your custom domain.

---

### Step 4: Attach Your Custom Domain

To use your own domain (e.g., `api.nirman.yourdomain.com`):

1. In **Render** (or Railway):
   - Navigate to your Web Service → **Settings** → **Custom Domains**.
   - Click **Add Custom Domain** and enter `api.nirman.yourdomain.com`.
2. In your **DNS Provider** (Cloudflare, GoDaddy, Namecheap, etc.):
   - Add a **CNAME** record:
     - **Name / Host**: `api.nirman` (or `api`)
     - **Target / Value**: `nirman-mobile-api.onrender.com` (provided by Render)
     - **Proxy status**: DNS Only (or Proxied if using Cloudflare)
3. Render automatically provisions a free **Let's Encrypt SSL certificate**.
4. Within 2–5 minutes, test your domain in your browser or curl:
   ```bash
   curl https://api.nirman.yourdomain.com/health
   ```
   *Expected Response:*
   ```json
   {"status":"healthy","database":"configured","ai_copilot":"available"}
   ```

---

### Step 5: Build Flutter APK Pointing to Your Domain

Now that your backend is live on your domain, build the Android APK with your domain base URL:

#### Using Command Line:
```bash
cd c:\ConstructOS\Construct-OS-main\mobile\NirmanEnterprises\mobile_app
flutter build apk --release --dart-define=NIRMAN_API_BASE=https://api.nirman.yourdomain.com
```

#### Using the Automated Batch Script:
A preconfigured script has been created for you in the repository:
```cmd
c:\ConstructOS\Construct-OS-main\build_android_domain.bat
```
*(It prompts you to type or paste your domain, e.g. `https://api.nirman.yourdomain.com`, then builds the production APK ready for install).*

The resulting APK will be located at:
`mobile\NirmanEnterprises\mobile_app\build\app\outputs\flutter-apk\app-release.apk`

---

## ✅ 4. Verification Checklist

1. **Health Check**: Open `https://api.nirman.yourdomain.com/health` in any browser — it should return HTTP 200 `healthy`.
2. **Interactive Docs**: Open `https://api.nirman.yourdomain.com/docs` to test endpoints visually.
3. **Mobile App**:
   - Install the APK on any mobile device (no Wi-Fi connection to PC needed).
   - Sign up / Log in (connects to Supabase).
   - Add a material or record a stock transaction (connects to your hosted backend).
   - Open Nirman AI Copilot (connects to Groq through your domain).
