# SEVENS × KURO KARE · Group Catering Hub

Group lunch ordering for both brands. The customer fills one form, shares one link, everyone picks their own
set, and our team prints the kitchen sheet and numbered bag labels.

## Flow

```
Customer enquiry form (/)            date, time, headcount, address, contact
        │
        ▼
Organiser page (/o/<secret>)         choose: "let everyone pick" (share link) or "I'll order for everyone"
        │                            sees all orders, summary, estimated total, confirms
        ▼
Participant link (/j/<CODE>)         name + 1 main (required) + 1 snack + 1 drink + up to 3 extras
        │                            gets a bag number (#01, #02…) and a personal edit link
        ▼
Everything editable until 24h before delivery, then locked automatically
        │
        ▼
Team dashboard (/ops)                all upcoming orders, refresh menu, 🖨 print:
                                     packing list · kitchen sheet per brand · cut-out labels
```

## Run locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py          # http://127.0.0.1:5050
```

Team dashboard: `/ops` (password from `OPS_PASSWORD`; see `app.py` for the dev default, and **always set it in production**).

## Menu = Google Sheet

The menu has four tabs: **items**, **options**, **rules**, **tags**. Locally they live in `data/menu_*.csv`.
`sheets/catering_menu.xlsx` is the same data as a ready-made Google Sheet (README tab, column help on hover,
dropdowns, required columns in orange).

**Connect the Google Sheet (once)**
1. In the sheet: *File → Share → Publish to web → Entire document → Microsoft Excel (.xlsx) → Publish*.
2. Put the link in `.env`: `MENU_SHEET_URL=https://docs.google.com/spreadsheets/d/e/…/pub?output=xlsx`
3. After edits, press **↻ Refresh menu from sheet** on `/ops`. Google refreshes the published copy within ~5 min,
   so a change can take a few minutes to appear.

The published link is **read-only and public** (anyone with the link can see every tab, including `notes`).
Fine for the menu; never put costs or customer data in this sheet. Orders are stored in the app's database.

**Photos:** put a Google Drive share link (file shared as *Anyone with the link*) in `image_url`.
The app converts it to a direct image link (`/file/d/<id>/view` and `open?id=<id>` both work); any normal https image URL works too.

**Adding a menu (e.g. Kuro Kare catering):** give an AI agent the prompt in `docs/menu_agent_prompt.md` plus the
PDF/photo/Eats365 page; paste its rows into the items tab.

**Key ideas**
- One row per orderable size (Siu Mai 3 pcs / 6-pax platter / 12-pax platter are three rows).
- `kind` decides the picker section; the **rules** tab sets how many of each kind one person may pick
  (now: 1 main required; up to 1 snack, soup, drink, dessert; up to 3 extras).
- `kind = share` (platters, whole chicken) is stored but **not orderable yet**: group-level items are next to design.
- `tags` use the codes in the **tags** tab (allergen icons shown on each card).
- `option_groups` + the options tab are only for build-your-own sets (e.g. the Eats365 Lite Set).

To regenerate the .xlsx after editing the CSVs: `.venv/bin/python scripts/build_menu_sheet.py`.

## Organiser features

- **Catering / Regular tabs** in the picker (items with `catering_only = TRUE` vs the rest).
- **Menu & budget**: limit to catering or regular menu, one brand, a budget per person (checked on save),
  and untick specific dishes. Orders already placed are kept.
- **For the table**: platters (`kind = share`) ordered once for the group; printed as a separate packing
  section and a "TABLE" label, and counted in the kitchen totals.

## Moving to Neon later

Storage goes through SQLAlchemy (`db.py`), so it's a config change:

```bash
.venv/bin/pip install "psycopg[binary]"
export DATABASE_URL="postgresql+psycopg://USER:PASSWORD@HOST/DB?sslmode=require"
```

Tables are created automatically on start. (Copying old SQLite data across is a separate one-off script.)

## Settings (`.env.example`)

`SECRET_KEY`, `OPS_PASSWORD`, `DATABASE_URL`, `MENU_SHEET_URL`, `CUTOFF_HOURS` (24),
`SHOW_PRICES` (`false` hides all prices).

## Not done yet

- Kuro Kare catering menu (Kuro rows are Eats365 placeholders)
- Real brand colours, logos and photos (placeholders in `static/style.css` + `menu.py SHOPS`);
  see `docs/team_message_brand_assets.md`
- Deployment, email/WhatsApp notifications, payment
# catering_sev_kuro
