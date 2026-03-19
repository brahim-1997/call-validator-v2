"""
Database Module
===============
Schema v2 — Sales + Calls (one sale can have many calls).

TABLES
------
sales               One row per client sale (e.g. "Vente Kassette Brahim")
calls               One row per recording, linked to a sale
transcripts         Full Whisper text for each call
required_expressions  Mandatory phrases every valid call must contain
expression_results  Result (found/not found + timestamp) per call x expression
"""

import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "call_validator.db")


def get_db():
    """Open a database connection and return it."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row   # access columns by name, not index
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Create all tables. Safe to call multiple times (IF NOT EXISTS)."""
    conn = get_db()
    c = conn.cursor()

    # ── sales ─────────────────────────────────────────────────────────────────
    # One row per sale.  A sale groups 1..N call recordings.
    c.execute("""
        CREATE TABLE IF NOT EXISTS sales (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            client_name  TEXT NOT NULL,          -- "Vente Kassette Brahim"
            agent_name   TEXT DEFAULT 'Inconnu', -- main agent for this sale
            status       TEXT DEFAULT 'PENDING', -- PENDING | OK | KO
            notes        TEXT DEFAULT '',        -- optional validator notes
            created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ── calls ─────────────────────────────────────────────────────────────────
    # One row per recording file.  Many calls → one sale.
    c.execute("""
        CREATE TABLE IF NOT EXISTS calls (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_id          INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
            phone_number     TEXT NOT NULL DEFAULT '',   -- caller phone number
            recording_file   TEXT NOT NULL DEFAULT '',   -- filename saved in /uploads
            duration_seconds INTEGER DEFAULT 0,
            call_order       INTEGER DEFAULT 1,          -- 1st call, 2nd call, …
            created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ── transcripts ───────────────────────────────────────────────────────────
    c.execute("""
        CREATE TABLE IF NOT EXISTS transcripts (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            call_id    INTEGER NOT NULL REFERENCES calls(id) ON DELETE CASCADE,
            full_text  TEXT NOT NULL,
            language   TEXT DEFAULT 'fr',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ── required_expressions ─────────────────────────────────────────────────
    c.execute("""
        CREATE TABLE IF NOT EXISTS required_expressions (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            expression  TEXT NOT NULL UNIQUE,
            description TEXT,
            active      INTEGER DEFAULT 1
        )
    """)

    # ── expression_results ───────────────────────────────────────────────────
    # One row per (call, expression) pair.
    c.execute("""
        CREATE TABLE IF NOT EXISTS expression_results (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            call_id         INTEGER NOT NULL REFERENCES calls(id) ON DELETE CASCADE,
            expression_id   INTEGER NOT NULL REFERENCES required_expressions(id),
            found           INTEGER NOT NULL DEFAULT 0,
            timestamp_sec   REAL,
            context_snippet TEXT,
            checked_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ── seed default expressions ─────────────────────────────────────────────
    defaults = [
        ("assurance les mandarins oriass 123456", "Nom du produit et numéro de contrat"),
        ("appel enregistré",                      "Information d'enregistrement de l'appel"),
        ("je suis votre conseiller",              "Identification du conseiller"),
        ("droit de rétractation",                 "Information sur le droit de rétractation"),
        ("conditions générales",                  "Mention des conditions générales"),
    ]
    for expr, desc in defaults:
        c.execute(
            "INSERT OR IGNORE INTO required_expressions (expression, description) VALUES (?, ?)",
            (expr, desc),
        )

    conn.commit()
    conn.close()
    print("[DB] Database v2 initialised OK.")


# ── helpers ───────────────────────────────────────────────────────────────────

def format_duration(seconds):
    """Convert seconds → 'MM:SS' string."""
    if not seconds:
        return "00:00"
    m, s = divmod(int(seconds), 60)
    return f"{m:02d}:{s:02d}"


def compute_sale_status(sale_id, conn):
    """
    Recalculate and persist a sale's status from its calls' expression results.
    A sale is OK only if EVERY active expression is found in AT LEAST ONE call.
    Returns 'OK', 'KO', or 'PENDING'.
    """
    # Get all active expression IDs
    active_expr_ids = {
        row["id"]
        for row in conn.execute(
            "SELECT id FROM required_expressions WHERE active=1"
        ).fetchall()
    }

    if not active_expr_ids:
        conn.execute("UPDATE sales SET status='OK' WHERE id=?", (sale_id,))
        conn.commit()
        return "OK"

    # Get all call IDs for this sale
    call_ids = [
        row["id"]
        for row in conn.execute(
            "SELECT id FROM calls WHERE sale_id=?", (sale_id,)
        ).fetchall()
    ]

    if not call_ids:
        return "PENDING"

    # Which expressions were found in ANY call of this sale?
    placeholders = ",".join("?" * len(call_ids))
    found_expr_ids = {
        row["expression_id"]
        for row in conn.execute(
            f"SELECT DISTINCT expression_id FROM expression_results "
            f"WHERE call_id IN ({placeholders}) AND found=1",
            call_ids,
        ).fetchall()
    }

    status = "OK" if active_expr_ids.issubset(found_expr_ids) else "KO"
    conn.execute("UPDATE sales SET status=? WHERE id=?", (status, sale_id))
    conn.commit()
    return status
