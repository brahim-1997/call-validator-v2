"""
API Route
=========
JSON endpoints for managing required expressions and re-running validations.
"""

from flask import Blueprint, jsonify, request, redirect, url_for, flash
from database import get_db

api_bp = Blueprint("api", __name__, url_prefix="/api")


@api_bp.route("/expressions", methods=["GET"])
def get_expressions():
    """Return all required expressions as JSON."""
    conn = get_db()
    rows = conn.execute("SELECT * FROM required_expressions ORDER BY id").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@api_bp.route("/expressions", methods=["POST"])
def add_expression():
    """Add a new required expression."""
    data = request.get_json(silent=True) or request.form
    expression  = (data.get("expression") or "").strip()
    description = (data.get("description") or "").strip()

    if not expression:
        return jsonify({"error": "expression is required"}), 400

    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO required_expressions (expression, description) VALUES (?, ?)",
            (expression, description),
        )
        conn.commit()
    except Exception as exc:
        conn.close()
        return jsonify({"error": str(exc)}), 400

    conn.close()
    return jsonify({"success": True, "expression": expression}), 201


@api_bp.route("/expressions/<int:expr_id>", methods=["DELETE"])
def delete_expression(expr_id):
    """Delete a required expression."""
    conn = get_db()
    conn.execute("DELETE FROM required_expressions WHERE id=?", (expr_id,))
    conn.commit()
    conn.close()
    return jsonify({"success": True})


@api_bp.route("/calls/<int:call_id>/revalidate", methods=["POST"])
def revalidate_call(call_id):
    """Re-run expression checking on an already-transcribed call."""
    conn = get_db()

    transcript = conn.execute(
        "SELECT full_text FROM transcripts WHERE call_id=?", (call_id,)
    ).fetchone()

    if not transcript:
        conn.close()
        return jsonify({"error": "No transcript found for this call"}), 404

    from transcription_service import find_expression_in_segments
    import json

    # Rebuild fake segments from full text for re-validation
    full_text = transcript["full_text"]
    sentences = [s.strip() for s in full_text.replace(".", ".|").split("|") if s.strip()]
    segments = []
    t = 0.0
    for sent in sentences:
        duration = len(sent) * 0.06   # rough estimate
        segments.append({"start": t, "end": t + duration, "text": sent})
        t += duration

    # Delete old results
    conn.execute("DELETE FROM expression_results WHERE call_id=?", (call_id,))

    expressions = conn.execute(
        "SELECT id, expression FROM required_expressions WHERE active=1"
    ).fetchall()

    all_found = True
    for expr_row in expressions:
        match = find_expression_in_segments(expr_row["expression"], segments)
        conn.execute("""
            INSERT INTO expression_results
                (call_id, expression_id, found, timestamp_sec, context_snippet)
            VALUES (?, ?, ?, ?, ?)
        """, (call_id, expr_row["id"], 1 if match["found"] else 0,
              match["timestamp"], match["context"]))
        if not match["found"]:
            all_found = False

    status = "OK" if all_found else "KO"
    conn.execute("UPDATE calls SET status=? WHERE id=?", (status, call_id))
    conn.commit()
    conn.close()

    return jsonify({"success": True, "status": status})


@api_bp.route("/stats", methods=["GET"])
def stats():
    """Summary statistics for the dashboard counters."""
    conn = get_db()
    row = conn.execute("""
        SELECT
            COUNT(*)                                     AS total,
            SUM(CASE WHEN status='OK'      THEN 1 END)  AS ok,
            SUM(CASE WHEN status='KO'      THEN 1 END)  AS ko,
            SUM(CASE WHEN status='PENDING' THEN 1 END)  AS pending
        FROM calls
    """).fetchone()
    conn.close()
    return jsonify(dict(row))


# ── Expression management page ─────────────────────────────────────────────────
from flask import render_template

@api_bp.route("/manage-expressions")
def manage_expressions():
    conn = get_db()
    expressions = conn.execute(
        "SELECT * FROM required_expressions ORDER BY id"
    ).fetchall()
    conn.close()
    return render_template("expressions.html", expressions=[dict(e) for e in expressions])


@api_bp.route("/manage-expressions/add", methods=["POST"])
def add_expression_form():
    expression  = request.form.get("expression", "").strip()
    description = request.form.get("description", "").strip()
    if expression:
        conn = get_db()
        try:
            conn.execute(
                "INSERT INTO required_expressions (expression, description) VALUES (?, ?)",
                (expression, description),
            )
            conn.commit()
            flash("Expression added successfully!", "success")
        except Exception:
            flash("Expression already exists.", "warning")
        conn.close()
    return redirect(url_for("api.manage_expressions"))


@api_bp.route("/manage-expressions/delete/<int:expr_id>", methods=["POST"])
def delete_expression_form(expr_id):
    conn = get_db()
    conn.execute("DELETE FROM required_expressions WHERE id=?", (expr_id,))
    conn.commit()
    conn.close()
    flash("Expression deleted.", "info")
    return redirect(url_for("api.manage_expressions"))
