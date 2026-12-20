"""Build the Google-Sheet-ready workbook from data/menu_*.csv.

    .venv/bin/python scripts/build_menu_sheet.py
    → sheets/catering_menu.xlsx  (upload to Google Drive → opens as a Google Sheet)

All cells are stored as plain text so Google Sheets doesn't re-guess types
(which can blank out cells when the app reads the sheet).
"""
import csv
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = ROOT / "sheets" / "catering_menu.xlsx"

HEAD_FILL = PatternFill("solid", fgColor="2A2420")
HEAD_FONT = Font(bold=True, color="FFFFFF")
REQ_FILL = PatternFill("solid", fgColor="C9730C")
NOTE_FILL = PatternFill("solid", fgColor="FFF3CF")
SHOP_FILL = {"sevens": PatternFill("solid", fgColor="E5F1E9"), "kuro": PatternFill("solid", fgColor="FBECD6")}

# Column help (shown as header comments, and in the README tab). * = required
HELP = {
    "items": {
        "id": "* Unique id, lowercase-with-dashes, never change once orders exist. e.g. sv-cat-set-salmon",
        "shop": "* sevens | kuro",
        "category": "* Section heading in the picker, e.g. 'Catering Sets 定食'",
        "name": "* English name",
        "name_zh": "Chinese name",
        "description": "English description / what's included",
        "description_zh": "Chinese description",
        "portion": "Size shown to customers: '1 pax', '3 pcs', '1 cup', 'Platter · 6 pax', 'Whole (6 pax)'",
        "serves": "How many people this feeds (number). 1 for individual items",
        "price": "* HKD, number only (no $)",
        "kind": "* main | snack | soup | drink | dessert | extra | share. Must match the rules tab; "
                "'share' = platters for the group (not in the per-person picker yet)",
        "tags": "Allergen/diet tags from the tags tab, separated by ; e.g. seafood;alcohol",
        "option_groups": "Only for build-your-own items: group_id:count;group_id:min-max (groups in options tab)",
        "available": "TRUE / FALSE. FALSE hides it without deleting",
        "catering_only": "TRUE if only on the catering menu (not on Eats365)",
        "sort": "Order in the picker (smaller first). Leave gaps: 10, 20, 30…",
        "image_url": "Photo link (not shown yet)",
        "source": "Where this row came from (PDF name, Eats365, colleague)",
        "notes": "Internal notes / things to check. Not shown to customers",
    },
    "options": {
        "group_id": "* Id used in items.option_groups, e.g. sv-veg",
        "group_label": "* Heading shown, e.g. Veggies",
        "group_label_zh": "Chinese heading",
        "option": "* Choice name",
        "option_zh": "Chinese choice name",
        "extra_price": "Extra HKD on top of the item price (0 if none)",
        "available": "TRUE / FALSE",
    },
    "rules": {
        "kind": "* Matches items.kind",
        "label": "* Section title in the picker",
        "label_zh": "Chinese section title",
        "hint": "Small grey text next to the title",
        "min_per_person": "* 1 = required, 0 = optional",
        "max_per_person": "* Most one person can pick in this section",
    },
    "tags": {
        "tag": "* Code used in items.tags",
        "icon": "Emoji shown",
        "label": "* English label",
        "label_zh": "Chinese label",
    },
}
WIDTHS = {"id": 26, "name": 40, "name_zh": 24, "description": 46, "description_zh": 30, "category": 26,
          "portion": 16, "notes": 40, "source": 30, "option_groups": 30, "option": 34, "group_label": 16,
          "hint": 34, "label": 22}
DROPDOWNS = {
    "items": {"shop": "sevens,kuro", "kind": "main,snack,soup,drink,dessert,extra,share",
              "available": "TRUE,FALSE", "catering_only": "TRUE,FALSE"},
    "options": {"available": "TRUE,FALSE"},
}

README = [
    ("SEVENS × KURO KARE · Catering menu sheet", None),
    ("", None),
    ("This sheet IS the menu for the group-order site. Edit it, then press “Refresh menu from sheet” on /ops "
     "(it also refreshes by itself every 5 minutes).", None),
    ("", None),
    ("Tabs", "bold"),
    ("items: one row per thing a customer can order. Different sizes = different rows "
     "(e.g. Siu Mai 3 pcs / 6-pax platter / 12-pax platter).", None),
    ("options: choices inside build-your-own sets (e.g. pick 2 veggies). Leave empty for fixed sets.", None),
    ("rules: what ONE person may pick: e.g. 1 main required, up to 1 snack/soup/drink/dessert.", None),
    ("tags: allergen & diet legend used in items.tags.", None),
    ("", None),
    ("Rules of thumb", "bold"),
    ("• Don't rename the tabs or the header row. Orange headers are required.", None),
    ("• Never change an id once orders exist. To retire an item set available = FALSE.", None),
    ("• Prices are numbers only (88, not $88).", None),
    ("• Hover a header cell to see what it means.", None),
    ("", None),
    ("Connecting the site", "bold"),
    ("Share → General access → “Anyone with the link” → Viewer. Copy the id from the URL "
     "(docs.google.com/spreadsheets/d/<THIS PART>/edit) and set MENU_SHEET_ID=<id> for the app.", None),
    ("", None),
    ("Columns", "bold"),
]


def read_csv(tab):
    with open(DATA / f"menu_{tab}.csv", encoding="utf-8-sig") as f:
        r = csv.reader(f)
        return next(r), list(r)


def build():
    wb = Workbook()
    ws = wb.active
    ws.title = "README"
    for text, style in README:
        ws.append([text])
        if style:
            ws.cell(ws.max_row, 1).font = Font(bold=True, size=12)
    ws["A1"].font = Font(bold=True, size=16)
    for tab, cols in HELP.items():
        ws.append([f"{tab}"])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
        for c, h in cols.items():
            ws.append([f"   {c}", h])
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 110
    for row in ws.iter_rows():
        for c in row:
            c.alignment = Alignment(wrap_text=False, vertical="top")

    for tab in ("items", "options", "rules", "tags"):
        header, rows = read_csv(tab)
        sh = wb.create_sheet(tab)
        sh.append(header)
        for r in rows:
            sh.append(r)
        for i, col in enumerate(header, start=1):
            cell = sh.cell(1, i)
            required = HELP[tab].get(col, "").startswith("*")
            cell.fill = REQ_FILL if required else HEAD_FILL
            cell.font = HEAD_FONT
            if col in HELP[tab]:
                cell.comment = Comment(HELP[tab][col], "menu")
            letter = cell.column_letter
            sh.column_dimensions[letter].width = WIDTHS.get(col, 13)
            for row in sh.iter_rows(min_row=1, max_row=max(sh.max_row, 300), min_col=i, max_col=i):
                row[0].number_format = "@"   # plain text
        sh.freeze_panes = "B2" if tab == "items" else "A2"
        sh.auto_filter.ref = sh.dimensions
        for col, values in DROPDOWNS.get(tab, {}).items():
            if col in header:
                letter = sh.cell(1, header.index(col) + 1).column_letter
                dv = DataValidation(type="list", formula1=f'"{values}"', allow_blank=True)
                sh.add_data_validation(dv)
                dv.add(f"{letter}2:{letter}1000")
        if tab == "items":
            si, ni = header.index("shop"), header.index("notes")
            for r_idx, r in enumerate(rows, start=2):
                sh.cell(r_idx, 1).fill = SHOP_FILL.get(r[si], PatternFill())
                if r[ni]:
                    sh.cell(r_idx, ni + 1).fill = NOTE_FILL
    OUT.parent.mkdir(exist_ok=True)
    wb.save(OUT)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    build()
