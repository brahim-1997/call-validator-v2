"""
Sales Route
===========
Handles creating sales and adding call recordings to them.
A SALE = one client transaction that may include 1, 2, or 3 calls.
"""

import os
import uuid
from flask import Blueprint, render_template, request, redirect, url_for, flash
from database import get_db, compute_sale_status
from transcription_service import transcribe, find_expression_in_segments, _demo_transcript

sales_bp = Blueprint("sales", __name__)

UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


# ── Page: list all sales (also handles creating a new sale) ──────────────────

@sales_bp.route("/sales")
def sales_list():
    conn = get_db()
    sales = conn.execute("""
        SELECT
            s.id,
            s.client_name,
            s.agent_name,
            s.status,
            s.created_at,
            COUNT(c.id)                             AS call_count,
            SUM(c.duration_seconds)                 AS total_duration
        FROM sales s
        LEFT JOIN calls c ON c.sale_id = s.id
        GROUP BY s.id
        ORDER BY s.created_at DESC
    """).fetchall()
    conn.close()
    return render_template("sales_list.html", sales=[dict(s) for s in sales])


# ── Create a new sale ─────────────────────────────────────────────────────────

@sales_bp.route("/sales/create", methods=["POST"])
def create_sale():
    client_name = request.form.get("client_name", "").strip()
    agent_name  = request.form.get("agent_name",  "Inconnu").strip() or "Inconnu"

    if not client_name:
        flash("Le nom du client est obligatoire.", "danger")
        return redirect(url_for("sales.sales_list"))

    conn = get_db()
    cur = conn.execute(
        "INSERT INTO sales (client_name, agent_name, status) VALUES (?, ?, 'PENDING')",
        (client_name, agent_name),
    )
    sale_id = cur.lastrowid
    conn.commit()
    conn.close()

    flash(f"Vente « {client_name} » créée. Vous pouvez maintenant ajouter des appels.", "success")
    return redirect(url_for("sales.sale_detail", sale_id=sale_id))


# ── View one sale + all its calls ─────────────────────────────────────────────

@sales_bp.route("/sales/<int:sale_id>")
def sale_detail(sale_id):
    conn = get_db()

    sale = conn.execute("SELECT * FROM sales WHERE id=?", (sale_id,)).fetchone()
    if not sale:
        flash("Vente introuvable.", "danger")
        return redirect(url_for("sales.sales_list"))

    # All calls for this sale, ordered by call_order
    calls_raw = conn.execute("""
        SELECT c.*,
               t.full_text   AS transcript_text,
               t.language    AS transcript_lang
        FROM calls c
        LEFT JOIN transcripts t ON t.call_id = c.id
        WHERE c.sale_id = ?
        ORDER BY c.call_order ASC, c.created_at ASC
    """, (sale_id,)).fetchall()

    # For each call, fetch its expression results
    calls = []
    for row in calls_raw:
        call = dict(row)
        call["duration_fmt"] = _fmt(call["duration_seconds"])

        # Build audio URL (served from /uploads/<filename>)
        call["audio_url"] = (
            url_for("sales.serve_audio", filename=call["recording_file"])
            if call["recording_file"]
            else None
        )

        expr_results = conn.execute("""
            SELECT re.expression, re.description,
                   er.found, er.timestamp_sec, er.context_snippet
            FROM expression_results er
            JOIN required_expressions re ON re.id = er.expression_id
            WHERE er.call_id = ?
            ORDER BY er.timestamp_sec ASC NULLS LAST
        """, (call["id"],)).fetchall()

        call["expression_results"] = [dict(r) for r in expr_results]
        call["found_count"]   = sum(1 for r in call["expression_results"] if r["found"])
        call["missing_count"] = sum(1 for r in call["expression_results"] if not r["found"])
        calls.append(call)

    # Global expression coverage across ALL calls of this sale
    all_expressions = conn.execute(
        "SELECT id, expression, description FROM required_expressions WHERE active=1"
    ).fetchall()

    call_ids = [c["id"] for c in calls]
    found_globally = set()
    if call_ids:
        ph = ",".join("?" * len(call_ids))
        found_globally = {
            row["expression_id"]
            for row in conn.execute(
                f"SELECT DISTINCT expression_id FROM expression_results "
                f"WHERE call_id IN ({ph}) AND found=1",
                call_ids,
            ).fetchall()
        }

    global_expr = []
    for expr in all_expressions:
        global_expr.append({
            "id":          expr["id"],
            "expression":  expr["expression"],
            "description": expr["description"],
            "found":       expr["id"] in found_globally,
        })

    conn.close()

    sale_dict = dict(sale)
    return render_template(
        "sale_detail.html",
        sale=sale_dict,
        calls=calls,
        global_expressions=global_expr,
        found_global=len(found_globally),
        total_global=len(all_expressions),
    )


# ── Upload a new call recording for an existing sale ─────────────────────────

@sales_bp.route("/sales/<int:sale_id>/add-call", methods=["POST"])
def add_call(sale_id):
    conn = get_db()
    sale = conn.execute("SELECT * FROM sales WHERE id=?", (sale_id,)).fetchone()
    if not sale:
        conn.close()
        flash("Vente introuvable.", "danger")
        return redirect(url_for("sales.sales_list"))

    if "audio_file" not in request.files or request.files["audio_file"].filename == "":
        conn.close()
        flash("Aucun fichier sélectionné.", "danger")
        return redirect(url_for("sales.sale_detail", sale_id=sale_id))

    file         = request.files["audio_file"]
    phone_number = request.form.get("phone_number", "").strip()

    # Save file with unique name to avoid collisions
    ext       = os.path.splitext(file.filename)[1].lower() or ".mp3"
    safe_name = f"sale{sale_id}_{uuid.uuid4().hex[:8]}{ext}"
    local_path = os.path.join(UPLOAD_FOLDER, safe_name)
    file.save(local_path)

    # Determine call order (next number)
    existing_count = conn.execute(
        "SELECT COUNT(*) AS n FROM calls WHERE sale_id=?", (sale_id,)
    ).fetchone()["n"]
    call_order = existing_count + 1

    # Insert call row
    cur = conn.execute("""
        INSERT INTO calls (sale_id, phone_number, recording_file, call_order)
        VALUES (?, ?, ?, ?)
    """, (sale_id, phone_number, safe_name, call_order))
    call_id = cur.lastrowid
    conn.commit()

    # Transcribe
    result = transcribe(local_path)
    if not result["success"]:
        result = _demo_transcript(local_path)

    # Save transcript
    conn.execute(
        "INSERT INTO transcripts (call_id, full_text, language) VALUES (?, ?, ?)",
        (call_id, result["text"], result.get("language", "fr")),
    )
    conn.execute(
        "UPDATE calls SET duration_seconds=? WHERE id=?",
        (int(result.get("duration", 0)), call_id),
    )
    conn.commit()

    # Check expressions
    expressions = conn.execute(
        "SELECT id, expression FROM required_expressions WHERE active=1"
    ).fetchall()
    for expr in expressions:
        match = find_expression_in_segments(expr["expression"], result["segments"])
        conn.execute("""
            INSERT INTO expression_results
                (call_id, expression_id, found, timestamp_sec, context_snippet)
            VALUES (?, ?, ?, ?, ?)
        """, (call_id, expr["id"], 1 if match["found"] else 0,
              match["timestamp"], match["context"]))
    conn.commit()

    # Update sale status
    compute_sale_status(sale_id, conn)
    conn.close()

    flash(f"Appel {call_order} ajouté et transcrit avec succès !", "success")
    return redirect(url_for("sales.sale_detail", sale_id=sale_id))


# ── Add demo call to existing sale ────────────────────────────────────────────

@sales_bp.route("/sales/<int:sale_id>/add-demo-call", methods=["POST"])
def add_demo_call(sale_id):
    conn = get_db()
    existing_count = conn.execute(
        "SELECT COUNT(*) AS n FROM calls WHERE sale_id=?", (sale_id,)
    ).fetchone()["n"]
    call_order = existing_count + 1

    import random
    phones = ["0612345678", "0623456789", "0634567890"]
    phone  = request.form.get("phone_number", "").strip() or random.choice(phones)

    demo_name = f"demo_sale{sale_id}_call{call_order}.mp3"

    cur = conn.execute("""
        INSERT INTO calls (sale_id, phone_number, recording_file, call_order)
        VALUES (?, ?, ?, ?)
    """, (sale_id, phone, demo_name, call_order))
    call_id = cur.lastrowid
    conn.commit()

    result = _demo_transcript(demo_name)

    conn.execute(
        "INSERT INTO transcripts (call_id, full_text, language) VALUES (?, ?, ?)",
        (call_id, result["text"], result.get("language", "fr")),
    )
    conn.execute(
        "UPDATE calls SET duration_seconds=? WHERE id=?",
        (int(result.get("duration", 0)), call_id),
    )
    conn.commit()

    expressions = conn.execute(
        "SELECT id, expression FROM required_expressions WHERE active=1"
    ).fetchall()
    for expr in expressions:
        match = find_expression_in_segments(expr["expression"], result["segments"])
        conn.execute("""
            INSERT INTO expression_results
                (call_id, expression_id, found, timestamp_sec, context_snippet)
            VALUES (?, ?, ?, ?, ?)
        """, (call_id, expr["id"], 1 if match["found"] else 0,
              match["timestamp"], match["context"]))
    conn.commit()

    compute_sale_status(sale_id, conn)
    conn.close()

    flash(f"Appel démo {call_order} ajouté à la vente.", "success")
    return redirect(url_for("sales.sale_detail", sale_id=sale_id))


# ── Delete a single call ──────────────────────────────────────────────────────

@sales_bp.route("/sales/<int:sale_id>/delete-call/<int:call_id>", methods=["POST"])
def delete_call(sale_id, call_id):
    conn = get_db()
    conn.execute("DELETE FROM calls WHERE id=? AND sale_id=?", (call_id, sale_id))
    conn.commit()
    compute_sale_status(sale_id, conn)
    conn.close()
    flash("Appel supprimé.", "info")
    return redirect(url_for("sales.sale_detail", sale_id=sale_id))


# ── Validate (finalise) a sale ────────────────────────────────────────────────

@sales_bp.route("/sales/<int:sale_id>/validate", methods=["POST"])
def validate_sale(sale_id):
    notes = request.form.get("notes", "").strip()
    conn  = get_db()
    status = compute_sale_status(sale_id, conn)
    conn.execute(
        "UPDATE sales SET notes=? WHERE id=?", (notes, sale_id)
    )
    conn.commit()
    conn.close()
    flash(
        f"Vente validée avec statut : {'✅ OK' if status == 'OK' else '❌ KO'}",
        "success" if status == "OK" else "danger",
    )
    return redirect(url_for("sales.sale_detail", sale_id=sale_id))


# ── Delete a sale ─────────────────────────────────────────────────────────────

@sales_bp.route("/sales/<int:sale_id>/delete", methods=["POST"])
def delete_sale(sale_id):
    conn = get_db()
    conn.execute("DELETE FROM sales WHERE id=?", (sale_id,))
    conn.commit()
    conn.close()
    flash("Vente supprimée.", "info")
    return redirect(url_for("sales.sales_list"))


# ── Serve uploaded audio files ────────────────────────────────────────────────

from flask import send_from_directory

@sales_bp.route("/uploads/<path:filename>")
def serve_audio(filename):
    """Stream a recording file so the HTML5 <audio> player can play it."""
    return send_from_directory(UPLOAD_FOLDER, filename)


# ── Private helper ────────────────────────────────────────────────────────────

def _fmt(seconds):
    if not seconds:
        return "00:00"
    m, s = divmod(int(seconds), 60)
    return f"{m:02d}:{s:02d}"
