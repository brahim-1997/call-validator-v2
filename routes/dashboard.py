"""
Dashboard Route
===============
Now shows SALES (not individual calls) as the main grid.
"""

from flask import Blueprint, render_template
from database import get_db, format_duration

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/")
def index():
    conn = get_db()

    sales = conn.execute("""
        SELECT
            s.id,
            s.client_name,
            s.agent_name,
            s.status,
            s.created_at,
            COUNT(c.id)                                          AS call_count,
            COALESCE(SUM(c.duration_seconds), 0)                AS total_duration,
            -- expression coverage across all calls of this sale
            COUNT(DISTINCT CASE WHEN er.found=1 THEN er.expression_id END) AS found_expressions,
            (SELECT COUNT(*) FROM required_expressions WHERE active=1)      AS total_expressions
        FROM sales s
        LEFT JOIN calls c  ON c.sale_id  = s.id
        LEFT JOIN expression_results er ON er.call_id = c.id
        GROUP BY s.id
        ORDER BY s.created_at DESC
    """).fetchall()

    conn.close()

    sales_list = []
    for row in sales:
        d = dict(row)
        d["duration_fmt"] = format_duration(d["total_duration"])
        sales_list.append(d)

    total   = len(sales_list)
    ok      = sum(1 for s in sales_list if s["status"] == "OK")
    ko      = sum(1 for s in sales_list if s["status"] == "KO")
    pending = sum(1 for s in sales_list if s["status"] == "PENDING")

    return render_template(
        "dashboard.html",
        sales=sales_list,
        total=total,
        ok=ok,
        ko=ko,
        pending=pending,
    )
