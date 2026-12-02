#!/usr/bin/env bash
# Control the resident Mano-P daemon.
#   ./daemonctl.sh start|stop|restart|status|ping
set -uo pipefail

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DAEMON="$PROJECT/daemon/mano_daemon.py"
VENV_PY="$PROJECT/venv/bin/python3"
SOCKET="$HOME/.mano/daemon.sock"
PIDFILE="$HOME/.mano/daemon.pid"
SUP_PIDFILE="$HOME/.mano/daemon.supervisor.pid"
LOGFILE="$HOME/.mano/daemon.log"

say()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[fail]\033[0m %s\n' "$*" >&2; exit 1; }

src_dir() {
  ls -d /opt/homebrew/Cellar/mano-cua/*/libexec/venv/src 2>/dev/null | tail -1
}

is_running() {
  [ -S "$SOCKET" ] || return 1
  # The daemon answers {"ok": true, ...} — allow optional whitespace.
  printf '{"cmd":"ping"}\n' | nc -U -w 3 "$SOCKET" 2>/dev/null | grep -qE '"ok":[[:space:]]*true'
}

case "${1:-status}" in
  start)
    if is_running; then
      say "daemon already running (socket: $SOCKET)"
      exit 0
    fi
    [ -x "$VENV_PY" ] || die "venv python missing: $VENV_PY (run setup.sh)"
    SRC="$(src_dir)" || true
    [ -n "${SRC:-}" ] || die "upstream mano-cua source not found in Homebrew cellar"
    mkdir -p "$HOME/.mano"
    say "starting resident daemon (model stays in memory between tasks)"
    # Supervisor loop: if the daemon dies (e.g. a client disconnects mid-write),
    # it is restarted automatically after a short pause.
    PYTHONPATH="$SRC" nohup bash -c '
      while true; do
        "'"$VENV_PY"'" "'"$DAEMON"'" >>"'"$LOGFILE"'" 2>&1
        code=$?
        echo "[supervisor] daemon exited (code $code), restarting in 3s" >>"'"$LOGFILE"'"
        sleep 3
      done' >>"$LOGFILE" 2>&1 &
    echo $! > "$SUP_PIDFILE"
    disown
    for _ in $(seq 1 60); do
      if is_running; then
        say "daemon ready: $SOCKET"
        printf '{"cmd":"ping"}\n' | nc -U -w 5 "$SOCKET" 2>/dev/null | head -1
        exit 0
      fi
      sleep 1
    done
    warn "daemon did not become ready — last log lines:"
    tail -20 "$LOGFILE" >&2
    exit 1
    ;;
  stop)
    # Kill the supervisor first, otherwise it restarts the daemon instantly.
    if [ -f "$SUP_PIDFILE" ]; then
      kill "$(cat "$SUP_PIDFILE")" 2>/dev/null || true
      rm -f "$SUP_PIDFILE"
    fi
    if [ -S "$SOCKET" ]; then
      printf '{"cmd":"shutdown"}\n' | nc -U -w 3 "$SOCKET" >/dev/null 2>&1 || true
    fi
    if [ -f "$PIDFILE" ]; then
      kill "$(cat "$PIDFILE")" 2>/dev/null || true
      rm -f "$PIDFILE"
    fi
    pkill -f "mano_daemon.py" 2>/dev/null || true
    rm -f "$SOCKET"
    say "daemon stopped"
    ;;
  restart)
    "$0" stop >/dev/null 2>&1
    sleep 1
    "$0" start
    ;;
  status|ping)
    if is_running; then
      say "daemon running"
      printf '{"cmd":"ping"}\n' | nc -U -w 5 "$SOCKET" 2>/dev/null | head -1
      exit 0
    fi
    warn "daemon not running (start with: $0 start)"
    exit 1
    ;;
  *)
    echo "usage: $0 start|stop|restart|status" >&2
    exit 2
    ;;
esac
