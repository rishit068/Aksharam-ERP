#!/bin/bash
# Pacific Retail — Dispatch Scanner start script (Mac)
# Double-click this file to start the server.

cd "$(dirname "$0")"

echo "================================================"
echo "  Pacific Retail ERP — Dispatch Scanner"
echo "================================================"

# ── Backup database ───────────────────────────────────────────────────────────
mkdir -p backups
if [ -f db.sqlite3 ]; then
  TS=$(date +"%Y%m%d_%H%M%S")
  cp db.sqlite3 "backups/db_backup_${TS}.sqlite3"
  echo "✓ Database backed up: backups/db_backup_${TS}.sqlite3"

  # Keep only the latest 30 backups
  ls -t backups/db_backup_*.sqlite3 2>/dev/null | tail -n +31 | xargs rm -f
  echo "✓ Old backups pruned (keeping latest 30)"
else
  echo "  (No database yet — will be created on first run)"
fi

# ── Apply migrations ──────────────────────────────────────────────────────────
echo ""
echo "Applying database migrations…"
python3 manage.py migrate --run-syncdb 2>&1

# ── Create superuser if missing ───────────────────────────────────────────────
python3 - <<'PYEOF'
import os, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'pacificerp.settings')
django.setup()
from django.contrib.auth import get_user_model
User = get_user_model()
if not User.objects.filter(username='admin').exists():
    User.objects.create_superuser('admin', 'admin@pacificretail.local', 'admin')
    print("✓ Superuser created: admin / admin  ← CHANGE THIS PASSWORD!")
else:
    print("✓ Superuser 'admin' already exists")
PYEOF

# ── Print LAN address ─────────────────────────────────────────────────────────
echo ""
LAN_IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "unknown")
echo "================================================"
echo "  Server starting on:"
echo "    This computer : http://127.0.0.1:8000"
if [ "$LAN_IP" != "unknown" ]; then
  echo "    Phones on WiFi: http://${LAN_IP}:8000"
fi
echo ""
echo "  Admin panel  : http://127.0.0.1:8000/admin"
echo "  Login: admin / admin  (change this!)"
echo "================================================"
echo ""
echo "Press Ctrl+C to stop the server."
echo ""

python3 manage.py runserver 0.0.0.0:8000
