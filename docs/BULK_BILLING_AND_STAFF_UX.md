# Bulk Billing Upload & Simplified Staff Dashboard — Design

Related: [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md) · [MOBILE_IMPLEMENTATION_PLAN.md](MOBILE_IMPLEMENTATION_PLAN.md)

## Goals
1. Staff can **upload one billing list** (Excel/CSV). The system **cleans it up and shows it clearly**, and when staff press **Submit**, every customer gets their bill and a notification.
2. Staff who aren't comfortable with technology can run the system without help. That means fewer screens, plain words, and step-by-step flows.

---

## 1. Backend decision for the long term: **Django 5.2 LTS + PostgreSQL**

For a system that must run for years with a small team, this is the most durable choice:
- **Proven longevity:** Django has been in active use since 2005. It has a predictable **LTS release every 2 years** with 3 years of security support (5.2 → April 2028, 6.2 → 2031), so the upgrade path stays clear.
- **Stability:** few breaking changes between versions. The Node ecosystem changes much faster, so it needs more maintenance over years.
- **Features already built in** that you'd otherwise rebuild: admin panel, logins, permissions, forms, migrations, security protections.
- **Data and AI ecosystem:** Python is the best language for spreadsheet/CSV processing (`openpyxl`, `pandas`) and for AI document reading. This feature needs both.
- **No rewrite:** billing, payments, audit logs and reports already exist.

Stack: Python 3.12 · Django 5.2 LTS · Django REST Framework · PostgreSQL 16 · django-q2 (background jobs) · openpyxl. Everything else stays as described in SYSTEM_ARCHITECTURE.md.

---

## 2. Bulk Billing Upload: how it works for staff

A 4-step wizard. Each screen has **one job** and **one big button**.

```
 ① Choose            ② Upload             ③ Review                    ④ Done
 ┌──────────┐       ┌──────────┐        ┌───────────────────────┐    ┌──────────┐
 │ Month:   │       │  Drag &  │        │ ✅ 182 ready           │    │ 182 bills│
 │ Dec 2026 │ ───▶  │  drop    │ ───▶   │ ⚠️  6 please check     │──▶ │ sent ✔   │
 │ Purok: 3 │       │  file    │        │ ❌  2 cannot be billed │    │ Undo     │
 │[Download │       │          │        │ [table, fix inline]   │    │ (24 hrs) │
 │ template]│       │[Continue]│        │ [Submit 188 bills]    │    │[Print]   │
 └──────────┘       └──────────┘        └───────────────────────┘    └──────────┘
```

### Step 1: Choose month and purok, then download a ready-made template
- The system generates an **Excel file already filled in** with every active customer in that purok:

| Meter ID | Customer Name | Address | Previous Reading | **Present Reading** | Remarks |
|---|---|---|---|---|---|
| WM-0012 | Juan Dela Cruz | Purok 3, Zone A | 1,245 | *(staff types here)* | |

- **Staff only fill one column**, Present Reading. Names, meter IDs and previous readings come from the database, so they can't be mistyped. The sheet is locked except that column, and only numbers are allowed.
- **Due date and disconnection date are filled in automatically** from settings (for example, due on the 15th of the following month and disconnection 7 days after). Staff never type dates.

### Step 2: Upload
- Accepts `.xlsx`, `.xls`, `.csv`. Drag-and-drop or tap to choose (works from a phone too).
- **The system also accepts the barangay's own existing lists**, not just the template. It detects the columns automatically:

| Detected as | Recognised headers (case- and spacing-insensitive, English or Filipino) |
|---|---|
| Meter ID | meter id, meter no, meter #, account no, metro |
| Name | name, customer, pangalan, consumer |
| Previous | previous, prev, last reading, dating basa |
| Present | present, current, reading, new reading, bagong basa |

- If a column can't be identified, staff see a simple "Which column is the *Present Reading*?" dropdown, asked once.

### Step 3: Review (the system "remakes the list clearly")
The uploaded data is **cleaned, matched and checked**, then shown as a clear table with color codes and a summary at the top.

**Cleaning applied automatically**
- Trims spaces, fixes capitalisation, removes thousands separators (`1,245` → `1245`), converts text numbers, and ignores blank or total rows.
- Matches each row to a customer **by Meter ID**. If a row has no ID, it matches by name. Close spellings (for example "Juan Dela Cruz" and "Juan dela Cruz Jr.") are shown as "Did you mean…?" for staff to confirm.
- Previous reading comes from the customer's last bill when the file doesn't have it.
- **Calculates** consumption and amount with the same formula as `Bill.save()`: minimum charge for the first 10 m³, ₱15 for each m³ above that.

**Row statuses**
| Status | Meaning | Examples |
|---|---|---|
| ✅ **Ready** | Will be billed on Submit | Normal reading |
| ⚠️ **Please check** | Will be billed, but looks unusual; staff tick "OK" or correct it | Usage more than 2× the customer's 3-month average · zero usage · name matched only approximately |
| ❌ **Cannot bill** | Skipped until fixed | Meter ID not found · present reading lower than previous · customer already billed this month · empty reading · same customer listed twice · customer suspended |

- Staff can **edit the reading right in the table**. The row re-checks instantly.
- Every message is plain language, for example: *"Reading is lower than last month (1,245). Please check the meter."*
- Summary bar: **"188 bills · Total ₱42,350.00 · 2 skipped"** next to a big **Submit** button.

### Step 4: Submit and done
- Bills are created in **one database transaction**: either all selected rows succeed or none do.
- Each customer gets a **push notification / SMS**: *"Your December 2026 water bill is ₱245.00. Due Jan 15."* Notifications go out gradually in the background.
- The results screen offers **Print summary** (PDF list for the barangay records), **Download skipped rows** (to fix and re-upload), and **Undo this upload**. Undo is available for 24 hours, and only for bills that have no payments yet.
- The original file is stored with the batch for audit purposes.

### Optional phase: photo of a handwritten logbook (AI-assisted)
Some meter readers write on paper. Staff can **take a photo of the logbook page**. An AI vision model (e.g., Claude) reads the meter IDs and readings into the same Step 3 review table, where staff confirm every row before anything is billed. AI only fills in the draft; a human always approves. This comes after the Excel flow is working.

---

## 3. Data model (new)

```python
class BillingBatch(models.Model):
    billing_month, due_date, disconnection_date
    purok (nullable = all)
    source_file (FileField)          # original upload, kept for audit
    status: draft | submitted | undone
    uploaded_by, created_at, submitted_at, undone_at
    total_rows, ready_rows, warning_rows, error_rows, total_amount

class BillingBatchRow(models.Model):
    batch (FK), row_number, raw_data (JSON)      # exactly what was in the file
    customer (FK, nullable), match_type: meter_id | name_exact | name_fuzzy | none
    previous_reading, present_reading, consumption, amount
    status: ready | warning | error | excluded
    message (plain-language text), confirmed_by_staff (bool)
    bill (FK, nullable)                          # set on submit
```
- `Bill` gains `batch = FK(BillingBatch, null=True)` so an undo knows exactly which bills to remove.
- The existing unique constraint (customer, billing_month) still blocks double billing, even if two staff upload at the same time.

## 4. Code layout (Django)

| File | Responsibility |
|---|---|
| `billing/importer/reader.py` | Read xlsx/csv (openpyxl / csv), detect header row and columns |
| `billing/importer/cleaner.py` | Normalise text and numbers, drop blank/total rows |
| `billing/importer/matcher.py` | Match by meter ID, then name (exact, then fuzzy with `rapidfuzz`) |
| `billing/importer/validator.py` | Status rules from Step 3; reuses the charge formula from `billing/services.py` |
| `billing/importer/template.py` | Generate the pre-filled, locked Excel template |
| `billing/services.py` | `submit_batch(batch, staff)` and `undo_batch(batch, staff)`, atomic, with audit and notifications |
| `billing/views_import.py` + `templates/staff/import/step1-4.html` | Wizard pages (HTMX for inline row editing) |
| `api/` | Same endpoints for the mobile staff mode later |
| `billing/tests/test_importer.py` | Messy-file fixtures: wrong headers, commas, blanks, duplicates, lower readings |

Uploads are capped at 5 MB / 5,000 rows. Files are processed in a background job when large, so the page never times out.

---

## 5. Simplifying the staff dashboard

### Principles
1. **Task-based home screen:** show what needs doing, not raw statistics.
2. **One screen = one job**, guided by wizards with Back/Next.
3. **Plain words** (English/Filipino toggle): "Payments to check", not "Pending payment proofs".
4. **Hide what staff don't need.** Refunds, audit logs, overrides and settings are visible to admins only.
5. **Safe by design:** confirmation for important actions, **Undo** instead of scary warnings, and nothing can be deleted by accident.
6. **Large touch targets** (works on a tablet or phone), large readable text, high contrast.

### New staff home
```
 Good morning, Maria 👋                          Today: Dec 16, 2026
 ┌──────────────────────┐ ┌──────────────────────┐ ┌──────────────────────┐
 │ 📄 Upload Readings    │ │ ✅ Check Payments     │ │ 💵 Record Cash        │
 │ Purok 3, 5 not yet   │ │ 7 waiting            │ │ Payment              │
 │ billed this month    │ │                      │ │                      │
 └──────────────────────┘ └──────────────────────┘ └──────────────────────┘
 ┌──────────────────────┐ ┌──────────────────────┐ ┌──────────────────────┐
 │ 📢 Post Announcement  │ │ 🔎 Find a Customer    │ │ 💬 Complaints         │
 │                      │ │ name or meter ID     │ │ 3 new                │
 └──────────────────────┘ └──────────────────────┘ └──────────────────────┘
          This month: ₱128,400 billed · ₱96,250 collected (75%) · 41 unpaid
```

### Simplified flows
| Task | Today | New |
|---|---|---|
| Billing | Create bills one at a time in a form with dates and dropdowns | Bulk upload wizard (above) |
| Check payment proofs | Table → verify page → choose radio option → type reason | Card with the screenshot enlarged and **[✔ Correct] [✖ Wrong]** buttons; the reason is needed only when rejecting (quick-pick reasons) |
| Cash payment | Search page → bill list → form | One search box → tap customer → amount pre-filled → **Save & Print receipt** |
| Find customer | Filters page | One search box (name, meter ID or phone) with instant results |
| Announcement | Form with type, priority, comma-separated puroks | Pick type → write message → tap purok chips (or "All") → preview of the phone notification → Send |

### Support for staff
- A **"?" help button** on every screen, with a short GIF or video of the task.
- A **one-page printed guide** per task (Filipino and English).
- **Practice mode:** a demo account with sample data (the `seed_data` command), so staff can practise safely.

---

## 6. Build order
1. Backend prerequisites: services layer, double-count fix, Django 5.2 upgrade (see SYSTEM_ARCHITECTURE.md).
2. **Bulk upload, Excel template path:** template download → upload → review → submit → undo.
3. Accept the barangay's own file formats (column detection + name matching).
4. New staff home + simplified payment-check and cash-payment flows; admin-only menu items.
5. Notifications on submit (push/SMS) once the mobile app is live.
6. Optional: photo-of-logbook AI reading.

## 7. Done when
- A staff member who has never used the system can bill a whole purok from the template **in under 10 minutes without help** (test with real staff).
- A deliberately messy test file (wrong headers, commas in numbers, a blank row, a duplicate, a lower reading, an unknown meter) produces exactly the expected ✅/⚠️/❌ results.
- Uploading the same file twice never creates duplicate bills.
- Undo removes only that batch's unpaid bills and records it in the audit log.
