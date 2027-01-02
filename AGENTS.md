# Project Context — Veloce

## Product Goal
Veloce lets users upload a PDF resume or enter project details, describe their preferred style, preview a live portfolio, and pay a small UPI micro-fee (30 or 90 days) to publish on `<slug>.veloce.in`. Links auto-expire until renewed, and every public portfolio includes a non-removable "Built with Veloce" footer (`?ref=<slug>`).

## Locked Stack & Rules
- Django 6.1.4 (Python 3.13 locally; 3.12+ supported), SQLite locally, PostgreSQL (Supabase) in production.
- Local dev environment: Windows PowerShell using `.venv\Scripts\python.exe`.
- AI: `google-genai` SDK + Pydantic v2 structured JSON outputs only. Never let LLMs output raw HTML/CSS/JS.
- Payments: Razorpay Python SDK (UPI orders + signed webhooks with `transaction.atomic()` and `select_for_update()`).
- Pricing & Limits (from `.env`): `PLAN_TRIAL_DAYS=3`, `PLAN_30D_INTRO_PAISE=900`, `PLAN_30D_PAISE=4900`, `PLAN_60D_PAISE=8900`, `PLAN_120D_PAISE=14900`, `MAX_FREE_GENERATIONS=2`.
- Keep views thin; put logic in `services.py` and validation in `models.py`/`schemas.py`. Keep functions under 30 lines with type hints and 1-line docstrings.
- Humanized, minimal, mobile-first UI: no neon/purple gradients, no emojis in headings/buttons, no AI buzzwords ("elevate", "unleash", "delve", "cutting-edge", "seamless", "game-changer").
- Work strictly one chunk at a time from `ROADMAP.md`. Run `.venv\Scripts\python.exe manage.py check` and tests after every chunk.
