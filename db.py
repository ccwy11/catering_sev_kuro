"""Storage layer.

Uses SQLAlchemy Core so the same code runs on local SQLite now and on Neon
(Postgres) later: just set DATABASE_URL=postgresql+psycopg://... and install
psycopg[binary].
"""
import json
import os
import secrets
import string
from datetime import datetime, timezone

from sqlalchemy import (
    Column, Float, ForeignKey, Integer, MetaData, String, Table, Text,
    UniqueConstraint, create_engine, delete, func, insert, inspect, select, text, update,
)

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///catering.db")
engine = create_engine(DATABASE_URL, future=True, pool_pre_ping=True)
md = MetaData()

events = Table(
    "events", md,
    Column("id", Integer, primary_key=True),
    Column("public_code", String(16), unique=True, nullable=False),   # participant link
    Column("admin_token", String(40), unique=True, nullable=False),   # organiser link
    Column("company", String(200)),
    Column("contact_name", String(120), nullable=False),
    Column("phone", String(40), nullable=False),
    Column("email", String(200)),
    Column("delivery_date", String(10), nullable=False),  # YYYY-MM-DD (HK time)
    Column("delivery_time", String(5), nullable=False),   # HH:MM
    Column("headcount", Integer, nullable=False),
    Column("address", Text, nullable=False),
    Column("notes", Text),
    Column("mode", String(16)),                 # 'organise' | 'direct' | None (not chosen yet)
    Column("status", String(16), nullable=False, default="open"),  # open | confirmed | cancelled
    Column("next_pickup_no", Integer, nullable=False, default=1),
    Column("created_at", String(32), nullable=False),
    Column("updated_at", String(32), nullable=False),
    Column("confirmed_at", String(32)),
    # organiser's menu settings
    Column("menu_scope", String(16), nullable=False, server_default="all"),   # all | catering | regular
    Column("shop_scope", String(16), nullable=False, server_default="all"),   # all | sevens | kuro
    Column("budget_per_person", Float),                                        # None = no limit
    Column("hidden_items_json", Text, nullable=False, server_default="[]"),   # item ids hidden by organiser
    # sharing platters for the table (not tied to a bag number)
    Column("shared_json", Text, nullable=False, server_default="[]"),
)

orders = Table(
    "orders", md,
    Column("id", Integer, primary_key=True),
    Column("event_id", Integer, ForeignKey("events.id"), nullable=False, index=True),
    Column("pickup_no", Integer, nullable=False),
    Column("person_name", String(120), nullable=False),
    Column("edit_token", String(40), unique=True, nullable=False),
    Column("lines_json", Text, nullable=False),   # snapshot of names/prices at order time
    Column("note", Text),
    Column("total", Float, nullable=False, default=0),
    Column("added_by", String(16), nullable=False, default="self"),  # self | organiser
    Column("created_at", String(32), nullable=False),
    Column("updated_at", String(32), nullable=False),
    UniqueConstraint("event_id", "pickup_no", name="uq_event_pickup"),
)


def init_db():
    md.create_all(engine)
    _add_missing_columns()


def _add_missing_columns():
    """Tiny migration: add columns that were added to a table after it was first created."""
    insp = inspect(engine)
    with engine.begin() as c:
        for table in md.sorted_tables:
            have = {col["name"] for col in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                ddl = f'ALTER TABLE {table.name} ADD COLUMN {col.name} {col.type.compile(engine.dialect)}'
                if col.server_default is not None:
                    ddl += f" DEFAULT '{col.server_default.arg}'"
                    if not col.nullable:
                        ddl += " NOT NULL"
                c.execute(text(ddl))


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _code(n=6):
    alphabet = string.ascii_uppercase.replace("O", "").replace("I", "") + "23456789"
    return "".join(secrets.choice(alphabet) for _ in range(n))


def _row(r):
    if r is None:
        return None
    d = dict(r._mapping)
    for k in ("hidden_items_json", "shared_json"):
        if k in d:
            d[k[:-5]] = json.loads(d.pop(k) or "[]")
    return d


def set_event_menu(event_id, menu_scope, shop_scope, budget, hidden_items):
    update_event(event_id, menu_scope=menu_scope, shop_scope=shop_scope, budget_per_person=budget,
                 hidden_items_json=json.dumps(hidden_items))


def set_shared(event_id, shared_lines):
    update_event(event_id, shared_json=json.dumps(shared_lines, ensure_ascii=False))


# ── events ──────────────────────────────────────────────────────────────
def create_event(data):
    ts = now_iso()
    with engine.begin() as c:
        while True:
            code = _code()
            if not c.execute(select(events.c.id).where(events.c.public_code == code)).first():
                break
        res = c.execute(insert(events).values(
            public_code=code, admin_token=secrets.token_urlsafe(18),
            status="open", next_pickup_no=1, created_at=ts, updated_at=ts, **data,
        ))
        return get_event(res.inserted_primary_key[0], conn=c)


def get_event(event_id, conn=None):
    q = select(events).where(events.c.id == event_id)
    if conn is not None:
        return _row(conn.execute(q).first())
    with engine.connect() as c:
        return _row(c.execute(q).first())


def event_by_admin(token):
    with engine.connect() as c:
        return _row(c.execute(select(events).where(events.c.admin_token == token)).first())


def event_by_code(code):
    with engine.connect() as c:
        return _row(c.execute(select(events).where(events.c.public_code == code.upper())).first())


def update_event(event_id, **values):
    values["updated_at"] = now_iso()
    with engine.begin() as c:
        c.execute(update(events).where(events.c.id == event_id).values(**values))


def list_events():
    with engine.connect() as c:
        rows = c.execute(select(events).order_by(events.c.delivery_date, events.c.delivery_time)).all()
        counts = dict(c.execute(
            select(orders.c.event_id, func.count(orders.c.id)).group_by(orders.c.event_id)
        ).all())
    out = []
    for r in rows:
        d = _row(r)
        d["order_count"] = counts.get(d["id"], 0)
        out.append(d)
    return out


# ── orders ──────────────────────────────────────────────────────────────
def _order(r):
    d = _row(r)
    if d:
        d["lines"] = json.loads(d.pop("lines_json"))
    return d


def list_orders(event_id):
    with engine.connect() as c:
        rows = c.execute(select(orders).where(orders.c.event_id == event_id).order_by(orders.c.pickup_no)).all()
    return [_order(r) for r in rows]


def get_order(order_id):
    with engine.connect() as c:
        return _order(c.execute(select(orders).where(orders.c.id == order_id)).first())


def order_by_token(token):
    with engine.connect() as c:
        return _order(c.execute(select(orders).where(orders.c.edit_token == token)).first())


def create_order(event_id, person_name, lines, note, total, added_by):
    ts = now_iso()
    with engine.begin() as c:
        # Bump the counter first: this takes a write lock, so two people saving at the
        # same moment can never get the same pickup number.
        c.execute(update(events).where(events.c.id == event_id)
                  .values(next_pickup_no=events.c.next_pickup_no + 1))
        n = c.execute(select(events.c.next_pickup_no).where(events.c.id == event_id)).scalar_one() - 1
        res = c.execute(insert(orders).values(
            event_id=event_id, pickup_no=n, person_name=person_name,
            edit_token=secrets.token_urlsafe(18), lines_json=json.dumps(lines, ensure_ascii=False),
            note=note, total=total, added_by=added_by, created_at=ts, updated_at=ts,
        ))
        return _order(c.execute(select(orders).where(orders.c.id == res.inserted_primary_key[0])).first())


def update_order(order_id, person_name, lines, note, total):
    with engine.begin() as c:
        c.execute(update(orders).where(orders.c.id == order_id).values(
            person_name=person_name, lines_json=json.dumps(lines, ensure_ascii=False),
            note=note, total=total, updated_at=now_iso(),
        ))
    return get_order(order_id)


def delete_order(order_id):
    # Pickup numbers are never reused, so labels already printed stay correct.
    with engine.begin() as c:
        c.execute(delete(orders).where(orders.c.id == order_id))
