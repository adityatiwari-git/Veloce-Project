# Veloce

**Veloce** is a lightweight web platform that turns a resume (PDF) or manual project notes into a live personal portfolio on a custom subdomain (`username.veloce.in`) in minutes—without buying a domain or setting up hosting.

## How It Works

1. **Upload & Describe:** Users sign in, pick a subdomain slug, upload their PDF resume (or enter details manually), and write a short style prompt.
2. **Structured AI Generation:** Gemini extracts the resume into a validated Pydantic `SiteConfig` JSON object (never raw AI-generated HTML).
3. **Preview & Tweak:** Users preview their portfolio privately, switch between clean themes (`Minimal`, `Bento`, `Editorial`), edit text inline, and regenerate within the free cap (`MAX_FREE_GENERATIONS`, default `2`).
4. **Pay via UPI & Go Live:** Users pay a small UPI micro-fee via Razorpay for 1-month (`PLAN_30D_PAISE`, default `900`) or 3-month (`PLAN_90D_PAISE`, default `1900`) validity. A signed webhook activates the subdomain instantly.
5. **Auto-Expiry & Viral Loop:** Expired links automatically switch to a paused screen until renewed. Every live portfolio includes a `Built with Veloce` footer linking back to the main site with `?ref=<slug>`.

## Tech Stack

- **Backend:** Python 3.12+, Django 6.1.4
- **Database:** SQLite (local dev) / PostgreSQL via Supabase (production)
- **AI & Validation:** `google-genai` SDK + Pydantic v2
- **Payments:** Razorpay Python SDK (UPI + signed webhooks)
- **Routing:** Django subdomain middleware (`*.lvh.me:8000` locally, Cloudflare wildcard SSL in production)

## Project Structure

```text
veloce/
├── config/                  # Django settings, root URLs, subdomain URLs
├── apps/
│   ├── portfolios/          # Portfolio model, subdomain middleware, AI service, views
│   └── billing/             # PaymentOrder model, Razorpay checkout, signed webhooks
├── templates/
│   ├── builder/             # Landing page, upload form, private preview
│   └── themes/              # minimal.html, bento.html, editorial.html, _viral_footer.html
├── ROADMAP.md               # 10-chunk build & optimize tracker
├── requirements.txt
└── manage.py
```

## Quick Local Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env         # Review local keys (BASE_DOMAIN=lvh.me, SITE_NAME=Veloce)
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

- **Main site & Admin:** `http://lvh.me:8000` / `http://lvh.me:8000/admin`
- **Test live subdomain:** `http://<slug>.lvh.me:8000`
