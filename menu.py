"""Menu loading (Google Sheet or local CSV), per-person rules, validation and summaries.

The menu is four tabs: items, options, rules, tags (same columns as data/menu_*.csv).
Where it is read from, first match wins:
  0. MENU_SHEET_URL: the sheet's "Publish to web" link as Microsoft Excel (…/pub?output=xlsx): all tabs in one go
  1. MENU_SHEET_ID: a Google Sheet shared as "Anyone with the link: Viewer"; tabs read by name
  2. MENU_ITEMS_CSV_URL / MENU_OPTIONS_CSV_URL / MENU_RULES_CSV_URL / MENU_TAGS_CSV_URL ("Publish to web" CSV links)
  3. data/menu_items.csv, menu_options.csv, menu_rules.csv, menu_tags.csv
"""
import csv
import io
import os
import re
import ssl
import time
import urllib.parse
import urllib.request
from collections import Counter, OrderedDict
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
SHEET_URL = os.environ.get("MENU_SHEET_URL", "").strip()
SHEET_ID = os.environ.get("MENU_SHEET_ID", "").strip()
TAB_URLS = {t: os.environ.get(f"MENU_{t.upper()}_CSV_URL", "").strip() for t in ("items", "options", "rules", "tags")}
CACHE_SECONDS = int(os.environ.get("MENU_CACHE_SECONDS", "300"))

# Placeholder brand colours until the real assets arrive.
SHOPS = OrderedDict([
    ("sevens", {"id": "sevens", "label": "SEVENS", "label_zh": "七道", "tagline": "Modern two-dish rice · warm bowls",
                "color": "#2f7d4f", "soft": "#e5f1e9"}),
    ("kuro", {"id": "kuro", "label": "KURO KARE", "label_zh": "", "tagline": "Kuro curry · kamameshi · udon",
              "color": "#c9730c", "soft": "#fbecd6"}),
])

# Used only if the sheet has no rules tab.
DEFAULT_RULES = [
    {"kind": "main", "label": "Main", "label_zh": "", "hint": "Pick 1 set or main", "min": 1, "max": 1},
    {"kind": "snack", "label": "Snack", "label_zh": "", "hint": "Optional · up to 1", "min": 0, "max": 1},
    {"kind": "drink", "label": "Drink", "label_zh": "", "hint": "Optional · up to 1", "min": 0, "max": 1},
]

_cache = {"at": 0.0, "menu": None, "error": None}


def _ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:  # fall back to the system store
        return ssl.create_default_context()


SSL_CTX = _ssl_context()


def _truthy(v, default=True):
    s = str(v or "").strip().lower()
    if not s:
        return default
    return s in ("true", "1", "yes", "y", "✓", "x")


def _num(v):
    try:
        f = float(str(v).replace("$", "").replace(",", "").strip() or 0)
    except ValueError:
        return 0
    return int(f) if f.is_integer() else f


def _url_for(tab):
    if SHEET_ID:
        return (f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/gviz/tq?tqx=out:csv&headers=1&sheet="
                + urllib.parse.quote(tab))
    return TAB_URLS[tab]


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _read_published_xlsx(url):
    """Download the published workbook once and return {tab: rows}."""
    from openpyxl import load_workbook
    req = urllib.request.Request(url, headers={"User-Agent": "catering-hub"})
    with urllib.request.urlopen(req, timeout=20, context=SSL_CTX) as r:
        data = r.read()
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    out = {}
    for ws in wb:
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue
        header = [_cell(h).strip().lower() for h in rows[0]]
        tab_rows = []
        for row in rows[1:]:
            d = {h: _cell(v).strip() for h, v in zip(header, row) if h}
            if any(d.values()):
                tab_rows.append(d)
        out[ws.title.strip().lower()] = tab_rows
    return out


def _read(tab, required=True):
    url = _url_for(tab)
    if url:
        req = urllib.request.Request(url, headers={"User-Agent": "catering-hub"})
        with urllib.request.urlopen(req, timeout=15, context=SSL_CTX) as r:
            text = r.read().decode("utf-8-sig")
    else:
        path = DATA_DIR / f"menu_{tab}.csv"
        if not path.exists():
            if required:
                raise FileNotFoundError(path)
            return []
        text = path.read_text(encoding="utf-8-sig")
    rows = []
    for row in csv.DictReader(io.StringIO(text)):
        clean = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        if any(clean.values()):
            rows.append(clean)
    return rows


_DRIVE_ID = re.compile(r"(?:/file/d/|/d/|[?&]id=)([\w-]{20,})")


def image_url(raw):
    """Turn a Google Drive share link into a direct image link; leave other URLs alone.
    The Drive file (or its folder) must be shared as "Anyone with the link"."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    if "drive.google.com" in raw or "docs.google.com" in raw:
        m = _DRIVE_ID.search(raw)
        if m:
            return f"https://lh3.googleusercontent.com/d/{m.group(1)}=w800"
    return raw if raw.startswith(("http://", "https://")) else ""


def parse_group_spec(spec):
    """'sv-veg:2;sv-sauce:0-3' -> [('sv-veg', 2, 2), ('sv-sauce', 0, 3)]"""
    out = []
    for part in (spec or "").replace(",", ";").split(";"):
        part = part.strip()
        if not part:
            continue
        gid, _, rng = part.partition(":")
        lo, _, hi = (rng or "1").partition("-")
        lo = int(lo or 0)
        out.append((gid.strip(), lo, int(hi) if hi else lo))
    return out


def _build(item_rows, option_rows, rule_rows, tag_rows):
    tags = OrderedDict()
    for t in tag_rows:
        if t.get("tag"):
            tags[t["tag"].lower()] = {"tag": t["tag"].lower(), "icon": t.get("icon", ""),
                                      "label": t.get("label") or t["tag"], "label_zh": t.get("label_zh", "")}

    rules = []
    for r in rule_rows:
        if not r.get("kind"):
            continue
        rules.append({"kind": r["kind"].lower(), "label": r.get("label") or r["kind"].title(),
                      "label_zh": r.get("label_zh", ""), "hint": r.get("hint", ""),
                      "min": int(_num(r.get("min_per_person"))), "max": int(_num(r.get("max_per_person")) or 1)})
    rules = rules or DEFAULT_RULES

    groups = OrderedDict()
    for o in option_rows:
        if not o.get("group_id") or not o.get("option"):
            continue
        g = groups.setdefault(o["group_id"], {"id": o["group_id"], "label": o.get("group_label") or o["group_id"],
                                              "label_zh": o.get("group_label_zh", ""), "options": []})
        if _truthy(o.get("available")):
            g["options"].append({"name": o["option"], "name_zh": o.get("option_zh", ""),
                                 "extra": _num(o.get("extra_price"))})

    items = []
    for pos, r in enumerate(item_rows):
        if not r.get("id") or not r.get("name"):
            continue
        shop = r.get("shop", "").lower()
        if shop not in SHOPS:
            continue
        item_groups = [{**groups[gid], "min": lo, "max": hi}
                       for gid, lo, hi in parse_group_spec(r.get("option_groups")) if gid in groups]
        item_tags = [tags.get(t.strip().lower(), {"tag": t.strip().lower(), "icon": "", "label": t.strip(), "label_zh": ""})
                     for t in (r.get("tags") or "").replace(",", ";").split(";") if t.strip()]
        items.append({
            "id": r["id"], "shop": shop, "category": r.get("category") or "Other",
            "name": r["name"], "name_zh": r.get("name_zh", ""),
            "description": r.get("description", ""), "description_zh": r.get("description_zh", ""),
            "portion": r.get("portion", ""), "serves": int(_num(r.get("serves")) or 1),
            "price": _num(r.get("price")), "kind": (r.get("kind") or "extra").lower(), "tags": item_tags,
            "groups": item_groups, "available": _truthy(r.get("available")),
            "catering_only": _truthy(r.get("catering_only"), default=False),
            "sort": _num(r.get("sort")) if r.get("sort") else 100000 + pos,
            "image_url": image_url(r.get("image_url", "")),
        })
    items.sort(key=lambda i: i["sort"])
    return {"items": OrderedDict((i["id"], i) for i in items), "groups": groups, "rules": rules, "tags": tags}


def load_menu(force=False):
    if not force and _cache["menu"] and time.time() - _cache["at"] < CACHE_SECONDS:
        return _cache["menu"]
    try:
        if SHEET_URL:
            tabs = _read_published_xlsx(SHEET_URL)
            if "items" not in tabs:
                raise ValueError("published sheet has no 'items' tab")
            menu = _build(tabs["items"], tabs.get("options", []), tabs.get("rules", []), tabs.get("tags", []))
        else:
            menu = _build(_read("items"), _read("options", False), _read("rules", False), _read("tags", False))
        menu["source"] = ("Google Sheet" if SHEET_URL or SHEET_ID or TAB_URLS["items"] else "local CSV (data/)")
        menu["loaded_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _cache.update(at=time.time(), menu=menu, error=None)
    except Exception as e:  # keep serving the last good menu if the sheet is unreachable
        _cache["error"] = f"{type(e).__name__}: {e}"
        _cache["at"] = time.time()
        if not _cache["menu"]:
            raise
    return _cache["menu"]


def menu_error():
    return _cache["error"]


def rules():
    return load_menu()["rules"]


def in_scope(item, ev):
    """Does the organiser's menu setting allow this item? (ev=None → everything)"""
    if not ev:
        return True
    scope = ev.get("menu_scope") or "all"
    if scope == "catering" and not item["catering_only"]:
        return False
    if scope == "regular" and item["catering_only"]:
        return False
    if (ev.get("shop_scope") or "all") not in ("all", item["shop"]):
        return False
    return True


def person_items(ev=None, apply_hidden=True):
    """Items one person may pick for this event."""
    m = load_menu()
    kinds = {r["kind"] for r in m["rules"]}
    hidden = set(ev.get("hidden_items") or []) if ev and apply_hidden else set()
    return [i for i in m["items"].values()
            if i["available"] and i["kind"] in kinds and in_scope(i, ev) and i["id"] not in hidden]


def share_items(ev=None):
    """Platters / group items the organiser can add for the table."""
    return [i for i in load_menu()["items"].values() if i["available"] and i["kind"] == "share" and in_scope(i, ev)]


def public_menu(ev=None):
    """Menu shape sent to the browser."""
    items = person_items(ev)
    rules_ = [r for r in rules() if any(i["kind"] == r["kind"] for i in items)]
    return {"shops": [s for s in SHOPS.values() if any(i["shop"] == s["id"] for i in items)], "rules": rules_,
            "items": items, "budget": (ev or {}).get("budget_per_person"),
            "has_catering": any(i["catering_only"] for i in items), "has_regular": any(not i["catering_only"] for i in items)}


def display_name(item):
    p = (item.get("portion") or "").strip()
    return f"{item['name']} · {p}" if p and p.lower() not in ("1 pax", "1 set") else item["name"]


# ── validation ──────────────────────────────────────────────────────────
def build_lines(payload, ev=None, keep_ids=()):
    """Validate a picker submission and return (lines, total). Raises ValueError with a readable message.
    keep_ids: items already in the order being edited stay allowed even if the organiser hid them later."""
    m = load_menu()
    allowed = {i["id"]: i for i in person_items(ev)}
    for iid in keep_ids:
        if iid in m["items"] and iid not in allowed and m["items"][iid]["available"]:
            allowed[iid] = m["items"][iid]
    rule_by_kind = {r["kind"]: r for r in m["rules"]}
    lines, per_kind = [], Counter()
    for raw in payload.get("lines") or []:
        item = allowed.get(str(raw.get("item_id")))
        if not item:
            raise ValueError("One of the items is no longer available, please pick again.")
        chosen = raw.get("options") or {}
        opts, extra = [], 0
        for g in item["groups"]:
            picks = chosen.get(g["id"]) or []
            if not isinstance(picks, list):
                raise ValueError("Bad options.")
            valid = {o["name"]: o["extra"] for o in g["options"]}
            if len(set(picks)) != len(picks) or any(p not in valid for p in picks):
                raise ValueError(f"{item['name']}: please re-pick {g['label']}.")
            if not g["min"] <= len(picks) <= g["max"]:
                need = g["min"] if g["min"] == g["max"] else f"{g['min']}–{g['max']}"
                raise ValueError(f"{item['name']}: choose {need} {g['label'].lower()}.")
            for p in picks:
                opts.append({"group_id": g["id"], "group": g["label"], "name": p, "extra": valid[p]})
                extra += valid[p]
        per_kind[item["kind"]] += 1
        lines.append({
            "item_id": item["id"], "shop": item["shop"], "kind": item["kind"], "category": item["category"],
            "name": display_name(item), "name_zh": item["name_zh"], "portion": item["portion"],
            "base_price": item["price"], "options": opts, "price": item["price"] + extra,
        })
    offered = {i["kind"] for i in allowed.values()}
    for r in m["rules"]:
        n = per_kind[r["kind"]]
        if n < r["min"] and r["kind"] in offered:
            raise ValueError(f"Please pick {r['min']} {r['label'].lower()}.")
        if n > r["max"]:
            raise ValueError(f"Up to {r['max']} {r['label'].lower()} per person.")
    total = sum(l["price"] for l in lines)
    budget = (ev or {}).get("budget_per_person")
    if budget and total > budget:
        raise ValueError(f"That's {money_str(total - budget)} over the {money_str(budget)} budget per person.")
    return lines, (int(total) if float(total).is_integer() else total)


def money_str(v):
    return f"${v:,.0f}" if float(v).is_integer() else f"${v:,.1f}"


def build_shared(quantities, ev=None):
    """{item_id: qty} from the organiser form → list of shared lines."""
    allowed = {i["id"]: i for i in share_items(ev)}
    out = []
    for iid, qty in quantities.items():
        if qty <= 0:
            continue
        item = allowed.get(iid)
        if not item:
            continue
        out.append({"item_id": iid, "shop": item["shop"], "kind": "share", "category": item["category"],
                    "name": display_name(item), "name_zh": item["name_zh"], "portion": item["portion"],
                    "serves": item["serves"], "qty": min(qty, 99), "price": item["price"],
                    "subtotal": item["price"] * min(qty, 99), "options": []})
    return out


# ── summaries for organiser + kitchen ───────────────────────────────────
def option_text(line):
    return " · ".join(o["name"] for o in line["options"])


def summarise(orders, shared=()):
    kind_order = {r["kind"]: i for i, r in enumerate(rules())}
    out = OrderedDict((s, {"shop": SHOPS[s], "items": OrderedDict(), "configs": Counter(),
                           "components": OrderedDict(), "count": 0, "subtotal": 0}) for s in SHOPS)
    for o in orders:
        for l in o["lines"]:
            s = out.get(l["shop"])
            if not s:
                continue
            key = (kind_order.get(l["kind"], 99), l["category"], l["name"])
            it = s["items"].setdefault(key, {"name": l["name"], "name_zh": l.get("name_zh", ""),
                                             "category": l["category"], "kind": l["kind"], "qty": 0, "subtotal": 0})
            it["qty"] += 1
            it["subtotal"] += l["price"]
            s["count"] += 1
            s["subtotal"] += l["price"]
            if l["options"]:
                s["configs"][(l["name"], option_text(l))] += 1
                for op in l["options"]:
                    s["components"].setdefault(op["group"], Counter())[op["name"]] += 1
    for l in shared:
        s = out.get(l["shop"])
        if not s:
            continue
        key = (98, l["category"], l["name"])
        it = s["items"].setdefault(key, {"name": l["name"], "name_zh": l.get("name_zh", ""), "category": l["category"],
                                         "kind": "share", "qty": 0, "subtotal": 0})
        it["qty"] += l["qty"]
        it["subtotal"] += l["subtotal"]
        s["count"] += l["qty"]
        s["subtotal"] += l["subtotal"]
    for s in out.values():
        s["items"] = [v for _, v in sorted(s["items"].items(), key=lambda kv: kv[0])]
        s["configs"] = sorted(((n, t, q) for (n, t), q in s["configs"].items()), key=lambda x: (x[0], -x[2]))
        s["components"] = [(g, c.most_common()) for g, c in s["components"].items()]
    return out
