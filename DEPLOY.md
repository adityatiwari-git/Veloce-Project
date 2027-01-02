# Veloce — commercial deployment runbook

This is a Django/Gunicorn application, not a static site. Netlify can host a static marketing site, but does not natively run this Django WSGI application; choose a Python-capable web service or VPS for the app. It needs persistent PostgreSQL, a shared Redis cache, and HTTPS for the apex domain **and every first-level portfolio subdomain**. Use a Hostinger VPS (or a comparable Linux VPS), not ordinary shared web hosting. Do not enable live paid checkout until the launch gates below are complete.

## 0. Before buying anything

- Review the release PR and require passing SQLite, PostgreSQL/Redis, migration, static asset, and dependency-audit CI jobs. If a job cannot run, do not treat it as passed.
- Choose a brand/domain after checking registrar availability, yearly renewal price, and possible naming conflicts. `veloce.in` is an example, not a claim of ownership or availability. A different domain works without source changes. Set `BASE_DOMAIN` and `DISPLAY_DOMAIN` to the actual registered apex domain.
- Buy the domain at Hostinger or GoDaddy. Registrar and hosting provider can be different. Avoid paying for shared web hosting or unnecessary SSL add-ons; this architecture uses Cloudflare TLS plus a VPS.
- Use a separate staging database and test credentials first; never use production customer data for tests. Keep payments disabled on the public deployment until all gates are met.

## 1. Buy and provision hosting

1. Register your chosen domain through Hostinger or GoDaddy. Verify the contact email, enable two-factor authentication, auto-renewal if desired, and keep the registrar recovery details safe.
2. Provision a Linux VPS with Ubuntu 24.04 LTS, at least 1 vCPU and 4 GB RAM to begin. Choose an India/nearby region if the initial customers are in India. Start small; scale only after observing resource usage.
3. In the VPS panel, configure an SSH public key and limit SSH to your own IP or a secure administrative access method. Save the public IPv4 address. Do not expose PostgreSQL, Redis, Gunicorn, or the Django development server to the internet.

On the VPS using your administrative SSH account:

```bash
sudo apt update
sudo apt upgrade -y
sudo apt install -y python3 python3-venv python3-pip git nginx redis-server postgresql-client ca-certificates curl
sudo systemctl enable --now redis-server nginx
sudo redis-cli ping
sudo adduser --system --group --home /srv/veloce --shell /usr/sbin/nologin veloce
sudo -u veloce git clone --branch master --single-branch https://github.com/adityatiwari-git/Veloce-Project.git /srv/veloce/app
sudo -u veloce python3 -m venv /srv/veloce/app/.venv
sudo -u veloce /srv/veloce/app/.venv/bin/python -m pip install -r /srv/veloce/app/requirements.txt
```

Clone `master` only after the release PR is reviewed and merged. If the repository is made private, install a read-only GitHub deploy key for the service user instead of putting a personal token into shell history. Use the Python version supported by Django 6.1; Ubuntu 24.04 ships Python 3.12.

## 2. PostgreSQL and Redis

1. Use the dedicated Neon Veloce project, with separate `staging` and `production` branches. Copy the pooled PostgreSQL URI into `DATABASE_URL` and the direct (non-pooler) URI into `DATABASE_URL_UNPOOLED`. Use `sslmode=require` or `verify-full`. Never share these credentials. Run migrations against the direct URI with `python manage.py migrate --settings=config.migration_settings --noinput`; test staging first. The initial dedicated Veloce staging and production branches were bootstrapped in January 2027 from a fresh Django-migrated PostgreSQL 17 CI database (27 migrations, 16 tables, no user/portfolio/payment rows). Re-run the migration command on the chosen environment before serving traffic to confirm the current release has no unapplied migrations.
2. Create a dedicated Upstash Redis database for each environment. Copy the TCP TLS `rediss://` URL, not the REST URL, into `REDIS_URL`. Do not share production rate-limit counters with staging. Monitor the free request quota, disable eviction of rate-limit keys, and verify cache reads/writes. Shared Redis is mandatory in production; local Redis is still supported on a secured VPS.
3. Create backups before launch and before every migration. Store encrypted DB exports outside the VPS and test restoring into a separate database. Review Neon backup features and retention at the plan you select. Database access is highly privileged; never put the connection URI in browser JS or GitHub.

## 3. Environment configuration

```bash
sudo -u veloce cp /srv/veloce/app/.env.example /srv/veloce/app/.env
sudo chmod 600 /srv/veloce/app/.env
openssl rand -hex 48
sudoedit /srv/veloce/app/.env
```

Replace placeholders with real values; do not commit `.env`, publish logs containing credentials, or paste secrets into support chats. The production environment should include:

```dotenv
DJANGO_DEBUG=False
DJANGO_SECRET_KEY=REPLACE_WITH_THE_GENERATED_RANDOM_SECRET
DJANGO_ALLOWED_HOSTS=example.com,.example.com
DJANGO_CSRF_TRUSTED_ORIGINS=https://example.com
DJANGO_SECURE_SSL_REDIRECT=True
BASE_DOMAIN=example.com
DISPLAY_DOMAIN=example.com
SITE_NAME=Veloce
SUPPORT_EMAIL=veloce.page@gmail.com
ACCOUNT_EMAIL_ENABLED=False
EMAIL_DELIVERY=brevo
BREVO_API_KEY=
SMTP_HOST=
SMTP_PORT=587
SMTP_USER=
SMTP_PASSWORD=
SMTP_USE_TLS=True
SMTP_USE_SSL=False
DEFAULT_FROM_EMAIL=
TRUSTED_PROXY_COUNT=1
DATABASE_URL=postgresql://USER:PASSWORD@POOLED_HOST:5432/DATABASE?sslmode=require
DATABASE_URL_UNPOOLED=postgresql://USER:PASSWORD@DIRECT_HOST:5432/DATABASE?sslmode=require
REDIS_URL=rediss://default:PASSWORD@UPSTASH_HOST:6379
PLAN_TRIAL_DAYS=3
PLAN_30D_INTRO_PAISE=900
PLAN_30D_PAISE=4900
PLAN_60D_PAISE=8900
PLAN_120D_PAISE=14900
MAX_FREE_GENERATIONS=2
AI_FREE_DAILY_ATTEMPTS=2
AI_PAID_DAILY_ATTEMPTS=10
AI_IP_DAILY_ATTEMPTS=20
AI_GLOBAL_DAILY_ATTEMPTS=200
GEMINI_API_KEY=
GEMINI_MODEL=gemini-2.5-flash-lite
GEMINI_TIMEOUT_SECONDS=30
PAYMENTS_ENABLED=False
RAZORPAY_KEY_ID=
RAZORPAY_KEY_SECRET=
RAZORPAY_WEBHOOK_SECRET=
ALLOW_LOCAL_DEV_PAYMENTS=False
```

Purchase plans and generation limits are preserved. The configurable rolling 24-hour AI attempt limits protect against model API costs and account abuse; adjust them after measuring pilot usage. If you enable AI, configure provider quotas/budget alerts, and verify actual Gemini processing, privacy and retention terms before accepting customer CVs. Manual entry works without a Gemini key. Supply a monitored business support email before live payment activation.

Configure Brevo transactional email over HTTPS: verify a Veloce sender and authenticate the registered sending domain with its DNS records; set `EMAIL_DELIVERY=brevo` and add the API credential only in your hosting provider's secret environment. SMTP remains an alternative on hosts with outbound SMTP access. Set the verified sender in `DEFAULT_FROM_EMAIL`, enable `ACCOUNT_EMAIL_ENABLED=True`, and test verification, expired/replayed links, and password resets with real test inboxes. Paid checkout requires recovery email verification; verified recovery addresses stay private. Establish a secure support process for changing a verified address.

If updating an existing database, inspect duplicate nonblank Razorpay payment IDs before the new uniqueness migration:

```sql
SELECT razorpay_payment_id, COUNT(*) FROM billing_paymentorder WHERE razorpay_payment_id <> '' GROUP BY razorpay_payment_id HAVING COUNT(*) > 1;
```

Resolve duplicates by reconciling provider records, not blindly deleting financial rows. Run deployment checks with the actual environment:

```bash
cd /srv/veloce/app
sudo -u veloce .venv/bin/python manage.py check --deploy --fail-level WARNING
sudo -u veloce .venv/bin/python manage.py makemigrations --check --dry-run
sudo -u veloce .venv/bin/python manage.py migrate --settings=config.migration_settings --noinput
sudo -u veloce .venv/bin/python manage.py collectstatic --noinput
sudo -u veloce .venv/bin/python manage.py createsuperuser
sudo -u veloce .venv/bin/python manage.py cleanup_expired_portfolios
```

Do not seed demo data in production or run tests against the production database. Use separate SQLite/staging PostgreSQL for tests.

## 4. Cloudflare DNS and HTTPS for wildcard subdomains

1. Create a Cloudflare account, onboard the registered apex domain using the full DNS setup, and choose a suitable plan. Recreate existing email/verification DNS records before changing nameservers.
2. Copy the two assigned Cloudflare nameservers. Hostinger: **Domains → DNS/Nameservers → Change nameservers**. GoDaddy: **Domain Portfolio → domain → DNS → Nameservers → Change Nameservers → I'll use my own nameservers**. Enter both and save. Wait until the Cloudflare zone is active.
3. In Cloudflare DNS add these **proxied** records (orange cloud):

| Type | Name | Target |
|---|---|---|
| A | `@` | VPS public IPv4 |
| A | `*` | VPS public IPv4 |
| CNAME | `www` | apex domain |

   The wildcard is essential: new portfolios get a subdomain automatically without new DNS records. There is no separate domain purchase for individual users. Keep MX and email records DNS-only and configure them using the mail provider's instructions.
4. Under SSL/TLS → Origin Server, create a Cloudflare Origin CA certificate covering `example.com` and `*.example.com`. Save its certificate and private key securely on the VPS; never commit either. Install them before setting SSL/TLS encryption to **Full (strict)**. Keep proxied records enabled: the Origin CA certificate is not publicly trusted when directly browsing to the origin. Cloudflare Universal SSL covers first-level subdomains in the full DNS configuration; deeper tenant labels are not supported.
5. In Cloudflare do not enable “Cache Everything” for HTML or API responses. Bypass cache except intentional public static assets (especially owner/auth/billing and tenant pages; expiry and privacy must be evaluated by Django). Enable HTTPS redirects. Restrict the origin's HTTP/HTTPS ingress to current Cloudflare IP ranges through the VPS firewall; restrict SSH separately. Do not blindly trust client-supplied forwarded headers.

HSTS is enabled for the domain and subdomains; browser preload submission is intentionally not enabled yet (Django warning `security.W021` is the only silenced deployment check). Consider preload separately after verifying long-term HTTPS coverage and understanding the consequences.

Install the certificate and a trusted-proxy include (replace files with the real certificate/key; use a secure transfer):

```bash
sudo install -d -m 750 /etc/ssl/veloce
# Place origin.pem and origin.key at /etc/ssl/veloce/ using a secure method.
sudo chmod 644 /etc/ssl/veloce/origin.pem
sudo chmod 600 /etc/ssl/veloce/origin.key
{ curl -fsS https://www.cloudflare.com/ips-v4; echo; curl -fsS https://www.cloudflare.com/ips-v6; echo; } | awk 'NF {print "set_real_ip_from " $1 ";"}' | sudo tee /etc/nginx/conf.d/cloudflare-ips.conf >/dev/null
```

Verify the include contains only valid Cloudflare CIDRs and refresh it when their IP lists change. Configure Nginx's `real_ip_header CF-Connecting-IP` below; Nginx trusts this header only from these configured proxy networks and passes a single sanitized IP to Django.

## 5. Gunicorn service

Create `/etc/systemd/system/veloce.service`:

```ini
[Unit]
Description=Veloce Django application
After=network-online.target redis-server.service
Wants=network-online.target

[Service]
User=veloce
Group=veloce
WorkingDirectory=/srv/veloce/app
ExecStart=/srv/veloce/app/.venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 2 --timeout 90 --access-logfile - --error-logfile -
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
UMask=0077

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now veloce
sudo systemctl status veloce --no-pager
sudo journalctl -u veloce -n 100 --no-pager
```

## 6. Nginx configuration

Replace `example.com` in the following template with the registered apex. Disable the distro's default Nginx site, create `/etc/nginx/sites-available/veloce`, symlink it to `sites-enabled`, and run `sudo nginx -t` before reload.

```nginx
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name _;
    return 444;
}
server {
    listen 80;
    listen [::]:80;
    server_name example.com *.example.com;
    return 301 https://$host$request_uri;
}
server {
    listen 443 ssl default_server;
    listen [::]:443 ssl default_server;
    server_name _;
    ssl_reject_handshake on;
}
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name www.example.com;
    ssl_certificate /etc/ssl/veloce/origin.pem;
    ssl_certificate_key /etc/ssl/veloce/origin.key;
    return 301 https://example.com$request_uri;
}
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name example.com *.example.com;
    ssl_certificate /etc/ssl/veloce/origin.pem;
    ssl_certificate_key /etc/ssl/veloce/origin.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    client_max_body_size 6m;
    real_ip_header CF-Connecting-IP;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_read_timeout 95s;
        proxy_connect_timeout 5s;
    }
}
```

```bash
sudo ln -s /etc/nginx/sites-available/veloce /etc/nginx/sites-enabled/veloce
sudo unlink /etc/nginx/sites-enabled/default  # if the default symlink exists
sudo nginx -t
sudo systemctl reload nginx
curl -fsS https://example.com/health/
```

The expected health body is `{"status": "ok"}`. An unknown tenant should return 404, not the main app. A real trial/live portfolio should be publicly reachable at `https://slug.example.com/`; its private editor must be inaccessible there. Put the public endpoint and certificate expiry under monitoring.

## 7. Configure Razorpay and payments — only after QA

- Complete your merchant onboarding and ensure your account supports the desired payment methods. Use test-mode credentials first on an isolated development/test instance (not a publicly exposed DEBUG server). Cover payment failure, cancellation, successful captured payment, wrong amount/currency/order, callback/webhook replay, duplicate payment, concurrent activation, renewal, and suspension. Verify receipt history and compare with the Razorpay dashboard.
- In the live Razorpay dashboard, configure webhook URL `https://example.com/billing/webhook/`, events `payment.captured` and `order.paid`, and a strong independent webhook secret. Enable automatic capture only according to your payment configuration and verified business process.
- Add live `RAZORPAY_KEY_ID` (`rzp_live_...`), `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET` to `.env`; keep `PAYMENTS_ENABLED=False` until the full checkout and support/refund process is ready. Confirm invalid signatures fail, webhook retries are idempotent, and payments reconcile.
- Before commissioning payments, verify merchant details, customer support contact, privacy terms, cancellation/refund conditions, account recovery, invoicing/accounting requirements and any applicable tax/compliance obligations with suitable professionals. Do not take payment from users if you cannot recover their account or address a failed/duplicate purchase.
- Enable `PAYMENTS_ENABLED=True`, run deployment checks, restart Gunicorn, and monitor one deliberately authorized small real checkout end-to-end before public paid promotion. Do not use production payments to develop the app. Disable `PAYMENTS_ENABLED` if reconciliation or incident response is needed; existing signed payments can still be reconciled.

## 8. Operations, recovery, and cleanup

- Review logs with `sudo journalctl -u veloce -f` and configure disk/log rotation; avoid logging raw CVs, payment secrets, or request bodies. Configure health monitoring and an explicit alert contact. Protect the admin account with a strong unique password and restricted administrative access.
- Run the cleanup command in dry-run first; then schedule daily execution under the service user only after checking intended retention. Billed portfolios are preserved by protected billing records. Never assume backups exist without restoring one into a test DB.

```cron
15 3 * * * cd /srv/veloce/app && .venv/bin/python manage.py cleanup_expired_portfolios --apply
```

Install that line via `sudo crontab -u veloce -e`. Schedule periodic secure database backups and Django `clearsessions`, verify restore, monitor Redis and disk/memory, apply security updates, and test renewals and expiry regularly. Review account deletion/data export, analytics retention, moderation, and credential rotation before expanding beyond the pilot.

## 9. Deploy updates (rollback-ready)

Record the current commit SHA and take an encrypted DB backup before each release. Apply an update only after CI passes and review:

```bash
cd /srv/veloce/app
sudo -u veloce git rev-parse HEAD
sudo -u veloce git fetch origin master
sudo -u veloce git merge --ff-only origin/master
sudo -u veloce .venv/bin/python -m pip install -r requirements.txt
sudo -u veloce .venv/bin/python manage.py check --deploy --fail-level WARNING
sudo -u veloce .venv/bin/python manage.py migrate --settings=config.migration_settings --noinput
sudo -u veloce .venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart veloce
curl -fsS https://example.com/health/
```

If a migration changes schema incompatibly, rolling back only Git is insufficient. Rehearse restoring data and reverting/redeploying the previous compatible revision in staging. Never force-push master, overwrite a live database with test data, or enable payment processing before verification.

## Official references

- Hostinger VPS/Python support: https://www.hostinger.com/support/which-programming-languages-and-frameworks-are-supported-at-hostinger/
- Hostinger nameserver instructions: https://www.hostinger.com/support/1696789-how-to-change-nameservers-at-hostinger/
- GoDaddy nameserver instructions: https://www.godaddy.com/help/article/change-my-domain-nameservers-664
- Cloudflare onboarding: https://developers.cloudflare.com/fundamentals/manage-domains/add-site/
- Cloudflare wildcard DNS: https://developers.cloudflare.com/dns/manage-dns-records/reference/wildcard-dns-records/
- Cloudflare Origin CA: https://developers.cloudflare.com/ssl/origin-configuration/origin-ca/
- Neon connection pooling: https://neon.com/docs/connect/connection-pooling
