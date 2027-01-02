# Veloce

**Veloce** turns a PDF resume (or manual project notes) into a live personal portfolio on a custom subdomain (`username.veloce.in`) without buying a domain or setting up hosting.

- **AI outputs structured JSON only:** Gemini parses PDFs in memory into a validated Pydantic v2 `SiteConfig` object (never raw HTML, CSS, or JavaScript).
- **Four mobile-first themes:** `Minimal`, `Bento`, `Editorial`, and `Researcher`. Every live portfolio keeps a subtle non-removable `Built with Veloce` footer (`?ref=<slug>`).
- **Login-gated free trial + intro offer + UPI plans:** 3-day free trial (`PLAN_TRIAL_DAYS=3`, 1 portfolio per account), **first-time 30-day intro offer (`₹9`, reg. `₹49`)**, plus one-time 30-day (`₹49`), 60-day (`₹89`), and 120-day (`₹149`) Razorpay UPI passes.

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
| `/preview/<id>/`, `/render/`, `/theme/`, `/design/`, `/edit/`, `/regenerate/` | Owner-only studio preview, theme/design switch, visual/JSON editor, PDF regen |
| `/billing/checkout/<id>/`, `/verify/`, `/webhook/`, `/history/` | Razorpay UPI checkout, signed webhook, receipts |
| `/billing/dev-complete/<id>/` | Local-only test payment (404 when `DEBUG=False` or keys set) |
| `/ops/analytics/` | Staff-only funnel, AI error rate, revenue, top referrals |
| `/privacy/`, `/terms/`, `/offline/`, `/sw.js`, `/health/` | Legal, standalone offline page, root service worker, DB-probing uptime check |
| `<slug>.<BASE_DOMAIN>/` | Public portfolio (or 404/410/403 status gate + `robots.txt`) |

## Environment Variables (`.env`)

| Variable | Default | Notes |
|---|---|---|
| `DJANGO_SECRET_KEY` | placeholder | Required 32+ char random secret in production |
| `DJANGO_DEBUG` | `True` | Set `False` in production |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Add prod domain (no `*` in prod) |
| `TRUSTED_PROXY_COUNT` | `0` (`1` prod) | Right-side `X-Forwarded-For` proxy hops for rate limits |
| `SITE_NAME` | `Veloce` | Brand string used across templates |
| `BASE_DOMAIN` | `lvh.me` | Local routing domain; set to your real domain in production |
| `DISPLAY_DOMAIN` | `veloce.in` (dev) | Public domain shown in UI copy (update when you buy your domain) |
| `DATABASE_URL` | empty | Required Postgres URI in prod; blank uses SQLite locally |
| `REDIS_URL` | empty | Required shared Redis URL in production; optional locally |
| `PLAN_TRIAL_DAYS` | `3` | Free trial length in days (1 per account) |
| `PLAN_30D_INTRO_PAISE` | `900` | First-time buyer 30-day intro price in paise (₹9, once per account) |
| `PLAN_30D_PAISE` | `4900` | Regular Starter 30-day price in paise (₹49) |
| `PLAN_60D_PAISE` | `8900` | Growth 60-day price in paise (₹89) |
| `PLAN_120D_PAISE` | `14900` | Season Pass 120-day price in paise (₹149) |
| `MAX_FREE_GENERATIONS` | `2` | Free AI generations per portfolio |
| `GEMINI_API_KEY` | empty | Optional locally when using Manual Entry |
| `GEMINI_MODEL` | `gemini-2.5-flash-lite` | Configurable Gemini model ID |
| `GEMINI_TIMEOUT_SECONDS` | `30` | HTTP timeout for Gemini requests |
| `PAYMENTS_ENABLED` | `False` | Explicit paid-checkout opt-in; requires live keys, support and recovery mail in production |
| `DATABASE_URL_UNPOOLED` | empty | Neon direct PostgreSQL URL for migrations via `--settings=config.migration_settings` |
| `ACCOUNT_EMAIL_ENABLED` | `False` | Verified private recovery addresses and password reset; configure email delivery first |
| `EMAIL_DELIVERY` | `smtp` | Set `brevo` for transactional HTTPS API |
| `BREVO_API_KEY` | empty | Server-only Brevo transactional API credential |
| `SUPPORT_EMAIL` | `veloce.page@gmail.com` | Monitored commercial support address |
| `RAZORPAY_KEY_ID` | empty | Leave all 3 empty locally for dev test payment fallback |
| `RAZORPAY_KEY_SECRET` | empty | Checkout HMAC secret |
| `RAZORPAY_WEBHOOK_SECRET` | empty | Raw webhook HMAC secret |
| `ALLOW_LOCAL_DEV_PAYMENTS` | `True` (dev only) | Ignored when `DEBUG=False` or Razorpay keys are set |

See [DEPLOY.md](DEPLOY.md) for production hosting and [ANDROID_WEBVIEW.md](ANDROID_WEBVIEW.md) for the Android 16 (API 36) shell guide.

## Commercial release checks

The release workflow runs Django tests on SQLite and PostgreSQL with Redis, checks migration consistency, production configuration, static asset collection, JavaScript syntax, and dependencies. Do not enable live payments before CI, recovery mail, staging checkout, webhook capture, support, and backups are verified. See [DEPLOY.md](DEPLOY.md) for the full domain-to-VPS runbook.
