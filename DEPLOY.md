# Veloce — Production Deployment Guide

Deploy Veloce on an Ubuntu 24.04 VPS behind Cloudflare DNS (Full Strict SSL), Gunicorn, and Caddy or Nginx, using Supabase PostgreSQL for production data.

## 1. Environment Variables (`.env`)

Set these on the server (never commit `.env`):

| Variable | Example / Production Value |
|---|---|
| `DJANGO_SECRET_KEY` | 50+ char random secret |
| `DJANGO_DEBUG` | `False` |
| `DJANGO_ALLOWED_HOSTS` | `veloce.in,.veloce.in` |
| `SITE_NAME` | `Veloce` |
| `BASE_DOMAIN` | `veloce.in` |
| `DATABASE_URL` | `postgresql://USER:PASS@HOST:5432/postgres?sslmode=require` |
| `PLAN_TRIAL_DAYS` | `3` |
| `PLAN_30D_INTRO_PAISE` | `900` (₹9 first-time 30d offer) |
| `PLAN_30D_PAISE` | `4900` (₹49 regular) |
| `PLAN_60D_PAISE` | `8900` (₹89) |
| `PLAN_120D_PAISE` | `14900` (₹149) |
| `MAX_FREE_GENERATIONS` | `2` |
| `GEMINI_API_KEY` | Your Gemini API key |
| `GEMINI_MODEL` | `gemini-2.5-flash-lite` |
| `RAZORPAY_KEY_ID` | Live Razorpay Key ID (`rzp_live_...`) |
| `RAZORPAY_KEY_SECRET` | Live Razorpay Key Secret |
| `RAZORPAY_WEBHOOK_SECRET` | Webhook secret set in Razorpay Dashboard |
| `TRUSTED_PROXY_COUNT` | `1` (or `2` behind Cloudflare + Nginx) |
| `REDIS_URL` | `redis://127.0.0.1:6379/1` (recommended for multi-worker rate limits) |
| `GEMINI_TIMEOUT_SECONDS` | `30` |
| `DJANGO_SECURE_SSL_REDIRECT` | `True` (default when `DEBUG=False`) |

## 2. Supabase PostgreSQL

1. Create a Supabase project and copy the PostgreSQL connection URI (Session pooler or direct IPv4-compatible URI).
2. Append `?sslmode=require` so `config/settings.py` passes SSL options to `psycopg`.
3. Run migrations and collect static assets:

```bash
cd /srv/veloce
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py check --deploy
```

## 3. Cloudflare DNS & Wildcard SSL

1. Add DNS `A` records pointing to your VPS IP:
   - `@` → `<VPS_IP>` (Proxied)
   - `*` → `<VPS_IP>` (Proxied)
2. Set **SSL/TLS mode** to **Full (strict)**.
3. Install a Cloudflare Origin Certificate covering `veloce.in` and `*.veloce.in` on the VPS (or issue via Caddy DNS-01 challenge).

## 4. Gunicorn systemd Service (`/etc/systemd/system/veloce.service`)

```ini
[Unit]
Description=Veloce Gunicorn Service
After=network.target

[Service]
User=www-data
Group=www-data
WorkingDirectory=/srv/veloce
EnvironmentFile=/srv/veloce/.env
ExecStart=/srv/veloce/.venv/bin/gunicorn config.wsgi:application \
  --bind 127.0.0.1:8000 \
  --workers 3 \
  --timeout 60
Restart=always

[Install]
WantedBy=multi-user.target
```

Enable and start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now veloce
```

## 5. Reverse Proxy (Caddy or Nginx)

### Caddy (`/etc/caddy/Caddyfile`)

```caddyfile
veloce.in, *.veloce.in {
    tls /etc/ssl/cloudflare/origin.pem /etc/ssl/cloudflare/origin.key
    reverse_proxy 127.0.0.1:8000
}
```

### Nginx (`/etc/nginx/sites-available/veloce`)

```nginx
server {
    listen 443 ssl http2;
    server_name veloce.in *.veloce.in;

    ssl_certificate     /etc/ssl/cloudflare/origin.pem;
    ssl_certificate_key /etc/ssl/cloudflare/origin.key;

    client_max_body_size 6m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```

## 6. Razorpay Webhook Setup

1. In Razorpay Dashboard → **Settings → Webhooks**, add:
   - **URL:** `https://<BASE_DOMAIN>/billing/webhook/`
   - **Events:** `payment.captured`, `order.paid`
   - **Secret:** match `RAZORPAY_WEBHOOK_SECRET` in `.env`
2. Verify signature failures return HTTP `400` and duplicate deliveries return HTTP `200` with `{"ok": true, "activated": false}`.

## 7. Daily Cleanup Cron (60-Day Grace Period)

Test first in dry-run mode:

```bash
python manage.py cleanup_expired_portfolios
```

Add daily cron (`crontab -e`):

```cron
15 3 * * * /srv/veloce/.venv/bin/python /srv/veloce/manage.py cleanup_expired_portfolios --apply >> /var/log/veloce-cleanup.log 2>&1
```

Billed portfolios linked to `PaymentOrder` rows are preserved automatically via `PROTECT`.
