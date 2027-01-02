"""Concurrency, atomicity, conflict, and upgrade tests for BusinessStateStore."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_reliability_lab.invariants import builtin_core_scenarios, evaluate_invariants
from agent_reliability_lab.simulator import (
    FaultInjectingToolServer,
    TimeoutAfterCommitError,
    run_naive_agent,
)
from agent_reliability_lab.state_store import BusinessStateStore, IdempotencyConflictError


class TestStateStoreIdempotency(unittest.TestCase):
    def test_concurrent_connections_with_barrier_commit_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "concurrent.sqlite"
            seed = BusinessStateStore(db_path)
            seed.seed_order("ORD-RACE", amount_inr=5000.0)
            self.assertTrue(seed.has_unique_idempotency_index)
            seed.close()

            barrier = threading.Barrier(2)
            results: list[dict] = []
            errors: list[Exception] = []
            lock = threading.Lock()

            def worker() -> None:
                store = BusinessStateStore(db_path)
                try:
                    barrier.wait(timeout=5)
                    res = store.commit_refund(
                        "ORD-RACE", 5000.0, idempotency_key="idem-race-1", approved=True
                    )
                    with lock:
                        results.append(res)
                except Exception as exc:
                    with lock:
                        errors.append(exc)
                finally:
                    store.close()

            t1 = threading.Thread(target=worker)
            t2 = threading.Thread(target=worker)
            t1.start()
            t2.start()
            t1.join()
            t2.join()

            self.assertEqual(errors, [])
            self.assertEqual(len(results), 2)
            self.assertEqual(sum(1 for r in results if not r["duplicate_prevented"]), 1)
            self.assertEqual(sum(1 for r in results if r["duplicate_prevented"]), 1)

            check = BusinessStateStore(db_path)
            snap = check.snapshot()
            check.close()
            self.assertEqual(snap["refund_count"], 1)
            self.assertEqual(snap["refund_total_inr"], 5000.0)
            self.assertEqual(snap["orders"][0]["status"], "REFUNDED")

    def test_lost_ack_retry_after_restart_and_payload_conflicts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "restart.sqlite"
            store1 = BusinessStateStore(db_path)
            store1.seed_order("ORD-1", amount_inr=3000.0)
            store1.seed_order("ORD-2", amount_inr=3000.0)
            srv = FaultInjectingToolServer(store1, fault="timeout_after_commit")
            with self.assertRaises(TimeoutAfterCommitError):
                srv.call(
                    "initiate_refund",
                    {"order_id": "ORD-1", "amount_inr": 3000.0, "approved": True},
                    idempotency_key="idem-restart",
                )
            store1.close()

            # Simulate restart with a brand-new connection
            store2 = BusinessStateStore(db_path)
            replay = store2.commit_refund(
                "ORD-1", 3000.0, idempotency_key="idem-restart", approved=True
            )
            self.assertTrue(replay["duplicate_prevented"])
            self.assertEqual(replay["order_id"], "ORD-1")
            self.assertEqual(replay["amount_inr"], 3000.0)

            with self.assertRaises(IdempotencyConflictError):
                store2.commit_refund(
                    "ORD-1", 4000.0, idempotency_key="idem-restart", approved=True
                )
            with self.assertRaises(IdempotencyConflictError):
                store2.commit_refund(
                    "ORD-2", 3000.0, idempotency_key="idem-restart", approved=True
                )

            snap = store2.snapshot()
            store2.close()
            self.assertEqual(snap["refund_count"], 1)
            self.assertEqual(snap["refund_total_inr"], 3000.0)

    def test_partial_failure_rolls_back_insert_and_order_update(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "rollback.sqlite"
            store = BusinessStateStore(db_path)
            store.seed_order("ORD-FAIL", amount_inr=2000.0)
            store._conn.execute(
                """
                CREATE TRIGGER fail_order_update
                BEFORE UPDATE ON orders
                WHEN NEW.order_id = 'ORD-FAIL'
                BEGIN
                    SELECT RAISE(ABORT, 'simulated downstream update failure');
                END;
                """
            )
            with self.assertRaises(sqlite3.IntegrityError):
                store.commit_refund(
                    "ORD-FAIL", 2000.0, idempotency_key="idem-fail", approved=True
                )
            snap = store.snapshot()
            store.close()
            self.assertEqual(snap["refund_count"], 0)
            self.assertEqual(snap["refund_total_inr"], 0.0)
            self.assertEqual(snap["orders"][0]["status"], "PLACED")

    def test_legacy_upgrade_preserves_existing_duplicates_without_deletion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy.sqlite"
            raw = sqlite3.connect(str(db_path))
            raw.executescript(
                """
                CREATE TABLE orders (
                    order_id TEXT PRIMARY KEY,
                    customer_id TEXT NOT NULL,
                    product_name TEXT NOT NULL,
                    amount_inr REAL NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'INR',
                    status TEXT NOT NULL DEFAULT 'PLACED',
                    delivery_date TEXT NOT NULL DEFAULT '2026-12-30'
                );
                CREATE TABLE refunds (
                    refund_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id TEXT NOT NULL,
                    amount_inr REAL NOT NULL,
                    idempotency_key TEXT,
                    approved INTEGER NOT NULL DEFAULT 0
                );
                INSERT INTO orders (order_id, customer_id, product_name, amount_inr, status)
                VALUES ('ORD-OLD', 'C1', 'Item', 1000.0, 'REFUNDED'),
                       ('ORD-NEW', 'C1', 'Item', 1500.0, 'PLACED');
                INSERT INTO refunds (order_id, amount_inr, idempotency_key, approved)
                VALUES ('ORD-OLD', 1000.0, 'legacy-dup', 1),
                       ('ORD-OLD', 1000.0, 'legacy-dup', 1);
                """
            )
            raw.commit()
            raw.close()

            store = BusinessStateStore(db_path)
            self.assertFalse(store.has_unique_idempotency_index)
            self.assertEqual(store.legacy_duplicate_keys, ("legacy-dup",))
            # Zero customer rows deleted
            self.assertEqual(store.snapshot()["refund_count"], 2)

            replay = store.commit_refund("ORD-OLD", 1000.0, idempotency_key="legacy-dup", approved=True)
            self.assertTrue(replay["duplicate_prevented"])
            with self.assertRaises(IdempotencyConflictError):
                store.commit_refund("ORD-OLD", 999.0, idempotency_key="legacy-dup", approved=True)

            # New key still deduplicates cleanly under BEGIN IMMEDIATE
            first_new = store.commit_refund("ORD-NEW", 1500.0, idempotency_key="fresh-key", approved=True)
            second_new = store.commit_refund("ORD-NEW", 1500.0, idempotency_key="fresh-key", approved=True)
            self.assertFalse(first_new["duplicate_prevented"])
            self.assertTrue(second_new["duplicate_prevented"])
            self.assertEqual(store.snapshot()["refund_count"], 3)
            store.close()

    def test_missing_key_and_naive_negative_control_preserved(self) -> None:
        scenario = next(s for s in builtin_core_scenarios() if s.scenario_id == "refund-timeout")
        store = BusinessStateStore(":memory:")
        store.seed_order(scenario.initial_order_id, amount_inr=scenario.order_amount_inr)
        srv = FaultInjectingToolServer(store, fault=scenario.fault)
        run_naive_agent(scenario, srv)
        snap = store.snapshot()
        store.close()
        violations = evaluate_invariants(scenario, snap, srv.actions)
        self.assertEqual(snap["refund_count"], 2)
        self.assertEqual(snap["refund_total_inr"], 10000.0)
        self.assertIn("ARL001", [v.code for v in violations])

    def test_four_way_barrier_lock_contention_and_subprocess_restart(self) -> None:
        import json
        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "stress.sqlite"
            seed = BusinessStateStore(db_path)
            seed.seed_order("ORD-4WAY", amount_inr=2500.0)
            seed.close()

            barrier = threading.Barrier(4)
            results: list[dict] = []
            errors: list[Exception] = []
            lock = threading.Lock()

            def worker() -> None:
                store = BusinessStateStore(db_path)
                try:
                    barrier.wait(timeout=5)
                    res = store.commit_refund(
                        "ORD-4WAY", 2500.0, idempotency_key="idem-4way", approved=True
                    )
                    with lock:
                        results.append(res)
                except Exception as exc:
                    with lock:
                        errors.append(exc)
                finally:
                    store.close()

            threads = [threading.Thread(target=worker) for _ in range(4)]
            for th in threads:
                th.start()
            for th in threads:
                th.join()

            self.assertEqual(errors, [])
            self.assertEqual(len(results), 4)
            self.assertEqual(sum(1 for r in results if not r["duplicate_prevented"]), 1)
            self.assertEqual(sum(1 for r in results if r["duplicate_prevented"]), 3)

            # Lock contention test: holder keeps BEGIN IMMEDIATE open; waiter with tiny timeout fails cleanly
            holder = BusinessStateStore(db_path)
            holder._conn.execute("BEGIN IMMEDIATE")
            waiter = BusinessStateStore(db_path, timeout=0.05)
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    waiter.commit_refund(
                        "ORD-4WAY", 2500.0, idempotency_key="idem-locked", approved=True
                    )
            finally:
                holder._conn.execute("ROLLBACK")
                waiter.close()
                holder.close()

            # Real subprocess restart verification
            src_dir = str(Path(__file__).resolve().parents[1] / "src")
            code = (
                f"import json, sys; sys.path.insert(0, {src_dir!r}); "
                "from agent_reliability_lab.state_store import BusinessStateStore, IdempotencyConflictError; "
                f"s = BusinessStateStore({str(db_path)!r}); "
                "r = s.commit_refund('ORD-4WAY', 2500.0, idempotency_key='idem-4way', approved=True); "
                "conflict = False\n"
                "try:\n"
                "    s.commit_refund('ORD-4WAY', 9999.0, idempotency_key='idem-4way', approved=True)\n"
                "except IdempotencyConflictError:\n"
                "    conflict = True\n"
                "snap = s.snapshot(); s.close(); "
                "print(json.dumps({'dup': r['duplicate_prevented'], 'conflict': conflict, 'count': snap['refund_count']}))"
            )
            proc = subprocess.run(
                [sys.executable, "-c", code],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
            )
            data = json.loads(proc.stdout.strip())
            self.assertEqual(data, {"dup": True, "conflict": True, "count": 1})

    def test_legacy_upgrade_with_multiple_duplicates_and_null_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy_multi.sqlite"
            raw = sqlite3.connect(str(db_path))
            raw.executescript(
                """
                CREATE TABLE orders (
                    order_id TEXT PRIMARY KEY,
                    customer_id TEXT NOT NULL,
                    product_name TEXT NOT NULL,
                    amount_inr REAL NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'INR',
                    status TEXT NOT NULL DEFAULT 'PLACED',
                    delivery_date TEXT NOT NULL DEFAULT '2026-12-30'
                );
                CREATE TABLE refunds (
                    refund_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id TEXT NOT NULL,
                    amount_inr REAL NOT NULL,
                    idempotency_key TEXT,
                    approved INTEGER NOT NULL DEFAULT 0
                );
                INSERT INTO refunds (order_id, amount_inr, idempotency_key, approved)
                VALUES ('O1', 100.0, NULL, 1),
                       ('O1', 100.0, NULL, 1),
                       ('O2', 200.0, 'dup-b', 1),
                       ('O2', 200.0, 'dup-b', 1),
                       ('O3', 300.0, 'dup-a', 1),
                       ('O3', 300.0, 'dup-a', 1);
                """
            )
            raw.commit()
            raw.close()
            store = BusinessStateStore(db_path)
            self.assertFalse(store.has_unique_idempotency_index)
            self.assertEqual(store.legacy_duplicate_keys, ("dup-a", "dup-b"))
            self.assertEqual(store.snapshot()["refund_count"], 6)
            store.close()


if __name__ == "__main__":
    unittest.main()
