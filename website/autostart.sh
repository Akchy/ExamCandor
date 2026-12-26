#!/bin/bash
# Run everything by itself, also after a restart of the server:  ./autostart.sh on   or   ./autostart.sh off
# The website, its database and the worker always run. The worker turns the AI model on when videos are waiting, and off
# after 10 minutes without work, because it fills both GPUs.
# To run without anybody logged in, an administrator must once do:  sudo loginctl enable-linger USERNAME
set -e
cd "$(dirname "$(realpath "$0")")"
N=${NAME:-examcandor} PORT=${PORT:-8400} DATA=${EXAMCANDOR_DATA:-$(realpath ..)/data}
RECORDINGS=${EXAMCANDOR_RECORDINGS:-$(realpath ..)/recordings}  # where the admins copy exams to
UNITS=$HOME/.config/systemd/user
if [ "$1" = off ]; then
  systemctl --user disable --now "$N-web" "$N-worker" 2> /dev/null || true
  systemctl --user stop "$N-model" 2> /dev/null || true
  systemctl --user disable --now "$N-db" 2> /dev/null || true
  rm -f "$UNITS/$N"-{db,web,worker,model}.service
  systemctl --user daemon-reload; echo "Automatic start is off, and the programs have stopped."; exit
fi
[ "$1" = on ] || { sed -n 2,5p "$0"; exit 1; }
if (exec 3<> "/dev/tcp/127.0.0.1/$PORT") 2> /dev/null && ! systemctl --user -q is-active "$N-web"; then
  echo "The website is already running in a terminal. Stop it there first (Ctrl+C), then run this again."; exit 1
fi
PY="$PWD/.venv/bin/python -m examcandor"
unit() {  # name, description, [Unit] lines, [Service] lines
  printf '[Unit]\nDescription=%s\n%s\n\n[Service]\nWorkingDirectory=%s\nEnvironment=EXAMCANDOR_DATA=%s\nEnvironment=EXAMCANDOR_RECORDINGS=%s\nUMask=0077\nNoNewPrivileges=yes\n%s\n\n[Install]\nWantedBy=default.target\n' \
    "$2" "$3" "$PWD" "$DATA" "$RECORDINGS" "$4" > "$UNITS/$N-$1.service"
}
NEEDS="Wants=$N-db.service"$'\n'"After=$N-db.service"$'\nStartLimitIntervalSec=0'
AGAIN=$'Restart=always\nRestartSec=10'
mkdir -p "$UNITS"
unit db "ExamCandor: database" "StartLimitIntervalSec=0" \
  "Type=forking"$'\n'"PIDFile=$DATA/db/data/postmaster.pid"$'\n'"ExecStart=$PY start-db"$'\n'"ExecStop=$PY stop-db"$'\nRestart=on-failure\nRestartSec=5'
unit web "ExamCandor: website" "$NEEDS" "EnvironmentFile=-$PWD/.env"$'\n'"ExecStart=$PY serve --port $PORT"$'\n'"$AGAIN"
unit worker "ExamCandor: checks videos" "$NEEDS" \
  "Environment=MODEL_SERVICE=$N-model"$'\n'"ExecStart=$PY worker"$'\n'"$AGAIN"$'\nTimeoutStopSec=120'
unit model "ExamCandor: AI model, turned on and off by the worker" "StartLimitIntervalSec=0" \
  "ExecStart=$PWD/models.sh"$'\nTimeoutStopSec=60'
systemctl --user -q is-active "$N-db" || EXAMCANDOR_DATA=$DATA $PY stop-db > /dev/null 2>&1 || true  # it may have been started from a terminal
systemctl --user daemon-reload
systemctl --user enable "$N-db" "$N-web" "$N-worker" 2> /dev/null
systemctl --user restart "$N-db" "$N-web" "$N-worker"
echo "Running: http://localhost:$PORT"
[ "$(loginctl show-user "$USER" -p Linger --value)" = yes ] || echo "Not yet after a restart of the server. An administrator must run: sudo loginctl enable-linger $USER"
