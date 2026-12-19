# AWAS — Deployment, Backups and Operations

How AWAS runs on your computer, in Docker, and on the staging server, and how to back it up.

---

## 1. Settings: which file is used

| `DJANGO_ENV` | Settings file | Used for |
|---|---|---|
| not set (default) | `awas_project/settings/dev.py` | Your Windows PC with `runserver` |
| `production` | `awas_project/settings/prod.py` | Docker, staging and live servers |

Both import the shared `awas_project/settings/base.py`. Production refuses to start without `SECRET_KEY`. It forces HTTPS, sets secure cookies and security headers, and serves compressed static files.

### Environment variables for production

| Variable | Required | What it is |
|---|---|---|
| `DJANGO_ENV` | yes | `production` |
| `SECRET_KEY` | yes | Long random string; Render generates one |
| `DATABASE_URL` | yes | `postgres://user:pass@host:5432/name`; Render fills it in |
| `ALLOWED_HOSTS` | yes* | Comma-separated domains. *Render's own hostname is added automatically |
| `CSRF_TRUSTED_ORIGINS` | with a custom domain | e.g. `https://awas.example.gov.ph` |
| `R2_BUCKET`, `R2_ENDPOINT_URL`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | yes on a server | Cloudflare R2 for uploaded files (see §4) |
| `SENTRY_DSN`, `SENTRY_ENVIRONMENT` | recommended | Error tracking (see §5) |
| `SMS_PROVIDER`, `SEMAPHORE_API_KEY`, `SEMAPHORE_SENDER_NAME` | for SMS | Text messages |
| `EMAIL_*` | for email | SMTP settings |
| `SECURE_HSTS_SECONDS` | optional | Starts at 3600; raise to 31536000 once HTTPS is confirmed |

---

## 2. Run it in Docker on your PC

Install Docker Desktop, then from the project folder:

```
docker compose up --build
```

Open http://localhost:8000. This uses its own PostgreSQL inside Docker, not your Windows database. To create an admin user:

```
docker compose exec web python manage.py createsuperuser
```

In Docker without R2, uploaded images are stored but not shown, because production mode never serves files straight from the server's disk.

---

## 3. Staging server on Render (Singapore)

1. Push to GitHub. Check the **Tests** workflow is green under the repository's Actions tab.
2. Sign in at render.com, choose **New → Blueprint**, and pick this repository. Render reads [render.yaml](../render.yaml) and creates:
   - `awas-staging-db`: PostgreSQL 16
   - `awas-staging`: the web app, built from the Dockerfile, with health check `/healthz/`
3. Check the **plan names** in render.yaml against Render's current price list before you confirm; Render renames plans from time to time.
4. In the web service's **Environment** tab, paste the values marked `sync: false`: the R2 keys and the Sentry DSN.
5. After the first deploy, open the service's **Shell** and run:
   ```
   python manage.py createsuperuser
   ```
6. Every push to `main` redeploys. Migrations run automatically when the container starts.

**Never copy real customer data to staging.** Use `python manage.py seed_data` for test data.

---

## 4. Uploaded files on Cloudflare R2

A server's own disk is wiped on every deploy, so payment proofs and profile pictures must live in object storage.

1. In Cloudflare, go to **R2 → Create bucket**, named for example `awas-staging-media`. Keep it **private**.
2. Under **R2 → Manage API tokens**, create a token with *Object Read & Write* on that bucket.
3. Set `R2_BUCKET`, `R2_ENDPOINT_URL` (`https://<account-id>.r2.cloudflarestorage.com`), `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY`.

Files are shown through links that expire after 10 minutes, so a payment screenshot can't be opened by someone who only guesses its address.

---

## 5. Error tracking with Sentry

1. Create a free account at sentry.io and add a **Django** project.
2. Copy the DSN into `SENTRY_DSN`, and set `SENTRY_ENVIRONMENT` to `staging` or `production`.

AWAS sends errors without personal data (`send_default_pii=False`).

---

## 6. Backups

### Local database (your PC)

```
"C:\Program Files\PostgreSQL\18\bin\pg_dump.exe" -Fc -h localhost -U postgres -f backups\awas_YYYYMMDD.dump awas_db
```

The `backups/` folder is ignored by git. **Backups contain personal data:** never commit them or share them.

### Restore test

Do this at least once, and after any big change. Restore into a **new, empty** database, never over the live one:

```
createdb -h localhost -U postgres awas_restore_test
pg_restore -h localhost -U postgres -d awas_restore_test backups\awas_YYYYMMDD.dump
```

Then point a copy of `.env` at `awas_restore_test` and run `python manage.py check_billing_data`. It should report 0 problems.

### Render database

Render's paid PostgreSQL plans take daily backups. Check the retention period on your plan in the dashboard. Also keep your own copy once a month with `pg_dump` and the external connection string from the database's **Info** page.

---

## 7. Daily jobs

`python manage.py daily_tasks` runs once a day. It:

- marks bills **overdue** after their due date;
- reminds customers `NOTIFICATION_DAYS_BEFORE_DUE` days before a bill is due (default 5);
- warns customers `NOTIFICATION_DAYS_BEFORE_DISCONNECTION` days before the disconnection date (default 1).

Each reminder is sent once per bill, so running it twice in a day is harmless.
`python manage.py daily_tasks --dry-run` shows what it would do without sending anything.

- **Render:** `render.yaml` adds the Cron Job `awas-staging-daily` at 7 AM Manila time (23:00 UTC). It shares its settings with the website through the `awas-staging-shared` group.
- **Windows PC:** Task Scheduler → Create Basic Task → Daily, 7:00 AM → Start a program:
  `C:\Users\<you>\CascadeProjects\Awas\venv\Scripts\python.exe` with arguments `manage.py daily_tasks` and "Start in" set to the project folder.

`python manage.py check_billing_data` (report only) is still useful once a week to spot data problems.

### Messages to customers

Customers get an in-app notice, a text message and an email when a bill is created, a payment is accepted or rejected, a bill is cancelled, staff reply to a request, and for the daily reminders.

| What | Settings |
|---|---|
| SMS (Semaphore) | `SMS_PROVIDER=semaphore`, `SEMAPHORE_API_KEY`, optional `SEMAPHORE_SENDER_NAME` (must be approved by Semaphore) |
| Email (Brevo, free for 300 a day) | `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`, `EMAIL_HOST=smtp-relay.brevo.com`, `EMAIL_PORT=587`, `EMAIL_HOST_USER` and `EMAIL_HOST_PASSWORD` from Brevo → SMTP & API, `DEFAULT_FROM_EMAIL` (a sender verified in Brevo) |
| Links in messages | `SITE_URL`, the site's public address |

Until these are set, SMS and email are only written to the log, so nothing reaches customers by accident.

---

## 8. Checks that run on every push (GitHub Actions)

[.github/workflows/ci.yml](../.github/workflows/ci.yml) runs on each push and pull request to `main`:

- Django system check
- No missing migrations
- The production deployment check
- All tests, on PostgreSQL 16
- The Docker image builds
