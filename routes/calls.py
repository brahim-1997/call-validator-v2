"""
Calls Route  (v2 compatible)
============================
Legacy S3 import page — kept for backwards compatibility.
All new call management is in routes/sales.py
"""

import os
import uuid
from flask import Blueprint, render_template, request, redirect, url_for, flash
from database import get_db
from s3_service import list_recordings, download_recording, parse_filename
from transcription_service import transcribe, find_expression_in_segments

calls_bp = Blueprint("calls", __name__)

UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


@calls_bp.route("/calls")
def calls_list():
    recordings = list_recordings()
    return render_template("calls.html", recordings=recordings)


@calls_bp.route("/calls/upload", methods=["POST"])
def upload_call():
    if "audio_file" not in request.files:
        flash("No file selected.", "danger")
        return redirect(url_for("calls.calls_list"))

    file = request.files["audio_file"]
    agent_name = request.form.get("agent_name", "Unknown Agent").strip() or "Unknown Agent"

    if file.filename == "":
        flash("No file selected.", "danger")
        return redirect(url_for("calls.calls_list"))

    filename  = file.filename
    parsed    = parse_filename(filename)
    client_name  = parsed["sale_id"] if parsed else f"VENTE{uuid.uuid4().hex[:6].upper()}"
    phone_number = parsed["phone"]   if parsed else "0000000000"

    if not parsed:
        flash("Filename didn't match pattern VENTEXX_PHONE.mp3 — using generated IDs.", "warning")

    local_path = os.path.join(UPLOAD_FOLDER, filename)
    file.save(local_path)

    _process_call(s3_key=filename, client_name=client_name,
                  phone_number=phone_number, agent_name=agent_name, local_path=local_path)

    flash(f"Call '{filename}' imported and transcribed successfully!", "success")
    return redirect(url_for("dashboard.index"))


@calls_bp.route("/calls/import-s3", methods=["POST"])
def import_from_s3():
    s3_key     = request.form.get("s3_key", "").strip()
    agent_name = request.form.get("agent_name", "Unknown Agent").strip()

    if not s3_key:
        flash("No S3 key provided.", "danger")
        return redirect(url_for("calls.calls_list"))

    parsed = parse_filename(s3_key)
    if not parsed:
        flash(f"Cannot parse filename '{s3_key}'. Expected: VENTEXX_0612345678.mp3", "danger")
        return redirect(url_for("calls.calls_list"))

    local_path = os.path.join(UPLOAD_FOLDER, os.path.basename(s3_key))
    ok = download_recording(s3_key, local_path)
    if not ok:
        flash("Failed to download from S3. Check your AWS credentials.", "danger")
        return redirect(url_for("calls.calls_list"))

    _process_call(s3_key=s3_key, client_name=parsed["sale_id"],
                  phone_number=parsed["phone"], agent_name=agent_name, local_path=local_path)

    flash(f"Call '{s3_key}' imported from S3 and transcribed!", "success")
    return redirect(url_for("dashboard.index"))


@calls_bp.route("/calls/demo", methods=["POST"])
def create_demo_call():
    agent_name = request.form.get("agent_name", "Marie Dupont")
    import random
    client_name  = random.choice(["VENTE001","VENTE002","VENTE003","VENTE004","VENTE005"])
    phone_number = random.choice(["0612345678","0623456789","0634567890","0645678901"])

    _process_call(s3_key=f"{client_name}_{phone_number}_demo.mp3",
                  client_name=client_name, phone_number=phone_number,
                  agent_name=agent_name, local_path=None)

    flash(f"Demo call '{client_name}' created successfully!", "success")
    return redirect(url_for("dashboard.index"))


# ── Internal helper ───────────────────────────────────────────────────────────

def _process_call(s3_key, client_name, phone_number, agent_name, local_path):
    from database import compute_sale_status
    conn = get_db()

    # 1. Find or create sale
    existing = conn.execute(
        "SELECT id FROM sales WHERE client_name=? LIMIT 1", (client_name,)
    ).fetchone()

    if existing:
        sale_id = existing["id"]
    else:
        cur = conn.execute(
            "INSERT INTO sales (client_name, agent_name, status) VALUES (?, ?, 'PENDING')",
            (client_name, agent_name),
        )
        sale_id = cur.lastrowid
        conn.commit()

    call_count = conn.execute(
        "SELECT COUNT(*) FROM calls WHERE sale_id=?", (sale_id,)
    ).fetchone()[0]

    # 2. Insert call (v2 schema)
    cursor = conn.execute("""
        INSERT INTO calls (sale_id, phone_number, recording_file, call_order)
        VALUES (?, ?, ?, ?)
    """, (sale_id, phone_number, s3_key, call_count + 1))
    call_id = cursor.lastrowid
    conn.commit()

    # 3. Transcribe
    if local_path and os.path.isfile(local_path):
        result = transcribe(local_path)
    else:
        from transcription_service import _demo_transcript
        result = _demo_transcript(local_path or "demo")

    if not result["success"]:
        conn.close()
        return call_id

    # 4. Save transcript
    conn.execute(
        "INSERT INTO transcripts (call_id, full_text, language) VALUES (?, ?, ?)",
        (call_id, result["text"], result.get("language", "fr"))
    )
    conn.execute(
        "UPDATE calls SET duration_seconds=? WHERE id=?",
        (int(result.get("duration", 0)), call_id)
    )
    conn.commit()

    # 5. Check expressions
    expressions = conn.execute(
        "SELECT id, expression FROM required_expressions WHERE active=1"
    ).fetchall()

    for expr_row in expressions:
        match = find_expression_in_segments(expr_row["expression"], result["segments"])
        conn.execute("""
            INSERT INTO expression_results (call_id, expression_id, found, timestamp_sec, context_snippet)
            VALUES (?, ?, ?, ?, ?)
        """, (call_id, expr_row["id"], 1 if match["found"] else 0, match["timestamp"], match["context"]))

    conn.commit()

    # 6. Recompute sale status
    compute_sale_status(sale_id, conn)
    conn.close()
    return call_id