# AWAS — Phase-by-Phase Build Roadmap

This is the master plan. It puts the other documents in order:
- [MOBILE_IMPLEMENTATION_PLAN.md](MOBILE_IMPLEMENTATION_PLAN.md): API and Expo app details
- [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md): stack, database and deployment
- [BULK_BILLING_AND_STAFF_UX.md](BULK_BILLING_AND_STAFF_UX.md): upload wizard and the simpler staff dashboard
- The AWAS Design System artifact: colours, fonts, components and page layouts

Durations assume 1–2 developers. Each phase ends with something working that a real person can use. Nothing waits until the very end to be shown.

## Progress

| Phase | Status |
|---|---|
| 0 Stabilise | ✅ Done (Dec 2026) |
| 1 Foundation | ✅ Code done (Dec 2026). Waiting on: Render, Cloudflare R2 and Sentry accounts (see [DEPLOYMENT.md](DEPLOYMENT.md)) |
| 2 Web redesign | ✅ Code done (Dec 2026): public, sign-in, sign-up and customer pages rebuilt; staff pages restyled (full staff redesign in Phase 3). Waiting on: barangay seal, GCash account details, office phone/email, privacy notice details, and a test with a non-technical user |
| 3 Staff automation | ✅ Code done (Dec 2026): monthly billing from a spreadsheet with 24-hour undo, "Today's work" staff home, daily reminders job, SMS + email notices, printable staff guide. Waiting on: Semaphore and Brevo accounts, a trial with a staff member, and the 30-minute training |
| 4 Mobile API | Next |

---

## Strategy in one page

1. **Fix before you build.** The money logic has known bugs (payments counted twice). Any new screen built on top of them shows wrong balances. Phase 0 comes first, with no exceptions.
2. **One place for business rules.** Billing maths and payment application live in `services.py`. The web views, the upload wizard, the API and the mobile app all call the same functions. That is what keeps web and mobile in agreement.
3. **Web first, then mobile.** Staff work on the web, and customers without smartphones still need it. The mobile app is a second door into the same backend, not a replacement.
4. **Automate the staff's hardest job early.** The bulk billing upload saves the most staff time, so it comes before the mobile app.
5. **Ship small, pilot with one purok.** Every major feature goes live for one purok first, then for all 8.
6. **Keep the old way working.** Paper bills and walk-in payments continue until the pilot proves the new flow.

```
Phase 0  Stabilise ──► Phase 1  Foundation ──► Phase 2  Web redesign ──► Phase 3  Staff automation
                                     │
                                     └──► Phase 4  API ──► Phase 5  Customer app ──► Phase 6  Push + meter mode
                                                                                          │
                     Phase 7  Online payments (optional) ◄────────────────────────────────┘
                                         │
                                         ▼
                              Phase 8  Pilot & launch ──► Phase 9  Operate & improve
```
Phases 2–3 (web) and 4–5 (mobile) can run in parallel with two developers.

---

## Phase 0 — Stabilise the current system (1–2 weeks)

**Goal:** the existing web app is correct and safe to keep using.

| Do | Why |
|---|---|
| Move all `amount_paid` updates into one function, `apply_payment_to_bill()`, and remove the duplicates from `Payment.save()` and the views | Fixes double-counted payments and inflated revenue reports |
| Fix the refund redirect (`admin_payment_dashboard` → `admin_dashboard`) | Refund approve and reject currently crash |
| Make suspend, reinstate, approve, reject and delete **POST-only** | GET links can trigger them now |
| Decide the registration policy: either require `is_membership_approved` or drop the request workflow | Self-registration skips approval |
| Add `django-jazzmin` and `whitenoise` to requirements, restore `.env.example`, remove unused packages | A fresh install fails today |
| Fix the small bugs: `old_status` timing, unpaid totals leaving out overdue and partial bills, the AJAX register redirect, the missing `staff_activities` route | Wrong numbers on dashboards |
| Write tests for billing maths, payment application and refunds | Locks in the fixes |

**Done when:** `python manage.py test` passes, and verifying a proof sets `amount_paid` to the bill total exactly once.

---

## Phase 1 — Long-term foundation (1–2 weeks)

**Goal:** a codebase that can live for 5+ years and deploy with one command.

- Upgrade **Django 4.2 → 5.2 LTS** (4.2 support ended April 2026).
- Create `billing/services.py` and `payments/services.py`; views become thin.
- Add **database constraints**: one bill per customer per month, `amount_paid >= 0`, unique payment reference numbers.
- Split settings into `base` / `dev` / `prod`, with secrets only from environment variables and no insecure fallbacks.
- **Dockerfile + GitHub Actions** (run tests on every push), **Sentry** for errors.
- **Staging server** on Render, with managed PostgreSQL 16 and Cloudflare R2 for uploads.
- Daily database backup, plus one test restore (see [DEPLOYMENT.md](DEPLOYMENT.md)).

**Done when:** a push to `main` runs the tests, and staging deploys automatically and is reachable over HTTPS.

---

## Phase 2 — Web redesign (2–3 weeks)

**Goal:** the public site and the customer portal look official and are easy to use.

Apply the AWAS Design System to the Django templates:
1. **Shared layouts:** `base_public.html`, `base_customer.html` and `base_staff.html`, with the official strip, header and footer. Map the tokens onto Bootstrap variables so existing pages improve straight away.
2. **Public pages:** landing (advisories, services, rates + estimator, office info), contact, about, water updates.
3. **Account pages:** sign in with an error summary, create account one question per page, password reset.
4. **Customer portal:** home with the statement summary, bills list, bill detail, pay (QR + proof upload), payment history, complaints.
5. Accessibility pass: keyboard use, visible focus, labels, a 200% zoom test, and a phone-width check.

**Needs from the barangay:** the official seal, real office address, phone number, hours and current water rates.

**Done when:** a non-technical tester can register, find their bill and upload a payment proof without help.

---

## Phase 3 — Staff automation (2–3 weeks)

**Goal:** staff with little tech experience can do a month's billing in minutes.

- **Bulk billing upload wizard:** download a pre-filled Excel template, upload it, review rows marked ✅/⚠️/❌ in plain language, submit, with 24-hour undo. Models: `BillingBatch` and `BillingBatchRow`.
- **New staff home:** a "Today's work" task list (check payments · 7 waiting) with large buttons and no jargon.
- **Daily scheduled job** (management command + cron): mark bills overdue, send due-soon and disconnection reminders.
- **Email (Brevo) and SMS (Semaphore)** for a new bill, payment verified, payment rejected and complaint answered.
- A one-page printed guide for staff, plus a 30-minute training session.

**Done when:** a staff member bills a whole purok from a spreadsheet by themselves, and the customers receive an SMS.

---

## Phase 4 — Mobile API (2 weeks)

**Goal:** a secure, documented API that the app (and anything later) can use.

- An `api/` app with DRF, SimpleJWT and drf-spectacular, served at `/api/v1/`.
- Customer endpoints: profile, bills, bill detail, consumption history, submit proof, payments, receipts (PDF), water updates, complaints.
- Staff endpoints: route list, submit meter readings (idempotent), the proof verification queue.
- Permission tests, including "customer A cannot see customer B's bills", plus rate limiting on login.

**Done when:** the OpenAPI docs load at `/api/v1/schema/` and every endpoint has a test.

---

## Phase 5 — Customer mobile app MVP (3–4 weeks)

**Goal:** a customer checks and pays their water bill from their phone.

- **Expo React Native + TypeScript**: Expo Router, TanStack Query, React Native Paper themed with the design tokens.
- Screens: sign in, home (amount due + usage chart), bills, bill detail, pay (QR + upload proof), history + receipt, advisories, profile.
- Types generated from the OpenAPI schema, so API changes show up as errors.
- Android first (most households), with an internal APK for testers.

**Done when:** on a real Android phone a customer logs in, sees their bill and uploads a proof; staff verify it on the web; the app shows **Paid**.

---

## Phase 6 — Push notifications + staff meter mode (3 weeks)

**Goal:** customers are reminded automatically, and meter readers stop using paper.

- **Expo Push**: a `DeviceToken` model, plus pushes for a new bill, due soon, payment verified and a purok advisory.
- **Staff meter mode** in the same app: route list by purok, enter readings, **works offline** and syncs when back online, with no duplicate bills.
- Stagger large sends so 8 puroks don't hit the server at once.

**Done when:** 5 readings entered in airplane mode sync correctly on reconnect, and a push arrives for each event.

---

## Phase 7 — Online payments (optional, 2 weeks)

**Goal:** pay by GCash or Maya without uploading a screenshot.

- **PayMongo** checkout (GCash, Maya, cards), with signed webhooks that call the same `apply_payment_to_bill()`.
- Idempotency keys so a payment can never be applied twice.
- Keep QR + proof as a fallback. Remove the PayPal and PayMaya stubs.
- Needs: a business or barangay PayMongo account and a decision on who pays the fees.

**Done when:** a test payment in PayMongo's test mode marks the bill Paid within seconds, and a replayed webhook changes nothing.

---

## Phase 8 — Pilot & launch (2–4 weeks)

**Goal:** real households use it, and the barangay trusts it.

1. **Data migration:** import existing customers, meters and the last 3–6 months of readings (reuse the upload wizard).
2. **Pilot one purok** for one full billing cycle, running in parallel with paper bills.
3. Collect feedback from staff and households and fix the top issues.
4. **Roll out to all 8 puroks**, publish the Android app on the Play Store, and announce it at the barangay hall.
5. Privacy notice (Data Privacy Act of 2012), terms of use, and a named data protection contact.

**Done when:** one full month is billed and collected through AWAS for every purok, and the totals match the treasurer's records.

---

## Phase 9 — Operate & improve (ongoing)

- Monthly: check Sentry errors, backups and the storage bill; apply Django security releases.
- Yearly: review rates, renew domains and certificates, plan the next Django LTS upgrade (6.2 LTS, due April 2027; 5.2 is supported until April 2028).
- Later ideas, in order of value: an iOS release, a photo of the handwritten logbook → readings (AI-assisted), leak or unusual-usage alerts, a treasurer report export, multiple barangays on one system.

---

## Timeline at a glance

| Phase | Weeks (1 dev) | Weeks (2 devs, parallel) |
|---|---|---|
| 0 Stabilise | 1–2 | 1–2 |
| 1 Foundation | 1–2 | 1–2 |
| 2 Web redesign | 2–3 | 2–3 *(dev A)* |
| 3 Staff automation | 2–3 | 2–3 *(dev A)* |
| 4 API | 2 | 2 *(dev B, alongside 2)* |
| 5 Customer app | 3–4 | 3–4 *(dev B, alongside 3)* |
| 6 Push + meter mode | 3 | 3 |
| 7 Online payments | 2 | 2 *(optional)* |
| 8 Pilot & launch | 2–4 | 2–4 |
| **Total** | **~18–25 weeks (4½–6 months)** | **~13–18 weeks (3–4½ months)** |

---

## Work that runs through every phase

| Area | Rule |
|---|---|
| Testing | Every money-related change gets a test before merge |
| Security | POST-only for changes, permission checks per role, no secrets in git, HTTPS everywhere |
| Data | Never edit `amount_paid` outside the service; every money change is in the audit log |
| Design | Every new screen uses the design system components; no one-off colours or fonts |
| Docs | Update these docs when a decision changes; keep `COMMANDS.md` current |
| People | Show staff each phase before it goes live; their feedback decides the wording |

## Decisions needed before Phase 2

1. Registration policy: open sign-up with a meter ID, or admin approval?
2. Official seal, contact details and current rates from the barangay.
3. Hosting budget (staging + production is roughly ₱1,500–3,000 per month at this scale).
4. Whether online payments (Phase 7) are wanted, and whose account they use.
5. Whether staff meter mode (Phase 6) replaces paper readings or runs alongside them.
