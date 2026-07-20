"""SQLite persistence: mock orders, support tickets (later phases add queues/traces).

The orders table is seeded with deterministic mock data so the same order IDs
work in demos, tests, and evals. Use ``SupportStore.in_memory()`` in tests.
"""

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_email TEXT NOT NULL,
    status TEXT NOT NULL,
    items TEXT NOT NULL,            -- JSON list of {name, qty, price}
    total REAL NOT NULL,
    placed_at TEXT NOT NULL,
    dispatched_at TEXT,
    tracking_number TEXT,
    carrier TEXT
);

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    customer_email TEXT,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    category TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'normal',
    status TEXT NOT NULL DEFAULT 'open',
    order_id TEXT
);

CREATE TABLE IF NOT EXISTS traces (
    trace_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    duration_ms REAL NOT NULL,
    session_id TEXT,
    model TEXT,
    blocked INTEGER NOT NULL DEFAULT 0,
    escalated INTEGER NOT NULL DEFAULT 0,
    confidence REAL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cache_creation_input_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_input_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    guardrails TEXT,                    -- JSON summary (no raw PII)
    tool_calls TEXT,                    -- JSON list
    spans TEXT,                         -- JSON list
    reply_preview TEXT
);

CREATE TABLE IF NOT EXISTS review_queue (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    customer_email TEXT,
    customer_message TEXT NOT NULL,     -- redacted text only
    draft_answer TEXT NOT NULL,
    confidence REAL NOT NULL,
    reasons TEXT NOT NULL,              -- JSON list of strings
    trace_id TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    resolved_at TEXT,
    resolved_by TEXT,
    resolution TEXT
);
"""

_NOW = datetime(2026, 7, 19, 12, 0, tzinfo=timezone.utc)


def _iso(days_ago: float) -> str:
    return (_NOW - timedelta(days=days_ago)).isoformat()


SEED_ORDERS = [
    {
        "order_id": "ORD-1001",
        "customer_email": "alice@example.com",
        "status": "delivered",
        "items": [{"name": "Trailhead Jacket", "qty": 1, "price": 129.00}],
        "total": 129.00,
        "placed_at": _iso(12),
        "dispatched_at": _iso(11),
        "tracking_number": "NW1Z999AA10123456784",
        "carrier": "UPS",
    },
    {
        "order_id": "ORD-1002",
        "customer_email": "bob@example.com",
        "status": "dispatched",
        "items": [
            {"name": "Pro Summit Tent", "qty": 1, "price": 449.00},
            {"name": "Ground Tarp", "qty": 1, "price": 39.00},
        ],
        "total": 488.00,
        "placed_at": _iso(3),
        "dispatched_at": _iso(2),
        "tracking_number": "NW420000000000012345",
        "carrier": "FedEx",
    },
    {
        "order_id": "ORD-1003",
        "customer_email": "carol@example.com",
        "status": "processing",
        "items": [{"name": "Merino Base Layer", "qty": 2, "price": 55.00}],
        "total": 110.00,
        "placed_at": _iso(0.5),
        "dispatched_at": None,
        "tracking_number": None,
        "carrier": None,
    },
    {
        "order_id": "ORD-1004",
        "customer_email": "dan@example.com",
        "status": "processing",
        "items": [{"name": "Alpine Stove Kit", "qty": 1, "price": 89.00}],
        "total": 89.00,
        "placed_at": _iso(3.2),
        "dispatched_at": None,
        "tracking_number": None,
        "carrier": None,
    },
    {
        "order_id": "ORD-1005",
        "customer_email": "erin@example.com",
        "status": "dispatched",
        "items": [{"name": "Ridgeline Boots", "qty": 1, "price": 179.00}],
        "total": 179.00,
        "placed_at": _iso(10),
        "dispatched_at": _iso(9),
        "tracking_number": "NW9400100000000000000000",
        "carrier": "USPS",
    },
    {
        "order_id": "ORD-1006",
        "customer_email": "frank@example.com",
        "status": "cancelled",
        "items": [{"name": "Daypack 22L", "qty": 1, "price": 74.00}],
        "total": 74.00,
        "placed_at": _iso(6),
        "dispatched_at": None,
        "tracking_number": None,
        "carrier": None,
    },
    {
        "order_id": "ORD-1007",
        "customer_email": "grace@example.com",
        "status": "refunded",
        "items": [{"name": "Trail Poles (pair)", "qty": 1, "price": 64.00}],
        "total": 64.00,
        "placed_at": _iso(25),
        "dispatched_at": _iso(24),
        "tracking_number": "NW1Z999AA10198765432",
        "carrier": "UPS",
    },
    {
        "order_id": "ORD-1008",
        "customer_email": "hana@example.com",
        "status": "delivered",
        "items": [
            {"name": "Pro Ridgeline Boots", "qty": 1, "price": 219.00},
            {"name": "Wool Socks 3-pack", "qty": 1, "price": 24.00},
        ],
        "total": 243.00,
        "placed_at": _iso(40),
        "dispatched_at": _iso(39),
        "tracking_number": "NW420000000000098765",
        "carrier": "FedEx",
    },
]


class SupportStore:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._conn.executescript(SCHEMA)
        self._seed()

    @classmethod
    def open(cls, db_path: Path) -> "SupportStore":
        db_path.parent.mkdir(parents=True, exist_ok=True)
        return cls(sqlite3.connect(db_path, check_same_thread=False))

    @classmethod
    def in_memory(cls) -> "SupportStore":
        return cls(sqlite3.connect(":memory:", check_same_thread=False))

    def _seed(self) -> None:
        with self._lock, self._conn:
            for order in SEED_ORDERS:
                self._conn.execute(
                    """INSERT OR IGNORE INTO orders
                       (order_id, customer_email, status, items, total,
                        placed_at, dispatched_at, tracking_number, carrier)
                       VALUES (?,?,?,?,?,?,?,?,?)""",
                    (
                        order["order_id"],
                        order["customer_email"],
                        order["status"],
                        json.dumps(order["items"]),
                        order["total"],
                        order["placed_at"],
                        order["dispatched_at"],
                        order["tracking_number"],
                        order["carrier"],
                    ),
                )

    # -- orders ------------------------------------------------------------

    def get_order(self, order_id: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM orders WHERE order_id = ?", (order_id.strip().upper(),)
        ).fetchone()
        if row is None:
            return None
        order = dict(row)
        order["items"] = json.loads(order["items"])
        return order

    # -- tickets -----------------------------------------------------------

    def create_ticket(
        self,
        subject: str,
        body: str,
        category: str,
        priority: str = "normal",
        customer_email: str | None = None,
        order_id: str | None = None,
    ) -> dict:
        with self._lock, self._conn:
            n = self._conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
            ticket_id = f"TKT-{2001 + n}"
            created_at = datetime.now(timezone.utc).isoformat()
            self._conn.execute(
                """INSERT INTO tickets
                   (ticket_id, created_at, customer_email, subject, body,
                    category, priority, status, order_id)
                   VALUES (?,?,?,?,?,?,?, 'open', ?)""",
                (ticket_id, created_at, customer_email, subject, body,
                 category, priority, order_id),
            )
        return self.get_ticket(ticket_id)

    def get_ticket(self, ticket_id: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)
        ).fetchone()
        return dict(row) if row else None

    def list_tickets(self, status: str | None = None) -> list[dict]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM tickets WHERE status = ? ORDER BY created_at", (status,)
            )
        else:
            rows = self._conn.execute("SELECT * FROM tickets ORDER BY created_at")
        return [dict(r) for r in rows]

    # -- human-review queue -------------------------------------------------

    def add_review_item(
        self,
        customer_message: str,
        draft_answer: str,
        confidence: float,
        reasons: list[str],
        customer_email: str | None = None,
        trace_id: str | None = None,
    ) -> dict:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """INSERT INTO review_queue
                   (created_at, customer_email, customer_message, draft_answer,
                    confidence, reasons, trace_id)
                   VALUES (?,?,?,?,?,?,?)""",
                (
                    datetime.now(timezone.utc).isoformat(),
                    customer_email,
                    customer_message,
                    draft_answer,
                    confidence,
                    json.dumps(reasons),
                    trace_id,
                ),
            )
            review_id = cur.lastrowid
        return self.get_review_item(review_id)

    def get_review_item(self, review_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM review_queue WHERE review_id = ?", (review_id,)
        ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["reasons"] = json.loads(item["reasons"])
        return item

    def list_review_queue(self, status: str | None = "open") -> list[dict]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM review_queue WHERE status = ? ORDER BY created_at",
                (status,),
            )
        else:
            rows = self._conn.execute("SELECT * FROM review_queue ORDER BY created_at")
        items = []
        for row in rows:
            item = dict(row)
            item["reasons"] = json.loads(item["reasons"])
            items.append(item)
        return items

    def resolve_review_item(
        self, review_id: int, resolved_by: str, resolution: str
    ) -> dict | None:
        with self._lock, self._conn:
            self._conn.execute(
                """UPDATE review_queue
                   SET status='resolved', resolved_at=?, resolved_by=?, resolution=?
                   WHERE review_id = ?""",
                (datetime.now(timezone.utc).isoformat(), resolved_by, resolution, review_id),
            )
        return self.get_review_item(review_id)

    # -- traces --------------------------------------------------------------

    def add_trace(self, record: dict) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """INSERT OR REPLACE INTO traces
                   (trace_id, started_at, duration_ms, session_id, model, blocked,
                    escalated, confidence, input_tokens, output_tokens,
                    cache_creation_input_tokens, cache_read_input_tokens, cost_usd,
                    guardrails, tool_calls, spans, reply_preview)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    record["trace_id"],
                    record["started_at"],
                    record["duration_ms"],
                    record.get("session_id"),
                    record.get("model"),
                    int(record.get("blocked", False)),
                    int(record.get("escalated", False)),
                    record.get("confidence"),
                    record.get("input_tokens", 0),
                    record.get("output_tokens", 0),
                    record.get("cache_creation_input_tokens", 0),
                    record.get("cache_read_input_tokens", 0),
                    record.get("cost_usd", 0.0),
                    json.dumps(record.get("guardrails")),
                    json.dumps(record.get("tool_calls")),
                    json.dumps(record.get("spans")),
                    record.get("reply_preview"),
                ),
            )

    def get_trace(self, trace_id: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM traces WHERE trace_id = ?", (trace_id,)
        ).fetchone()
        return self._trace_row(row) if row else None

    def list_traces(self, limit: int = 50) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM traces ORDER BY started_at DESC LIMIT ?", (limit,)
        )
        return [self._trace_row(r) for r in rows]

    @staticmethod
    def _trace_row(row) -> dict:
        trace = dict(row)
        for key in ("guardrails", "tool_calls", "spans"):
            trace[key] = json.loads(trace[key]) if trace[key] else None
        trace["blocked"] = bool(trace["blocked"])
        trace["escalated"] = bool(trace["escalated"])
        return trace

    def close(self) -> None:
        self._conn.close()
