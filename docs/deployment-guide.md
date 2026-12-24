# Cloud Deployment Guide — Render / Railway (FastAPI ML) + Vercel (PWA)

VoltSense can run either as a unified single-container service (`./scripts/start_server.sh` or [`Dockerfile`](../Dockerfile)) or split across free cloud tiers:

1. **FastAPI + 7-Module ML Worker** on **Render** ([`render.yaml`](../render.yaml)) or **Railway** ([`Dockerfile`](../Dockerfile), [`railway.json`](../railway.json)) — runs the `scikit-learn` analytics loop, autonomous ESP32 OLED label sync worker, PBKDF2/HMAC admin authentication gate, relay safety lock, and switch audit log.
2. **React + TypeScript Web Dashboard & Android PWA** on **Vercel** ([`frontend/vercel.json`](../frontend/vercel.json)) — serves the static asset bundle over global HTTPS (enabling standalone Android PWA installation via Chrome).

---

## 1. Deploy FastAPI + ML Worker (Render or Railway)

### Option A: Render Blueprint (`render.yaml`)
1. Open **Render Dashboard -> New -> Blueprint** and connect `github.com/azazarfin/voltsense`.
2. Render automatically provisions `voltsense-ml-api` from [`render.yaml`](../render.yaml):
   - **Build Command:** `pip install --upgrade pip && pip install -r backend/requirements.txt`
   - **Start Command:** `uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port $PORT`
   - **Health Check:** `/api/health`
   - **Thread Caps:** `OMP_NUM_THREADS=1`, `OPENBLAS_NUM_THREADS=1` (keeps memory and CPU footprint minimal on 0.1-vCPU containers).
3. Supply a strong **`ADMIN_PASSWORD`** when prompted (`AUTH_SECRET_KEY` is auto-generated).
4. Copy the live service URL (e.g., `https://voltsense-ml-api.onrender.com`).

> **Keep-Warm Monitor (Render Free Tier):** Free Render web instances sleep after 15 minutes of zero inbound HTTP traffic. Point an external 5-minute uptime check (e.g., UptimeRobot or Cron-Job.org) at `GET https://<your-backend>/api/health` so the background ESP32 OLED sync loop stays continuously active.

### Option B: Railway (`Dockerfile`)
1. Open **Railway -> New Project -> Deploy from GitHub Repo** and select `azazarfin/voltsense`.
2. Configure environment variables under **Variables**:
   - `ADMIN_USERNAME` = `admin`
   - `ADMIN_PASSWORD` = `<strong-custom-password>`
   - `AUTH_SECRET_KEY` = `<random-64-char-hex-secret>`
   - `FIREBASE_URL` = `https://smart-power-monitor-de0fc-default-rtdb.asia-southeast1.firebasedatabase.app`
3. Generate a public HTTPS domain under **Settings -> Networking**.

---

## 2. Deploy Dashboard & Android PWA on Vercel

1. Open **Vercel -> Add New -> Project** and import `azazarfin/voltsense`.
2. Set **Root Directory** to `frontend`.
3. Add **Environment Variables**:
   - `VITE_API_BASE_URL` = `https://<your-render-or-railway-backend-url>` *(no trailing slash)*
   - `VITE_FIREBASE_DATABASE_URL` = `https://smart-power-monitor-de0fc-default-rtdb.asia-southeast1.firebasedatabase.app`
4. Deploy, then set `CORS_ORIGINS=https://<your-vercel-domain>` on Render/Railway to restrict cross-origin API access to your frontend domain.

---

## 3. Post-Deploy Verification

1. Visit the Vercel HTTPS URL and confirm the **Administrator sign-in gate** blocks unauthenticated access.
2. Sign in -> open **Admin** -> toggle **Relay safety lock** (`HTTP 423 Locked` enforced server-side on `POST /api/control`) and verify entries in the **Recent switch & security audit log**.
3. On Android Chrome, tap **Install** in the header bar to install VoltSense as a standalone PWA.
