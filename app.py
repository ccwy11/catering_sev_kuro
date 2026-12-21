import json
import os
import secrets
from pathlib import Path


def _load_dotenv(path=Path(__file__).parent / ".env"):
    """Read KEY=VALUE lines from .env (real environment variables win)."""
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

from datetime import datetime, timedelta
from functools import wraps
from zoneinfo import ZoneInfo

from flask import (Flask, abort, flash, jsonify, redirect, render_template, request, session,
                   url_for)

import db
import menu

HK = ZoneInfo("Asia/Hong_Kong")
CUTOFF_HOURS = int(os.environ.get("CUTOFF_HOURS", "24"))
SHOW_PRICES = os.environ.get("SHOW_PRICES", "true").lower() != "false"
OPS_PASSWORD = os.environ.get("OPS_PASSWORD", "sevens-kuro")  # change in production!

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or "dev-only-set-SECRET_KEY-in-production"
db.init_db()


# ── helpers ─────────────────────────────────────────────────────────────
def now_hk():
    return datetime.now(HK)


def delivery_dt(ev):
    return datetime.strptime(f"{ev['delivery_date']} {ev['delivery_time']}", "%Y-%m-%d %H:%M").replace(tzinfo=HK)


def cutoff_dt(ev):
    return delivery_dt(ev) - timedelta(hours=CUTOFF_HOURS)


def is_locked(ev):
    return ev["status"] == "cancelled" or now_hk() >= cutoff_dt(ev)


def money(v):
    if v is None:
        return ""
    return f"${v:,.0f}" if float(v).is_integer() else f"${v:,.1f}"


@app.template_filter("dt")
def fmt_dt(d):
    return d.strftime("%a %d %b %Y, %H:%M")


@app.template_filter("date_nice")
def fmt_date(s):
    return datetime.strptime(s, "%Y-%m-%d").strftime("%a %d %b %Y")


def static_version():
    """Changes whenever CSS/JS change, so phones don't keep an old cached copy after a deploy."""
    static = Path(__file__).parent / "static"
    return str(int(max(f.stat().st_mtime for f in static.iterdir() if f.is_file())))


@app.context_processor
def inject():
    return {"STATIC_V": static_version(), "money": money, "SHOW_PRICES": SHOW_PRICES, "SHOPS": menu.SHOPS, "option_text": menu.option_text,
            "CUTOFF_HOURS": CUTOFF_HOURS}


def event_ctx(ev):
    orders = db.list_orders(ev["id"])
    last_change = max((o["updated_at"] for o in orders), default=None)
    return {
        "ev": ev, "orders": orders, "summary": menu.summarise(orders, ev["shared"]),
        "shared": ev["shared"], "shared_total": sum(l["subtotal"] for l in ev["shared"]),
        "grand_total": sum(o["total"] for o in orders) + sum(l["subtotal"] for l in ev["shared"]),
        "delivery": delivery_dt(ev), "cutoff": cutoff_dt(ev), "locked": is_locked(ev),
        "changed_after_confirm": bool(ev["confirmed_at"] and last_change and last_change > ev["confirmed_at"]),
    }


EVENT_FIELDS = ["company", "contact_name", "phone", "email", "delivery_date", "delivery_time", "headcount",
                "address", "notes"]


def read_event_form(form):
    data = {f: (form.get(f) or "").strip() for f in EVENT_FIELDS}
    errors = []
    for f, label in [("contact_name", "Contact name"), ("phone", "Phone"), ("delivery_date", "Date"),
                     ("delivery_time", "Time"), ("address", "Delivery address")]:
        if not data[f]:
            errors.append(f"{label} is required.")
    try:
        data["headcount"] = int(data["headcount"])
        if data["headcount"] < 1:
            raise ValueError
    except ValueError:
        errors.append("Number of people must be at least 1.")
    if data["delivery_date"] and data["delivery_time"]:
        try:
            when = delivery_dt(data)
            if when - timedelta(hours=CUTOFF_HOURS) <= now_hk():
                errors.append(f"Delivery must be more than {CUTOFF_HOURS} hours from now so the team can order in time.")
        except ValueError:
            errors.append("Please enter a valid date and time.")
    # menu & budget (part of the event details)
    scope, shop = form.get("menu_scope", "all"), form.get("shop_scope", "all")
    data["menu_scope"] = scope if scope in ("all", "catering", "regular") else "all"
    data["shop_scope"] = shop if shop in ("all", "sevens", "kuro") else "all"
    try:
        data["budget_per_person"] = float(form.get("budget") or 0) or None
    except ValueError:
        errors.append("Budget must be a number (or leave it empty for no limit).")
    return data, errors


def read_hidden_items(form, ev, data):
    """Dishes the organiser unticked, limited to what the new menu/brand setting offers."""
    probe = {**ev, **data, "hidden_items": []}
    in_scope = [i["id"] for i in menu.person_items(probe, apply_hidden=False)]
    if form.get("items_submitted"):
        # Only dishes that were actually listed on the page can be unticked. Dishes that come into
        # scope because Menu/Brands just changed weren't listed, so they start visible.
        listed = set(form.getlist("listed_item"))
        shown = set(form.getlist("show_item"))
        return [i for i in in_scope if i in listed and i not in shown]
    return [i for i in ev.get("hidden_items", []) if i in in_scope]


def check_has_mains(ev, data, hidden):
    probe = {**ev, **data, "hidden_items": hidden}
    if not any(i["kind"] == "main" for i in menu.person_items(probe)):
        return "With these menu settings there would be no mains to choose from. Please widen the menu or brands."
    return None


# ── customer enquiry ────────────────────────────────────────────────────
@app.route("/", methods=["GET", "POST"])
def enquiry():
    form, errors = {}, []
    if request.method == "POST":
        form, errors = read_event_form(request.form)
        if not errors and (err := check_has_mains({}, form, [])):
            errors.append(err)
        if not errors:
            ev = db.create_event(form)
            return redirect(url_for("organiser", token=ev["admin_token"], new=1))
    min_date = (now_hk() + timedelta(hours=CUTOFF_HOURS + 1)).strftime("%Y-%m-%d")
    return render_template("enquiry.html", form=form, errors=errors, min_date=min_date)


# ── organiser ───────────────────────────────────────────────────────────
def organiser_event(token):
    ev = db.event_by_admin(token)
    if not ev:
        abort(404)
    return ev


@app.route("/o/<token>")
def organiser(token):
    ev = organiser_event(token)
    join_url = url_for("join", code=ev["public_code"], _external=True)
    shared_qty = {l["item_id"]: l["qty"] for l in ev["shared"]}
    return render_template("organiser.html", **event_ctx(ev), join_url=join_url, is_new=request.args.get("new"), open_details=bool(request.args.get("edit")),
                           share_items=menu.share_items(ev), shared_qty=shared_qty,
                           menu_choices=group_items(menu.person_items(ev, apply_hidden=False)),
                           min_date=now_hk().strftime("%Y-%m-%d"))


@app.post("/o/<token>/mode")
def set_mode(token):
    ev = organiser_event(token)
    mode = request.form.get("mode")
    if mode in ("organise", "direct"):
        db.update_event(ev["id"], mode=mode)
    return redirect(url_for("organiser", token=token) + ("#table" if mode == "direct" else "#mode"))


@app.post("/o/<token>/details")
def update_details(token):
    ev = organiser_event(token)
    if is_locked(ev):
        flash("Changes are closed for this order. Please contact us directly.", "error")
        return redirect(url_for("organiser", token=token))
    data, errors = read_event_form(request.form)
    hidden = read_hidden_items(request.form, ev, data) if not errors else []
    if not errors and (err := check_has_mains(ev, data, hidden)):
        errors.append(err)
    if errors:
        for e in errors:
            flash(e, "error")
        return redirect(url_for("organiser", token=token, edit=1) + "#details")
    db.update_event(ev["id"], hidden_items_json=json.dumps(hidden), **data)
    flash("Event details & menu saved. Orders already placed are kept as they are.", "ok")
    return redirect(url_for("organiser", token=token))


def group_items(items):
    """[(shop, [(category, [items])])] for checkbox lists."""
    out = {}
    for i in items:
        out.setdefault(i["shop"], {}).setdefault(i["category"], []).append(i)
    return [(menu.SHOPS[s], list(cats.items())) for s, cats in out.items()]


@app.post("/o/<token>/shared")
def update_shared(token):
    ev = organiser_event(token)
    if is_locked(ev):
        flash("Changes are closed for this order.", "error")
        return redirect(url_for("organiser", token=token))
    qty = {}
    for k, v in request.form.items():
        if k.startswith("qty_"):
            try:
                qty[k[4:]] = max(0, int(v or 0))
            except ValueError:
                pass
    db.set_shared(ev["id"], menu.build_shared(qty, ev))
    flash("Table items saved.", "ok")
    return redirect(url_for("organiser", token=token) + "#table")


@app.post("/o/<token>/confirm")
def confirm(token):
    ev = organiser_event(token)
    if not db.list_orders(ev["id"]):
        flash("Add at least one order before confirming.", "error")
    elif is_locked(ev):
        flash("Changes are closed for this order.", "error")
    else:
        db.update_event(ev["id"], status="confirmed", confirmed_at=db.now_iso())
        flash("Order confirmed 🎉 You (and your team) can still make changes until the cut-off.", "ok")
    return redirect(url_for("organiser", token=token))


@app.route("/o/<token>/add")
def organiser_add(token):
    ev = organiser_event(token)
    return picker(ev, None, save_url=url_for("organiser_save", token=token),
                  back_url=url_for("organiser", token=token), as_organiser=True)


@app.route("/o/<token>/order/<int:oid>")
def organiser_edit(token, oid):
    ev = organiser_event(token)
    order = db.get_order(oid)
    if not order or order["event_id"] != ev["id"]:
        abort(404)
    return picker(ev, order, save_url=url_for("organiser_save", token=token, oid=oid),
                  back_url=url_for("organiser", token=token), as_organiser=True)


@app.post("/o/<token>/save")
@app.post("/o/<token>/save/<int:oid>")
def organiser_save(token, oid=None):
    ev = organiser_event(token)
    order = db.get_order(oid) if oid else None
    if oid and (not order or order["event_id"] != ev["id"]):
        abort(404)
    res = save_order(ev, order, "organiser")
    if res.get("ok"):
        res["redirect"] = url_for("organiser", token=token) + f"#order-{res['pickup_no']}"
    return jsonify(res), (200 if res.get("ok") else 400)


@app.post("/o/<token>/order/<int:oid>/delete")
def organiser_delete(token, oid):
    ev = organiser_event(token)
    order = db.get_order(oid)
    if order and order["event_id"] == ev["id"]:
        if is_locked(ev):
            flash("Changes are closed for this order.", "error")
        else:
            db.delete_order(oid)
            flash(f"Removed #{order['pickup_no']:02d} {order['person_name']}.", "ok")
    return redirect(url_for("organiser", token=token))


# ── participants ────────────────────────────────────────────────────────
def join_event(code):
    ev = db.event_by_code(code)
    if not ev:
        abort(404)
    return ev


@app.route("/j/<code>")
def join(code):
    ev = join_event(code)
    return picker(ev, None, save_url=url_for("join_save", code=ev["public_code"]))


@app.route("/j/<code>/<edit_token>")
def join_edit(code, edit_token):
    ev = join_event(code)
    order = db.order_by_token(edit_token)
    if not order or order["event_id"] != ev["id"]:
        abort(404)
    return picker(ev, order, save_url=url_for("join_save", code=ev["public_code"], edit_token=edit_token))


@app.route("/j/<code>/<edit_token>/done")
def join_done(code, edit_token):
    ev = join_event(code)
    order = db.order_by_token(edit_token)
    if not order or order["event_id"] != ev["id"]:
        abort(404)
    return render_template("done.html", ev=ev, order=order, cutoff=cutoff_dt(ev), locked=is_locked(ev),
                           edit_url=url_for("join_edit", code=ev["public_code"], edit_token=edit_token, _external=True))


@app.post("/j/<code>/save")
@app.post("/j/<code>/save/<edit_token>")
def join_save(code, edit_token=None):
    ev = join_event(code)
    order = None
    if edit_token:
        order = db.order_by_token(edit_token)
        if not order or order["event_id"] != ev["id"]:
            abort(404)
    res = save_order(ev, order, "self")
    if res.get("ok"):
        res["redirect"] = url_for("join_done", code=ev["public_code"], edit_token=res["edit_token"])
    return jsonify(res), (200 if res.get("ok") else 400)


# ── shared picker + save ────────────────────────────────────────────────
def picker(ev, order, save_url, back_url=None, as_organiser=False):
    if is_locked(ev):
        return render_template("closed.html", ev=ev, cutoff=cutoff_dt(ev), back_url=back_url), 403
    menu_data = menu.public_menu(ev)
    if order:  # keep items already in this order visible, even if the organiser hid them since
        have = {i["id"] for i in menu_data["items"]}
        full = menu.load_menu()["items"]
        menu_data["items"] += [full[l["item_id"]] for l in order["lines"]
                               if l["item_id"] in full and l["item_id"] not in have and full[l["item_id"]]["available"]]
    return render_template("picker.html", ev=ev, order=order, save_url=save_url, back_url=back_url,
                           as_organiser=as_organiser, menu_data=menu_data, cutoff=cutoff_dt(ev),
                           delivery=delivery_dt(ev))


def save_order(ev, order, added_by):
    if is_locked(ev):
        return {"ok": False, "error": "Sorry, changes for this order are closed."}
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()[:120]
    note = (payload.get("note") or "").strip()[:500]
    if not name:
        return {"ok": False, "error": "Please enter a name so we can label the bag."}
    try:
        keep = [l["item_id"] for l in order["lines"]] if order else []
        lines, total = menu.build_lines(payload, ev, keep_ids=keep)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if order:
        order = db.update_order(order["id"], name, lines, note, total)
    else:
        order = db.create_order(ev["id"], name, lines, note, total, added_by)
    return {"ok": True, "pickup_no": order["pickup_no"], "edit_token": order["edit_token"]}


# ── ops (our team) ──────────────────────────────────────────────────────
def ops_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not session.get("ops"):
            return redirect(url_for("ops_login", next=request.path))
        return f(*a, **kw)
    return wrapper


@app.route("/ops/login", methods=["GET", "POST"])
def ops_login():
    error = None
    if request.method == "POST":
        if secrets.compare_digest(request.form.get("password", ""), OPS_PASSWORD):
            session["ops"] = True
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/ops") else url_for("ops"))
        error = "Wrong password."
    return render_template("ops_login.html", error=error)


@app.route("/ops/logout")
def ops_logout():
    session.pop("ops", None)
    return redirect(url_for("ops_login"))


@app.route("/ops")
@ops_required
def ops():
    evs = db.list_events()
    for e in evs:
        e["locked"] = is_locked(e)
        e["cutoff"] = cutoff_dt(e)
    upcoming = [e for e in evs if e["delivery_date"] >= now_hk().strftime("%Y-%m-%d")]
    past = [e for e in evs if e not in upcoming]
    m = menu.load_menu()
    return render_template("ops.html", upcoming=upcoming, past=list(reversed(past)), menu_info=m,
                           menu_error=menu.menu_error(), item_count=len(m["items"]))


@app.post("/ops/menu/refresh")
@ops_required
def ops_refresh_menu():
    try:
        m = menu.load_menu(force=True)
        err = menu.menu_error()
        if err:
            flash(f"Could not reach the sheet, still using the last menu. ({err})", "error")
        else:
            flash(f"Menu refreshed from {m['source']}: {len(m['items'])} items.", "ok")
    except Exception as e:
        flash(f"Menu refresh failed: {e}", "error")
    return redirect(url_for("ops"))


@app.post("/ops/e/<int:eid>/status")
@ops_required
def ops_status(eid):
    status = request.form.get("status")
    if status in ("open", "confirmed", "cancelled"):
        db.update_event(eid, status=status)
    return redirect(url_for("ops"))


@app.route("/ops/e/<int:eid>/print")
@ops_required
def ops_print(eid):
    ev = db.get_event(eid)
    if not ev:
        abort(404)
    return render_template("print.html", **event_ctx(ev), printed_at=now_hk())


if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", 5050)))
