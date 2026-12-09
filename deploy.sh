#!/usr/bin/env bash
#
# Deploy the Coding Teacher web app (and its Telegram bot) as a systemd user
# service on Linux. Idempotent — safe to re-run after pulling code changes.
#
# What it does:
#   1. Verifies prerequisites (systemd, uv, .env, the database)
#   2. Runs `uv sync`, and `teacher fetch-vendor` (Pyodide, about 13.5 MB, once)
#   3. Backs up the database (a restart may upgrade its schema)
#   4. Optionally writes a journald drop-in to cap log size at 50M (sudo)
#   5. Writes the app unit, plus a nightly backup service and timer
#   6. Enables user lingering so the service starts at boot (sudo)
#   7. Enables and (re)starts the service and the timer, then prints status
#
# What it does NOT do:
#   - Read or modify your .env (you manage secrets yourself)
#   - Pull code from git (run `git pull` separately)
#   - Set up Cloudflare (see DEPLOY.md)

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="rr-coding-teacher"
PORT="${TEACHER_PORT:-8001}"
BACKUP_DIR="$HOME/backups/coding-teacher"
BACKUP_KEEP=14
DB_FILE="$PROJECT_DIR/teacher.db"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT_FILE="$UNIT_DIR/${SERVICE_NAME}.service"
BACKUP_UNIT="$UNIT_DIR/${SERVICE_NAME}-backup.service"
BACKUP_TIMER="$UNIT_DIR/${SERVICE_NAME}-backup.timer"
JOURNALD_DROPIN="/etc/systemd/journald.conf.d/${SERVICE_NAME}.conf"

step() { echo; echo "=== $1 ==="; }
err()  { echo "Error: $1" >&2; exit 1; }

# ---------- 1. preflight ----------
step "Preflight"

command -v systemctl >/dev/null || err "systemctl not found — this script requires systemd."
command -v uv        >/dev/null || err "'uv' not found. Install it with: curl -LsSf https://astral.sh/uv/install.sh | sh"
[[ -f "$PROJECT_DIR/.env" ]]    || err ".env not found at $PROJECT_DIR/.env. Run: cp env.example .env && \$EDITOR .env"
# systemd reads .env as plain KEY=value lines; it does not understand `export`.
if grep -qE '^[[:space:]]*export[[:space:]]' "$PROJECT_DIR/.env"; then
    err ".env has 'export' lines. systemd cannot read them: remove the word 'export'."
fi
if grep -qE '^[A-Za-z_][A-Za-z0-9_]*=.*[[:space:]]#' "$PROJECT_DIR/.env"; then
    err ".env has a comment after a value. systemd would keep it in the value: put comments on their own lines."
fi
[[ -f "$DB_FILE" ]] || err "No database at $DB_FILE. First run:
  uv run teacher init-db
  uv run teacher add-user <parent name> --role parent
  uv run teacher add-user <kid name> --role kid"

case "$PROJECT_DIR$HOME" in
    *[[:space:]%]*) err "The project or home path contains a space or %, which systemd unit lines cannot take." ;;
esac

UV_PATH="$(command -v uv)"
echo "Project:   $PROJECT_DIR"
echo "uv:        $UV_PATH"
echo "User:      $USER"
echo "Port:      127.0.0.1:$PORT"
echo "Unit file: $UNIT_FILE"

# ---------- 2. dependencies ----------
step "Syncing dependencies (uv sync)"
(cd "$PROJECT_DIR" && uv sync)
step "Fetching Pyodide for the kid's Run button (once; checked against a pinned sha256)"
(cd "$PROJECT_DIR" && uv run teacher fetch-vendor)

# ---------- 3. backup before the restart ----------
step "Backing up the database to $BACKUP_DIR"
(cd "$PROJECT_DIR" && uv run teacher backup --dir "$BACKUP_DIR" --keep "$BACKUP_KEEP")

# ---------- 4. journald drop-in (optional) ----------
step "Journald config (caps logs at 50M)"
if [[ -f "$JOURNALD_DROPIN" ]]; then
    echo "Already present at $JOURNALD_DROPIN — skipping."
else
    read -rp "Write $JOURNALD_DROPIN (requires sudo)? [Y/n] " ans
    if [[ ! "$ans" =~ ^[Nn]$ ]]; then
        sudo install -d /etc/systemd/journald.conf.d
        sudo tee "$JOURNALD_DROPIN" > /dev/null <<'EOF'
[Journal]
Storage=persistent
SystemMaxUse=50M
SystemKeepFree=200M
EOF
        sudo systemctl restart systemd-journald
        echo "Journald configured."
    else
        echo "Skipped."
    fi
fi

# ---------- 5. systemd units ----------
step "Writing systemd units"
mkdir -p "$UNIT_DIR"
cat > "$UNIT_FILE" <<EOF
[Unit]
Description=Coding Teacher (web app and Telegram bot)

# A user unit cannot wait for the system's network; Restart= covers a late network.
# --no-sync: deploy.sh already ran uv sync, so starting never needs PyPI.
[Service]
Type=simple
WorkingDirectory=$PROJECT_DIR
EnvironmentFile=$PROJECT_DIR/.env
ExecStart=$UV_PATH run --no-sync teacher serve --host 127.0.0.1 --port $PORT
Restart=on-failure
RestartSec=10s

[Install]
WantedBy=default.target
EOF
echo "Wrote $UNIT_FILE"

cat > "$BACKUP_UNIT" <<EOF
[Unit]
Description=Coding Teacher nightly database backup

[Service]
Type=oneshot
WorkingDirectory=$PROJECT_DIR
ExecStart=$UV_PATH run --no-sync teacher backup --dir $BACKUP_DIR --keep $BACKUP_KEEP
EOF
echo "Wrote $BACKUP_UNIT"

cat > "$BACKUP_TIMER" <<EOF
[Unit]
Description=Run the Coding Teacher backup every night

[Timer]
OnCalendar=*-*-* 03:30:00
Persistent=true

[Install]
WantedBy=timers.target
EOF
echo "Wrote $BACKUP_TIMER"

# ---------- 6. linger ----------
step "User lingering (lets the service start at boot without you logged in)"
LINGER="$(loginctl show-user "$USER" -p Linger 2>/dev/null || true)"
if [[ "$LINGER" == "Linger=yes" ]]; then
    echo "Already enabled for $USER."
else
    read -rp "Enable lingering for $USER (requires sudo)? [Y/n] " ans
    if [[ ! "$ans" =~ ^[Nn]$ ]]; then
        sudo loginctl enable-linger "$USER"
        echo "Lingering enabled."
    else
        echo "Skipped — service will only run while you're logged in."
        echo "  Run later: sudo loginctl enable-linger $USER"
    fi
fi

# ---------- 7. reload + (re)start ----------
step "Reloading systemd and starting the service"
systemctl --user daemon-reload
systemctl --user enable "${SERVICE_NAME}.service" >/dev/null
systemctl --user enable --now "${SERVICE_NAME}-backup.timer" >/dev/null
systemctl --user restart "${SERVICE_NAME}.service"

# Give it a moment to crash if it's going to
sleep 3

step "Status"
systemctl --user --no-pager status "${SERVICE_NAME}.service" || true
echo
systemctl --user --no-pager list-timers "${SERVICE_NAME}-backup.timer" || true

cat <<EOF

Done. The app listens on 127.0.0.1:$PORT only.

Tail live logs:
  journalctl --user -u $SERVICE_NAME -f

Restart after code changes:
  cd $PROJECT_DIR && git pull && ./deploy.sh

Backups (newest $BACKUP_KEEP kept):
  ls $BACKUP_DIR

EOF
