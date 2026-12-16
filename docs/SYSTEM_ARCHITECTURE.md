# AWAS — System Architecture & Tech Stack

Companion to [MOBILE_IMPLEMENTATION_PLAN.md](MOBILE_IMPLEMENTATION_PLAN.md). That document covers *what to build and in what order*; this one covers *how the system is put together and which tools to use*.

---

## 1. Guiding decisions

1. **Keep Django and don't rewrite it.** The billing rules, payments, audit trail, admin and web pages already work. Rewriting them in Node or Laravel would cost months and add no value for users.
2. **One backend, two clients (a "modular monolith").** A single Django service serves the web pages (staff/admin) and a JSON API (mobile app). Both call the same **services layer**, so business rules exist in exactly one place.
3. **One database: PostgreSQL.** Billing is money: the data is relational and needs transactions and strong constraints. PostgreSQL fits exactly.
4. **Managed services over self-hosting** for the database, file storage, push and SMS. A barangay project has no ops team.
5. **Right-sized.** A barangay has hundreds to a few thousand households. One small app server and one small database handle that with lots of room. No microservices, Kubernetes or message queues until they are actually needed.

---

## 2. Architecture diagram

```
                              ┌──────────────────────────────────────────────┐
   Customers (Android/iOS)    │            CLOUDFLARE  (DNS + TLS + CDN)      │
   ┌──────────────────┐       └───────────────┬──────────────────────────────┘
   │ AWAS Mobile      │  HTTPS JSON (JWT)      │
   │ Expo React Native│ ──────────────────────▶│
   └────────▲─────────┘                        ▼
            │ push            ┌──────────────────────────────────────────────┐
   ┌────────┴─────────┐       │   DJANGO APP  (Docker · Gunicorn · Python 3.12)│
   │ Expo Push Service│◀──────│                                              │
   └──────────────────┘       │  Web UI (templates)    REST API (DRF /api/v1)│
                              │  staff · admin · web   mobile · integrations │
   Staff / Admin (browser) ──▶│         └──────────┬──────────┘              │
                              │            SERVICES LAYER                    │
                              │  billing · payments · accounts · notify      │
                              │            DJANGO ORM / MODELS               │
                              └──────┬───────────────┬───────────────┬───────┘
                                     │               │               │
                       ┌─────────────▼───┐  ┌────────▼────────┐  ┌───▼──────────────┐
                       │ PostgreSQL 16   │  │ Object storage  │  │ Scheduled jobs   │
                       │ (managed, daily │  │ (S3-compatible) │  │ daily_billing_   │
                       │  backups + PITR)│  │ proofs, photos, │  │ tasks (cron)     │
                       └─────────────────┘  │ receipts, QR    │  └──────────────────┘
                                            └─────────────────┘
   External services:  PayMongo (GCash/Maya, phase 5) ◀──webhook──▶ Django
                       Semaphore SMS (PH)  ·  Brevo/SMTP email  ·  Sentry (errors)
```

### Request flow example: customer pays a bill
1. The app sends `POST /api/v1/bills/42/proofs/` (multipart, JWT).
2. A DRF view checks permissions and calls `payments.services.submit_proof()`.
3. The screenshot goes to object storage and the `PaymentProof` row to PostgreSQL. An audit-log row is written in the same transaction.
4. Staff verify it on the web or in the app's staff mode, which calls `verify_proof()`. That function updates the payment and bill in one atomic transaction, then `notify.send_push()` tells the customer "Payment verified".

---

## 3. Tech stack by layer

### Backend
| Layer | Choice | Why | Considered and rejected |
|---|---|---|---|
| Language / runtime | **Python 3.12** | Already in use | — |
| Web framework | **Django 5.2 LTS** (upgrade from 4.2) | **Django 4.2 LTS stopped receiving security fixes in April 2026.** 5.2 LTS is supported until April 2028. The upgrade is small (e.g., replace the removed `make_random_password`). | Rewriting in Node/NestJS or Laravel: no benefit, months of work |
| API | **Django REST Framework** | Mature, reuses models and permissions, built-in throttling | Django Ninja (fine, but DRF is better known and documented); GraphQL (overkill for fixed mobile screens) |
| Mobile auth | **djangorestframework-simplejwt** (access ~30 min, refresh ~30 days, rotation + blacklist) | Stateless tokens suit mobile | DRF TokenAuth (tokens never expire) |
| Web auth | Django sessions (existing) | Already works; CSRF protected | — |
| API docs / types | **drf-spectacular** (OpenAPI 3) | Generates TypeScript types for the app | — |
| Admin UI | Django admin + **Jazzmin** (existing) | Free back-office | — |
| Web front-end | Django templates + Bootstrap 5 (existing); optionally **HTMX** for interactive tables | No separate SPA to maintain | React web dashboard: a second front-end isn't needed |
| PDF | ReportLab (existing) | Works | — |
| App server | **Gunicorn** behind the platform's proxy | Standard for Django | — |
| Static files | **WhiteNoise** | No separate static server needed | — |
| File storage | **django-storages → Cloudflare R2** (S3-compatible) | Persistent, cheap, no egress fees | Local `media/` folder: lost on redeploy with PaaS hosting |

### Database
| Item | Choice |
|---|---|
| Engine | **PostgreSQL 16**, managed (same provider and region as the app) |
| Driver | `psycopg` 3 (`psycopg[binary]`) |
| Dev | Local PostgreSQL (or Docker `postgres:16`). Drop the SQLite option so dev matches prod. |
| Backups | Provider daily snapshots + point-in-time recovery, plus a weekly `pg_dump` copied to R2 |

### Mobile
| Concern | Choice |
|---|---|
| Framework | **React Native via Expo SDK** (TypeScript), **Expo Router** |
| Server state | **TanStack Query** + axios (auto token refresh interceptor) |
| Local state | React context (auth); add Zustand only if needed |
| Secure storage | `expo-secure-store` (tokens) |
| Offline queue | `@react-native-async-storage/async-storage` for meter readings (upgrade to `expo-sqlite` if the queue grows) |
| Forms | react-hook-form + zod |
| UI | React Native Paper (Material 3, Android-native look) |
| Charts | react-native-gifted-charts |
| Device | expo-image-picker, expo-image-manipulator, expo-notifications, expo-file-system, expo-sharing, expo-web-browser |
| Build / release | **EAS Build** (APK for pilot, AAB for Play Store), **EAS Update** for over-the-air JS fixes |

*Why Expo over Flutter:* the team already works in a web/JavaScript ecosystem (the templates and JS). TypeScript types can be generated straight from the Django OpenAPI schema. Expo also removes most native build setup. Flutter would also work, but means learning Dart for no gain here.

### Integrations
| Need | Service | Notes |
|---|---|---|
| Push notifications | **Expo Push API** (wraps FCM/APNs) | Free; one HTTP call from Django |
| SMS reminders | **Semaphore** (Philippine SMS gateway) | Many residents rely on load/SMS more than data. SMS is the most reliable channel for due-date and disconnection notices. Pay per SMS. |
| Email | **Brevo** (free tier) or Gmail SMTP with an app password | Password reset, receipts |
| Online payments (phase 5) | **PayMongo** (GCash, Maya, cards; PH) | Replaces the placeholder `gcash_service.py`. Needs a registered merchant (BIR docs). Webhook-driven. |
| Error tracking | **Sentry** (Django + React Native SDKs, free tier) | Catches crashes on users' phones |
| Uptime | UptimeRobot / Better Stack free tier | Pings `/healthz` |

### Background / scheduled work
| Work | How |
|---|---|
| Daily: mark bills overdue, due-soon and disconnection reminders (push + SMS) | Management command `daily_billing_tasks`, run by the host's **cron job** (Render Cron Job, or system cron on a VPS) |
| On events: push after a bill is created or a proof is verified | Sent inline (a fast HTTP call) inside `transaction.on_commit()` |
| Later, if sends get slow (thousands of SMS) | Add **django-q2** with the PostgreSQL broker (no Redis). Move to Celery + Redis only at much larger scale. |

So **Celery, Redis, django-celery-beat and paypalrestsdk can be removed from `requirements.txt`** for now.

### Dev tooling and CI/CD
| Tool | Purpose |
|---|---|
| **Docker** + `docker-compose.yml` (django + postgres) | The same environment on every machine and in prod |
| **uv** (or pip-tools) | Pinned, reproducible Python dependencies |
| **Ruff** (lint + format), **pytest-django** | Backend code quality and tests |
| **ESLint + Prettier + TypeScript strict**, Jest + React Native Testing Library | Mobile code quality and tests |
| **GitHub Actions** | On PR: lint + tests (backend, mobile). On merge to `main`: deploy backend; mobile builds via EAS. |
| `openapi-typescript` | Regenerate mobile API types from `/api/v1/schema/` |

---

## 4. Backend code structure

```
awas_project/settings/  base.py · dev.py · prod.py      (split settings)
accounts/   models · services.py · views.py (web) · admin
billing/    models · services.py · views.py · management/commands/daily_billing_tasks.py
payments/   models · services.py · views.py · providers/paymongo.py (phase 5)
complaints/ models · services.py · views.py
core/       notify.py (push + SMS + in-app) · PaymentSettings · healthz
api/        urls.py · permissions.py · serializers/ · views/  (thin: validate → call service)
mobile/     Expo app (separate package.json)
docs/
```

**Layer rules:**
- **Views and API views** only parse input, check permissions, call a service and render or serialize the result. They hold no business logic.
- **Services** hold all rules (charge calculation, applying payments, approvals, notifications). Each one runs in `transaction.atomic()` and writes the audit log.
- **Models** hold data, constraints and simple computed properties. Side effects such as updating another table move out of `save()`.

---

## 5. Data model & database design

### Core entities
```
User (customer | staff | admin) ──< Bill ──< Payment ──< PaymentHistory
   │                                │   └──< PaymentAuditLog
   │                                └──< PaymentProof ──< PaymentAudit
   ├──< Complaint ──< ComplaintComment
   ├──< DeviceToken          (new)
   └──< Notification         (django-notifications)
MembershipRequest ──1:1── User (created_user)
WaterUpdate (target puroks)        PaymentSettings (new, singleton: GCash QR/number)
```

### Integrity rules to enforce in the database (not just in forms)
| Rule | Constraint |
|---|---|
| One bill per customer per month | `UniqueConstraint(customer, billing_month)` (exists) |
| Reading can't go backwards | `CheckConstraint(present_reading >= previous_reading)` |
| No negative money | `CheckConstraint(amount_paid >= 0)`, `amount > 0` on Payment |
| Offline sync can't duplicate | `Bill.client_uuid` unique (nullable) |
| Gateway events processed once | Unique `(provider, event_id)` on a `WebhookEvent` table (phase 5) |
| One active push token per device | `DeviceToken.token` unique |

### Indexes for the hot queries
- `Bill(customer, billing_month DESC)`: dashboard and consumption chart
- `Bill(payment_status, due_date)`: the daily reminder job
- `User(user_type, purok_number)`: staff route lists and purok stats
- `PaymentProof(status, submitted_at)`: exists

### Conventions
- Money is `DecimalField(max_digits=12, decimal_places=2)`, never float. Fix the `float()` conversions in refunds and the GCash payload.
- All timestamps are timezone-aware (`USE_TZ=True`, `Asia/Manila`); the API sends ISO-8601.
- Rates (minimum charge, per-m³ rate) are **copied onto each bill** (already the case), so changing a rate never alters past bills. Later, move the rates from `.env` into an admin-editable `Tariff` table with an effective date.

### Retention and privacy
- Proof screenshots and meter photos live in a **private** R2 bucket and are served through short-lived signed URLs. They are never public.
- Retention: keep financial records 10 years (COA/BIR practice; confirm locally). Proof images can be archived after a set period.
- **Philippine Data Privacy Act (RA 10173):** add a consent checkbox and privacy notice at registration, give staff only the access they need, and keep the audit logs. Limit the customer directory (`search_users`) to names only, or remove it.

---

## 6. Security architecture
| Area | Measure |
|---|---|
| Transport | HTTPS only (Cloudflare + platform TLS); HSTS; `SECURE_PROXY_SSL_HEADER` |
| Auth | JWT for the app (short access token, rotating refresh token, blacklist on logout); sessions + CSRF for the web; staff and admin can't use self-registration |
| Authorization | DRF permission classes `IsCustomer` / `IsStaffMember` / `IsAdmin`; every customer query scoped to `request.user`; all state changes POST/PATCH only |
| Abuse | DRF throttling (login: 5/min per IP; proof upload: 10/hour per user) |
| Uploads | Allow-list JPG/PNG, max 2 MB, re-encode with Pillow (strips EXIF/GPS), random filenames |
| Secrets | Environment variables on the host; `.env` never committed; separate keys per environment |
| Webhooks | HMAC signature + timestamp window + idempotency table |
| Audit | Existing `PaymentAuditLog`, extended to bill edits, suspensions and approvals |
| Dependencies | Dependabot alerts on GitHub |

---

## 7. Deployment topology

| Environment | Where | Purpose |
|---|---|---|
| **Local** | `docker compose up` (Django + Postgres); phone on the same Wi-Fi through Expo Go, or a cloudflared tunnel | Development |
| **Staging** | Same platform, smallest plan, separate DB and bucket | Test before release; pilot APK points here first |
| **Production** | Singapore region (closest to the Philippines, low latency) | Live |

**Recommended hosting (pick one):**
- **Render (Singapore):** Web Service (Docker) + Managed PostgreSQL + Cron Job. Simplest: deploys on every git push. ✅ *Recommended for this project.*
- **DigitalOcean (SGP1):** App Platform + Managed PostgreSQL, or a single Droplet running Docker Compose (cheapest, but you maintain the server yourself).
- **Barangay-owned on-prem PC:** not recommended. Power and internet outages would take the app offline for residents.

Plus Cloudflare (DNS/TLS) and Cloudflare R2 (files). At this scale expect roughly **US$15–35/month** in total. Check current provider pricing; Semaphore SMS is billed per message on top.

---

## 8. Scalability notes
- Expected load: ~1–5k customers, a monthly billing spike, and a few requests per second at most. One app instance (1 vCPU / 1–2 GB) plus the smallest managed Postgres is enough.
- Scale path, only when needed: add instances behind the platform load balancer (the app is stateless thanks to JWT and R2) → add Redis cache for dashboard aggregates → add django-q2 workers for bulk SMS.
- Fix the existing N+1 queries now (per-purok stats loop, payment history) with `annotate` / `Count(filter=...)` and `prefetch_related`.

---

## 9. Summary: final stack

| Layer | Stack |
|---|---|
| Mobile app | React Native · Expo · TypeScript · Expo Router · TanStack Query · React Native Paper · EAS |
| Web (staff/admin) | Django templates · Bootstrap 5 · HTMX (optional) · Django admin + Jazzmin |
| Backend | Python 3.12 · **Django 5.2 LTS** · Django REST Framework · SimpleJWT · drf-spectacular · Gunicorn · WhiteNoise |
| Database | **PostgreSQL 16** (managed, Singapore) · psycopg 3 |
| Files | Cloudflare R2 via django-storages (private bucket, signed URLs) |
| Jobs | Management command + platform cron (django-q2 later if needed) |
| Notifications | Expo Push · Semaphore SMS · Brevo email · in-app (django-notifications) |
| Payments | GCash QR + proof upload now → PayMongo later |
| Ops | Docker · GitHub Actions · Render · Cloudflare · Sentry · UptimeRobot |
| Quality | Ruff · pytest-django · ESLint/Prettier · Jest · openapi-typescript |
