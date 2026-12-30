# Veloce

**Veloce** turns a PDF resume (or manual project notes) into a live personal portfolio on a custom subdomain (`username.veloce.in`) without buying a domain or setting up hosting.

- **AI outputs structured JSON only:** Gemini parses PDFs in memory into a validated Pydantic v2 `SiteConfig` object (never raw HTML, CSS, or JavaScript).
- **Four mobile-first themes:** `Minimal`, `Bento`, `Editorial`, and `Researcher`. Every live portfolio keeps a subtle non-removable `Built with Veloce` footer (`?ref=<slug>`).
- **One-time UPI plans:** 30-day (`PLAN_30D_PAISE=900`) and 90-day (`PLAN_90D_PAISE=1900`) windows via Razorpay with signed, idempotent webhooks.

## Windows PowerShell Setup

```powershell
python -m venv .venv
.venv\Scripts\pip.exe install -r requirements.txt
Copy-Item .env.example .env
.venv\Scripts\python.exe manage.py migrate
.venv\Scripts\python.exe manage.py createsuperuser
.venv\Scripts\python.exe manage.py seed_demo_portfolios
.venv\Scripts\python.exe manage.py runserver
```

## Verification Commands

```powershell
.venv\Scripts\python.exe manage.py check
.venv\Scripts\python.exe manage.py check --deploy
.venv\Scripts\python.exe manage.py test
.venv\Scripts\python.exe manage.py collectstatic --noinput
.venv\Scripts\python.exe manage.py cleanup_expired_portfolios
```

## Local URLs (after `seed_demo_portfolios` + `runserver`)

- **Landing / Builder / Dashboard:** `http://lvh.me:8000/`, `/create/`, `/dashboard/`
- **Auth:** `/auth/signup/`, `/auth/login/`, `/auth/logout/` (POST only)
- **Staff Analytics & Admin:** `http://lvh.me:8000/ops/analytics/`, `http://lvh.me:8000/admin/`
- **Legal & Health:** `/privacy/`, `/terms/`, `/offline/`, `/health/`
- **Demo subdomains:**
  - `http://demo-live.lvh.me:8000/` (200 — Minimal)
  - `http://demo-bento.lvh.me:8000/` (200 — Bento)
  - `http://demo-editorial.lvh.me:8000/` (200 — Editorial)
  - `http://demo-researcher.lvh.me:8000/` (200 — Researcher)
  - `http://demo-expired.lvh.me:8000/` (410 — paused)
  - `http://demo-suspended.lvh.me:8000/` (403 — unavailable)

## Route Map

| Route | Purpose |
|---|---|
| `/` | Landing page (also captures `?ref=<slug>`) |
| `/auth/signup/`, `/auth/login/`, `/auth/logout/` | Session auth (POST-only logout) |
| `/create/`, `/api/check-slug/` | PDF upload or manual builder + slug check API |
| `/dashboard/`, `/portfolio/<id>/delete/` | Owner dashboard + protected delete |
| `/preview/<id>/`, `/render/`, `/theme/`, `/edit/`, `/regenerate/` | Owner-only preview, theme switch, inline JSON editor, PDF regen |
| `/billing/checkout/<id>/`, `/verify/`, `/webhook/`, `/history/` | Razorpay UPI checkout, signed webhook, receipts |
| `/billing/dev-complete/<id>/` | Local-only test payment (404 when `DEBUG=False` or keys set) |
| `/ops/analytics/` | Staff-only funnel, AI error rate, revenue, top referrals |
| `/privacy/`, `/terms/`, `/offline/`, `/health/` | Legal, PWA offline fallback, uptime check |
| `<slug>.<BASE_DOMAIN>/` | Public portfolio (or 404/410/403 status gate) |

## Environment Variables (`.env`)

| Variable | Default | Notes |
|---|---|---|
| `DJANGO_SECRET_KEY` | placeholder | Required random secret in production |
| `DJANGO_DEBUG` | `True` | Set `False` in production |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Add prod domain |
| `SITE_NAME` | `Veloce` | Brand string used across templates |
| `BASE_DOMAIN` | `lvh.me` | `veloce.in` in production |
| `DATABASE_URL` | empty | Leave blank for SQLite; Supabase Postgres URI in prod |
| `PLAN_30D_PAISE` | `900` | 30-day price in paise (₹9) |
| `PLAN_90D_PAISE` | `1900` | 90-day price in paise (₹19) |
| `MAX_FREE_GENERATIONS` | `2` | Free AI generations per portfolio |
| `GEMINI_API_KEY` | empty | Optional locally when using Manual Entry |
| `GEMINI_MODEL` | `gemini-2.5-flash-lite` | Configurable Gemini model ID |
| `RAZORPAY_KEY_ID` | empty | Leave empty locally for dev test payment fallback |
| `RAZORPAY_KEY_SECRET` | empty | Checkout HMAC secret |
| `RAZORPAY_WEBHOOK_SECRET` | empty | Raw webhook HMAC secret |

See [DEPLOY.md](DEPLOY.md) for production hosting and [ANDROID_WEBVIEW.md](ANDROID_WEBVIEW.md) for the Android 16 (API 36) shell guide.
