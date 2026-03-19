"""
Call Validation Automation — Main Flask Application  v2
"""

from flask import Flask
from database import init_db
from routes.dashboard  import dashboard_bp
from routes.sales      import sales_bp
from routes.calls      import calls_bp
from routes.validation import validation_bp
from routes.api        import api_bp
from routes.quick_check import quick_check_bp

app = Flask(__name__)
app.secret_key = "call-validator-secret-key-change-in-production"

app.register_blueprint(dashboard_bp)
app.register_blueprint(sales_bp)
app.register_blueprint(calls_bp)
app.register_blueprint(validation_bp)
app.register_blueprint(api_bp)
app.register_blueprint(quick_check_bp)

if __name__ == "__main__":
    init_db()
    print("=" * 50)
    print("  Call Validation Automation System  v2")
    print("  Running at: http://127.0.0.1:5000")
    print("=" * 50)
    app.run(debug=True, host="0.0.0.0", port=5000)
