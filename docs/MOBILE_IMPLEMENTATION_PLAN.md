# AWAS Mobile — Implementation Plan

**Goal:** a phone app that makes it easy to **monitor water consumption, view bills, and pay**, with the existing Django system as its backend.

**Approach:** keep Django as the single source of truth. Add a REST API to it, and build a **React Native (Expo)** app that calls that API. The current web site stays in use, mainly for staff and admin.

```
┌──────────────────────┐      HTTPS / JSON + JWT      ┌──────────────────────────────┐
│  AWAS Mobile (Expo)  │  ─────────────────────────▶  │  Django (existing)           │
│  Customer mode       │                              │  + api/ app (DRF)            │
│  Staff "Meter" mode  │  ◀── Expo push notifications │  + services layer (shared)   │
└──────────────────────┘                              │  PostgreSQL · media storage  │
                                                      └──────────────────────────────┘
                         Web (existing templates) ──▶ same Django, same models
```

---

## 1. Technology choices

| Concern | Choice | Why |
|---|---|---|
| Mobile framework | **React Native + Expo (TypeScript)** | One codebase for Android and iOS. Can be tested on a phone through Expo Go with no Android Studio. EAS Build produces an APK / Play Store bundle. |
| Navigation | Expo Router (file-based) | Standard in current Expo |
| Server data | TanStack Query + axios | Caching, retries, pull-to-refresh, offline-friendly |
| Auth storage | expo-secure-store | Keeps JWTs in the Android Keystore / iOS Keychain |
| Forms | react-hook-form + zod | Validation for complaint and proof forms |
| Charts | react-native-gifted-charts | Monthly consumption bar/line chart |
| Camera / images | expo-image-picker (+ expo-image-manipulator to compress) | Payment-proof screenshots, meter photos |
| Receipts | expo-file-system + expo-sharing | Download a PDF receipt, then open or share it |
| Push | expo-notifications + Expo Push API | Due-date reminders, payment verified, water advisories |
| Backend API | **Django REST Framework + djangorestframework-simplejwt** | Reuses the existing models and permissions |
| API docs | drf-spectacular (OpenAPI) | Can generate TypeScript types for the app |

**Platform priority:** Android first, because most users in a barangay are on Android. You can install an APK directly for a pilot, then publish on the Play Store. iOS needs an Apple developer account and can come later from the same code.

---

## 2. Prerequisites: fix the backend first (Phase 0)

The app relies on the payment flow, so these issues from the project review need fixing before the API exposes it:

1. **Payments are counted twice in `Bill.amount_paid`.** `Payment.save()` already adds the amount when a payment becomes `completed`. The views `verify_payment_proof`, `admin_override_proof`, `gcash_webhook` and `check_payment_status` add it (or set it) again.
2. **Refund approve/reject crashes:** it redirects to `payments:admin_payment_dashboard`, but the route is named `admin_dashboard`.
3. **State changes run on GET requests** (suspend/reinstate, approve/reject membership, delete water update). Make them POST-only.
4. **Dependencies:** add `django-jazzmin` (and `whitenoise` if it stays in use) to `requirements.txt`, and restore `.env.example`.
5. **Unpaid totals** should include `overdue` and `partially_paid` bills and sum `balance`.

**Key refactor: a shared services layer.** Move the business logic out of the views into plain functions. The web views and the API then call the same code, so the two can't drift apart, and the double-count is fixed in one place.

| New module | Functions (moved from current views) |
|---|---|
| `billing/services.py` | `create_bill(customer, readings, by)`, `customer_summary(user)`, `consumption_history(user, months)`, `mark_overdue_bills()` |
| `payments/services.py` | `submit_proof(user, bill, data)`, `verify_proof(proof, staff, action, reason, override=False)`, `record_walk_in(bill, data, staff)`, `apply_payment_to_bill(payment)`; the **only** place that touches `amount_paid` |
| `accounts/services.py` | `approve_membership(request_obj, admin)` |

Remove the `amount_paid` update from `Payment.save()`, or from the views, so that only `apply_payment_to_bill` does it.

---

## 3. Backend API (Phase 1)

New Django app `api/` with prefix `/api/v1/`. Authentication is JWT: access token around 30 minutes, refresh token around 30 days, with rotation.

### Packages
`djangorestframework`, `djangorestframework-simplejwt`, `drf-spectacular`, `django-cors-headers` (only needed if a web client calls the API).

### Endpoints — customer
| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/token/` · `/auth/token/refresh/` · `/auth/logout/` | Log in, refresh token, log out (blacklist the refresh token) |
| POST | `/auth/password-reset/` | Reuses Django's email reset |
| POST | `/connection-requests/` | Public membership request (no auth) |
| GET/PATCH | `/me/` | Profile (name, phone, address, photo) |
| GET | `/dashboard/` | Balance due, next due date, days to disconnection, latest bill, unread count |
| GET | `/consumption/?months=12` | `[{month, consumption_m3, amount}]` for the chart |
| GET | `/bills/` · `/bills/{id}/` | Bill list (filter by status) and detail with charge breakdown |
| GET | `/payment-info/` | GCash account name/number and QR image URL (from a new settings model, editable by admin) |
| POST | `/bills/{id}/proofs/` | Multipart upload: screenshot, reference no., notes |
| GET | `/proofs/` | My proofs and their status |
| GET | `/payments/` · `/payments/{id}/receipt.pdf` | History; PDF from the existing `generate_pdf_receipt` |
| GET | `/water-updates/` | Filtered by the user's purok |
| GET/POST | `/complaints/` · `/complaints/{id}/` · `/complaints/{id}/comments/` | Complaints thread |
| GET/POST | `/notifications/` · `/notifications/{id}/read/` · `/notifications/read-all/` | Wraps django-notifications |
| POST/DELETE | `/devices/` | Register or remove an Expo push token |

### Endpoints — staff (for meter-reader mode)
| Method | Path | Purpose |
|---|---|---|
| GET | `/staff/route/?purok=3&month=2026-12` | Customers in a purok with previous reading and whether they've been billed this month |
| POST | `/staff/readings/` | Create a bill from a reading (+ optional meter photo); idempotent by `client_uuid` |
| GET | `/staff/proofs/?status=pending` · POST `/staff/proofs/{id}/decision/` | Verify or reject proofs on the go |
| POST | `/staff/walk-in/` | Record a cash payment |

### Permissions
DRF permission classes `IsCustomer`, `IsStaffMember` and `IsAdmin`, built on the existing `User` properties. Every customer queryset is scoped to `request.user`.

### Model additions (migrations)
- `accounts.DeviceToken(user, token unique, platform, created_at, last_seen)`
- `billing.Bill.reading_photo` (ImageField, optional) and `billing.Bill.client_uuid` (unique, nullable) for offline-sync idempotency
- `core.PaymentSettings` (singleton): GCash name, number, QR image, office hours

---

## 4. Notifications & reminders (Phase 3)

| Event | Trigger | Message |
|---|---|---|
| New bill | `create_bill` service | "Your Dec 2026 bill is ₱245.00, due Jan 10" |
| Due soon | Daily job, `NOTIFICATION_DAYS_BEFORE_DUE` (5) | "Bill due in 3 days" |
| Disconnection warning | Daily job, `NOTIFICATION_DAYS_BEFORE_DISCONNECTION` | "Pay by tomorrow to avoid disconnection" |
| Proof verified / rejected | `verify_proof` service | Status + reason |
| Water advisory | WaterUpdate created (targeted puroks; Emergency = high priority) | Content preview |
| Complaint response | `respond_to_complaint` | "Staff replied to your complaint" |

- `core/push.py`: `send_push(users, title, body, data)`. It sends to `https://exp.host/--/api/v2/push/send` in batches of 100, removes tokens marked `DeviceNotRegistered`, and also creates the in-app `Notification` row.
- Daily job: management command `python manage.py daily_billing_tasks`, which runs `mark_overdue_bills()` and sends the reminders. Schedule it with cron or Windows Task Scheduler. Celery/Redis isn't needed at this scale, so they can be removed from requirements.

---

## 5. Mobile app (Phase 2 customer MVP, Phase 4 staff mode)

### Folder layout (new `mobile/` directory in this repo)
```
mobile/
  app/
    (auth)/login.tsx, request-connection.tsx, forgot-password.tsx
    (customer)/_layout.tsx            # bottom tabs
      index.tsx                       # Home
      bills/index.tsx, bills/[id].tsx
      pay/[billId].tsx                # QR + upload proof
      history.tsx
      updates.tsx
      more/profile.tsx, complaints/…, notifications.tsx
    (staff)/_layout.tsx
      route.tsx, reading/[customerId].tsx, proofs.tsx
  src/api/        client.ts (axios + token refresh), hooks per resource
  src/auth/       AuthContext, secure storage
  src/components/ BillCard, ConsumptionChart, StatusBadge, Money
  src/offline/    reading queue (AsyncStorage) + sync
  app.json, eas.json
```

### Customer screens
| Screen | Content |
|---|---|
| **Home** | Big "Amount due" card with due date and Pay button · status chip (Paid / Due soon / Overdue) · 6–12 month consumption chart · this month vs last month (m³, % change) · latest water advisory |
| **Bills** | List grouped by status · detail shows readings, consumption, minimum charge, excess × rate, total, paid, balance |
| **Pay** | GCash QR and number (tap to copy) · amount to send · "I've paid": pick or take a screenshot, enter ref no. → upload · status shown as Pending → Verified/Rejected |
| **History** | Payments with status · download/share PDF receipt |
| **Updates** | Purok-targeted advisories; Emergency items highlighted |
| **More** | Profile, complaints (create with photo, view thread), notifications, logout |

### Staff "Meter" mode (Phase 4): the main field-convenience feature
- Choose a purok to get the route list (unbilled customers first).
- Tap a customer: their previous reading is filled in. Enter the present reading and see the amount calculated live (same formula as `Bill.save()`). Optionally snap a meter photo, then Save.
- **Works offline:** readings are queued on the device with a `client_uuid` and synced when back online. The server ignores duplicates.
- Verify pending payment proofs from the phone.

### UX rules
- Pull-to-refresh on every list, skeleton loaders, and amounts formatted as `₱1,234.00`.
- Large touch targets and plain English (Filipino strings can be added later with i18n).
- Compress images to about 1280 px before upload; the server limit stays at 2 MB.

---

## 6. Payments: now and later

- **MVP (Phase 2):** a GCash QR payment, then upload the proof and wait for staff to verify. This is the flow that already works today, made easier on a phone.
- **Phase 5 (optional):** automatic online payment through **PayMongo** (PH aggregator that supports GCash, Maya and cards). It replaces the placeholder `gcash_service.py` endpoints. The app opens the PayMongo checkout URL in an in-app browser (`expo-web-browser`), and a PayMongo webhook calls `apply_payment_to_bill`. The bill updates instantly with no manual verification. This needs a registered merchant account and has transaction fees, so it's a decision for the barangay to make.

---

## 7. Deployment

A phone can't reach `localhost`, so the backend must be online over **HTTPS**:
- Host Django on a VPS or a PaaS (Railway, Render, DigitalOcean) with managed PostgreSQL.
- **Media storage must be persistent** (proof screenshots, receipts, meter photos): an S3-compatible bucket or Cloudinary through `django-storages`.
- Production settings: `DEBUG=False`, real `SECRET_KEY`, `ALLOWED_HOSTS`, SMTP email, WhiteNoise for static files.
- During development the app talks to `http://<your-PC-LAN-IP>:8000` (`runserver 0.0.0.0:8000`) or a tunnel (ngrok / cloudflared).
- Mobile builds: `eas build -p android --profile preview` produces an APK for the pilot. `--profile production` produces an AAB for the Play Store (one-time US$25 developer fee).

---

## 8. Phased roadmap

| Phase | Deliverable | Done when |
|---|---|---|
| **0. Backend fixes** | Services layer, double-count fix, POST-only actions, deps | Existing tests pass, plus new tests: verifying a proof sets `amount_paid` = total exactly once |
| **1. API** | `api/` app, JWT, customer endpoints, OpenAPI at `/api/v1/schema/` | API tests cover each endpoint, including that customer A can't see customer B's bills |
| **2. Customer MVP** | Expo app: login, home + chart, bills, pay via proof, history + receipt, updates, profile | End-to-end on a real Android phone: log in, see bill, upload proof, staff verifies on web, app shows Paid |
| **3. Push & reminders** | DeviceToken, `send_push`, daily command, event hooks | Receive a push for a new bill, due-soon and proof verified |
| **4. Staff meter mode** | Route list, reading entry, offline queue, proof verification | Enter 5 readings in airplane mode, reconnect, 5 bills created, no duplicates |
| **5. Release (+ optional PayMongo)** | Hosted backend, APK pilot with a few households, then Play Store | Pilot feedback addressed |

Phases 0 and 1 come first; everything else depends on them. Phase 3 can start in parallel with late Phase 2.

---

## 9. Testing & verification
- **Backend:** Django `TestCase` / DRF `APITestCase` for services (billing math, payment application, verify/reject), permissions, and the idempotent reading sync. Run with `python manage.py test`.
- **Mobile:** Jest + React Native Testing Library for components (BillCard, charge preview math), plus manual test checklists on a physical Android device through Expo Go.
- **Contract:** generate TypeScript types from the OpenAPI schema (`openapi-typescript`) so API changes surface as type errors in the app.

---

## 10. Decisions to confirm
1. **Expo React Native** (recommended) vs Flutter. Expo fits best if you know JavaScript or React.
2. Is **staff meter-reading mode** wanted in the app, or should staff stay on the web?
3. **Self-registration vs approval:** should new app users go through the membership request + admin approval, or sign up directly with a meter ID?
4. **Online payments:** stay with QR + proof upload, or set up PayMongo later?
5. **Hosting** budget and provider for the public HTTPS backend.
