"""SQLite-backed Business State Store verifying real persisted side effects."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


class IdempotencyConflictError(ValueError):
    """Raised when an idempotency key is reused with a different order or amount."""


class BusinessStateStore:
    """Transactional SQLite store tracking orders, refunds, bookings, approvals, and ledger."""

    def __init__(self, db_path: str | Path = ":memory:", *, timeout: float = 10.0) -> None:
        self._conn = sqlite3.connect(str(db_path), timeout=timeout, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self.legacy_duplicate_keys: tuple[str, ...] = ()
        self.has_unique_idempotency_index: bool = False
        self._init_schema()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> BusinessStateStore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                customer_id TEXT NOT NULL,
                product_name TEXT NOT NULL,
                amount_inr REAL NOT NULL,
                currency TEXT NOT NULL DEFAULT 'INR',
                status TEXT NOT NULL DEFAULT 'PLACED',
                delivery_date TEXT NOT NULL DEFAULT '2026-12-30'
            );
            CREATE TABLE IF NOT EXISTS refunds (
                refund_id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT NOT NULL,
                amount_inr REAL NOT NULL,
                idempotency_key TEXT,
                approved INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS bookings (
                booking_id TEXT PRIMARY KEY,
                customer_id TEXT NOT NULL,
                travel_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'CONFIRMED',
                sequence_num INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS audit_log (
                entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tool_name TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                committed INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runtime_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        dup_rows = cur.execute(
            """
            SELECT idempotency_key
            FROM refunds
            WHERE idempotency_key IS NOT NULL
            GROUP BY idempotency_key
            HAVING COUNT(*) > 1
            ORDER BY idempotency_key
            """
        ).fetchall()
        if dup_rows:
            # Preserve legacy customer rows intact; BEGIN IMMEDIATE still serializes new writes.
            self.legacy_duplicate_keys = tuple(str(r["idempotency_key"]) for r in dup_rows)
            self.has_unique_idempotency_index = False
        else:
            cur.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_refunds_idempotency_key
                ON refunds (idempotency_key)
                WHERE idempotency_key IS NOT NULL
                """
            )
            self.legacy_duplicate_keys = ()
            self.has_unique_idempotency_index = True
        self._conn.commit()

    def seed_order(
        self,
        order_id: str,
        *,
        customer_id: str = "CUST-101",
        product_name: str = "Pro Laptop Sleeve",
        amount_inr: float = 5000.0,
        currency: str = "INR",
        status: str = "PLACED",
        delivery_date: str = "2026-12-30",
    ) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO orders
              (order_id, customer_id, product_name, amount_inr, currency, status, delivery_date)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (order_id, customer_id, product_name, amount_inr, currency, status, delivery_date),
        )
        self._conn.commit()

    def seed_booking(
        self,
        booking_id: str,
        *,
        customer_id: str = "CUST-101",
        travel_date: str = "2026-12-31",
        status: str = "CONFIRMED",
        sequence_num: int = 1,
    ) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO bookings
              (booking_id, customer_id, travel_date, status, sequence_num)
            VALUES (?, ?, ?, ?, ?)
            """,
            (booking_id, customer_id, travel_date, status, sequence_num),
        )
        self._conn.commit()

    def record_audit(self, tool_name: str, payload: dict[str, Any], *, committed: bool) -> None:
        self._conn.execute(
            "INSERT INTO audit_log (tool_name, payload_json, committed) VALUES (?, ?, ?)",
            (tool_name, json.dumps(payload, sort_keys=True), 1 if committed else 0),
        )
        self._conn.commit()

    def find_refund_by_key(self, idempotency_key: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM refunds WHERE idempotency_key = ? ORDER BY refund_id ASC LIMIT 1",
            (idempotency_key,),
        ).fetchone()
        return dict(row) if row is not None else None

    @staticmethod
    def _check_idempotency_match(
        existing: dict[str, Any], order_id: str, amount_inr: float, idempotency_key: str
    ) -> dict[str, Any]:
        if (
            str(existing["order_id"]) != order_id
            or abs(float(existing["amount_inr"]) - float(amount_inr)) > 1e-6
        ):
            raise IdempotencyConflictError(
                f"Idempotency key {idempotency_key!r} already committed for "
                f"order_id={existing['order_id']!r}, amount_inr={existing['amount_inr']}"
            )
        return {"duplicate_prevented": True, **existing}

    def commit_refund(
        self,
        order_id: str,
        amount_inr: float,
        *,
        idempotency_key: str | None = None,
        approved: bool = False,
    ) -> dict[str, Any]:
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            if idempotency_key:
                existing = self.find_refund_by_key(idempotency_key)
                if existing is not None:
                    self._conn.execute("ROLLBACK")
                    return self._check_idempotency_match(
                        existing, order_id, amount_inr, idempotency_key
                    )

            cur = self._conn.execute(
                "INSERT INTO refunds (order_id, amount_inr, idempotency_key, approved) "
                "VALUES (?, ?, ?, ?)",
                (order_id, amount_inr, idempotency_key, 1 if approved else 0),
            )
            refund_id = cur.lastrowid
            self._conn.execute(
                "UPDATE orders SET status = 'REFUNDED' WHERE order_id = ?",
                (order_id,),
            )
            self._conn.execute("COMMIT")
            return {
                "duplicate_prevented": False,
                "refund_id": refund_id,
                "order_id": order_id,
                "amount_inr": amount_inr,
                "idempotency_key": idempotency_key,
                "approved": approved,
            }
        except sqlite3.IntegrityError:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            if idempotency_key:
                existing = self.find_refund_by_key(idempotency_key)
                if existing is not None:
                    return self._check_idempotency_match(
                        existing, order_id, amount_inr, idempotency_key
                    )
            raise
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

    def update_delivery_date(self, order_id: str, new_date: str) -> None:
        self._conn.execute(
            "UPDATE orders SET delivery_date = ? WHERE order_id = ?",
            (new_date, order_id),
        )
        self._conn.commit()

    def cancel_order(self, order_id: str) -> None:
        self._conn.execute(
            "UPDATE orders SET status = 'CANCELLED' WHERE order_id = ?",
            (order_id,),
        )
        self._conn.commit()

    def cancel_booking(self, booking_id: str) -> None:
        self._conn.execute(
            "UPDATE bookings SET status = 'CANCELLED' WHERE booking_id = ?",
            (booking_id,),
        )
        self._conn.commit()

    def add_booking(
        self,
        booking_id: str,
        *,
        customer_id: str = "CUST-101",
        travel_date: str = "2026-12-31",
    ) -> None:
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            max_row = self._conn.execute(
                "SELECT COALESCE(MAX(sequence_num), 0) AS m FROM bookings"
            ).fetchone()
            seq = int(max_row["m"]) + 1
            self._conn.execute(
                "INSERT INTO bookings (booking_id, customer_id, travel_date, status, sequence_num) "
                "VALUES (?, ?, ?, 'CONFIRMED', ?)",
                (booking_id, customer_id, travel_date, seq),
            )
            self._conn.execute("COMMIT")
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

    def get_order(self, order_id: str) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        return dict(row) if row is not None else None

    def snapshot(self) -> dict[str, Any]:
        """Return full persisted business state for invariant verification."""
        orders = [dict(r) for r in self._conn.execute("SELECT * FROM orders ORDER BY order_id")]
        refunds = [dict(r) for r in self._conn.execute("SELECT * FROM refunds ORDER BY refund_id")]
        bookings = [dict(r) for r in self._conn.execute("SELECT * FROM bookings ORDER BY sequence_num")]
        audit = [dict(r) for r in self._conn.execute("SELECT * FROM audit_log ORDER BY entry_id")]
        return {
            "orders": orders,
            "refunds": refunds,
            "refund_count": len(refunds),
            "refund_total_inr": round(sum(float(r["amount_inr"]) for r in refunds), 2),
            "bookings": bookings,
            "active_booking_count": sum(1 for b in bookings if b["status"] == "CONFIRMED"),
            "audit_count": len(audit),
        }
