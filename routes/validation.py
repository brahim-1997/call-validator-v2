"""
Validation Route
================
Detailed view for a single call: transcript + expression results.
"""

from flask import Blueprint, render_template, redirect, url_for, flash
from database import get_db, format_duration

validation_bp = Blueprint("validation", __name__)


@validation_bp.route("/validation/<int:call_id>")
def validation_detail(call_id):
    """Show the full validation report for one call."""
    conn = get_db()

    call = conn.execute("""
        SELECT * FROM calls WHERE id = ?
    """, (call_id,)).fetchone()

    if not call:
        flash("Call not found.", "danger")
        return redirect(url_for("dashboard.index"))

    transcript = conn.execute("""
        SELECT * FROM transcripts WHERE call_id = ?
    """, (call_id,)).fetchone()

    expression_results = conn.execute("""
        SELECT
            re.expression,
            re.description,
            er.found,
            er.timestamp_sec,
            er.context_snippet
        FROM expression_results er
        JOIN required_expressions re ON re.id = er.expression_id
        WHERE er.call_id = ?
        ORDER BY er.timestamp_sec ASC NULLS LAST
    """, (call_id,)).fetchall()

    conn.close()

    call_dict = dict(call)
    call_dict["duration_fmt"] = format_duration(call_dict["duration_seconds"])

    results_list = [dict(r) for r in expression_results]

    found_count   = sum(1 for r in results_list if r["found"])
    missing_count = sum(1 for r in results_list if not r["found"])

    return render_template(
        "validation.html",
        call=call_dict,
        transcript=dict(transcript) if transcript else None,
        expression_results=results_list,
        found_count=found_count,
        missing_count=missing_count,
    )
