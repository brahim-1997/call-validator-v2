"""
Quick Check Route
=================
Drop any audio file -> transcribe -> see OK / KO instantly.
No filename convention required. Perfect for rapid manual checks.
"""

import os
import uuid
from flask import Blueprint, render_template, request, jsonify
from database import get_db
from transcription_service import transcribe, find_expression_in_segments, _demo_transcript

quick_check_bp = Blueprint("quick_check", __name__)

UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


@quick_check_bp.route("/quick-check")
def quick_check_page():
    conn = get_db()
    expressions = conn.execute(
        "SELECT id, expression, description FROM required_expressions WHERE active=1 ORDER BY id"
    ).fetchall()
    conn.close()
    return render_template("quick_check.html", expressions=[dict(e) for e in expressions])


@quick_check_bp.route("/quick-check/analyze", methods=["POST"])
def quick_check_analyze():
    """AJAX: receive audio, transcribe, check expressions, return JSON."""
    if "audio_file" not in request.files:
        return jsonify({"error": "Aucun fichier recu."}), 400

    file       = request.files["audio_file"]
    agent_name = request.form.get("agent_name", "Inconnu").strip() or "Inconnu"
    sale_id    = request.form.get("sale_id", "").strip() or f"CHECK-{uuid.uuid4().hex[:6].upper()}"

    if file.filename == "":
        return jsonify({"error": "Nom de fichier vide."}), 400

    ext      = os.path.splitext(file.filename)[1].lower() or ".mp3"
    tmp_name = f"quickcheck_{uuid.uuid4().hex}{ext}"
    tmp_path = os.path.join(UPLOAD_FOLDER, tmp_name)
    file.save(tmp_path)

    result = transcribe(tmp_path)

    try:
        os.remove(tmp_path)
    except OSError:
        pass

    if not result["success"]:
        return jsonify({"error": f"Transcription echouee : {result.get('error', '?')}"}), 500

    conn = get_db()
    expressions = conn.execute(
        "SELECT id, expression, description FROM required_expressions WHERE active=1"
    ).fetchall()
    conn.close()

    expr_results = []
    all_found    = True
    for expr in expressions:
        match = find_expression_in_segments(expr["expression"], result["segments"])
        if not match["found"]:
            all_found = False

        ts = match["timestamp"]
        ts_fmt = None
        if ts is not None:
            m, s = divmod(int(ts), 60)
            ts_fmt = f"{m:02d}:{s:02d}"

        expr_results.append({
            "expression":  expr["expression"],
            "description": expr["description"],
            "found":       match["found"],
            "timestamp":   ts_fmt,
            "context":     match["context"],
        })

    dur_sec = int(result.get("duration", 0))
    dm, ds  = divmod(dur_sec, 60)
    dur_fmt = f"{dm:02d}:{ds:02d}"

    return jsonify({
        "status":             "OK" if all_found else "KO",
        "sale_id":            sale_id,
        "agent_name":         agent_name,
        "transcript":         result["text"],
        "duration":           dur_fmt,
        "duration_seconds":   dur_sec,
        "language":           result.get("language", "fr"),
        "demo_mode":          result.get("demo", False),
        "expression_results": expr_results,
        "found_count":        sum(1 for r in expr_results if r["found"]),
        "missing_count":      sum(1 for r in expr_results if not r["found"]),
    })


@quick_check_bp.route("/quick-check/save", methods=["POST"])
def quick_check_save():
    """Save a Quick Check result to the DB so it shows on the dashboard."""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "No data"}), 400

    conn = get_db()

    cur = conn.execute("""
        INSERT INTO calls (sale_id, client_phone, agent_name, s3_key, duration_seconds, status)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        data.get("sale_id", "QUICKCHECK"),
        data.get("client_phone", "0000000000"),
        data.get("agent_name", "Inconnu"),
        data.get("sale_id", "quickcheck") + "_quickcheck.mp3",
        data.get("duration_seconds", 0),
        data.get("status", "KO"),
    ))
    call_id = cur.lastrowid

    conn.execute(
        "INSERT INTO transcripts (call_id, full_text, language) VALUES (?, ?, ?)",
        (call_id, data.get("transcript", ""), data.get("language", "fr")),
    )

    expressions_db = {
        row["expression"]: row["id"]
        for row in conn.execute("SELECT id, expression FROM required_expressions WHERE active=1")
    }

    for er in data.get("expression_results", []):
        expr_id = expressions_db.get(er["expression"])
        if expr_id is None:
            continue
        ts_sec = None
        if er.get("timestamp"):
            parts = er["timestamp"].split(":")
            try:
                ts_sec = int(parts[0]) * 60 + int(parts[1])
            except Exception:
                pass
        conn.execute("""
            INSERT INTO expression_results (call_id, expression_id, found, timestamp_sec, context_snippet)
            VALUES (?, ?, ?, ?, ?)
        """, (call_id, expr_id, 1 if er["found"] else 0, ts_sec, er.get("context")))

    conn.commit()
    conn.close()

    return jsonify({"success": True, "call_id": call_id})
