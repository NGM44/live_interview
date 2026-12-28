#!/usr/bin/env bash
# Starts everything an interview needs on this computer, and keeps a Mac awake meanwhile.
# Ctrl+C stops it all.
set -euo pipefail
cd "$(dirname "$0")"

need() { command -v "$1" >/dev/null || { echo "Missing $1. $2" >&2; exit 1; }; }
need node "Install Node 24 or newer from https://nodejs.org"
node -e 'process.exit(parseInt(process.versions.node) < 24 ? 1 : 0)' ||
  { echo "Node 24 or newer is needed, and this is $(node -v). Get it from https://nodejs.org" >&2; exit 1; }
need uv "Install it from https://docs.astral.sh/uv"
unused() {
  (exec 3<> "/dev/tcp/127.0.0.1/$1") 2>/dev/null || return 0
  echo "Another program is using port $1. Stop it, then run this again." >&2
  exit 1
}
unused 3000

if [ ! -f .env ]; then
  (umask 077 && sed "s/^OBSERVER_SECRET=$/OBSERVER_SECRET=$(openssl rand -hex 32)/" .env.example > .env)
  echo "Created .env with settings for this computer."
fi
set -a; . ./.env; set +a
export NODE_OPTIONS=--disable-warning=ExperimentalWarning NEXT_TELEMETRY_DISABLED=1

logs="$PWD/data/logs"
mkdir -p "$logs"

echo "Preparing. The first time, this downloads about 520 MB."
(cd agent && uv sync --frozen --quiet && .venv/bin/python download_models.py)
# Shows what a step printed only if it fails.
quietly() { "${@:2}" > "$logs/$1.log" 2>&1 || { tail -n 30 "$logs/$1.log" >&2; exit 1; }; }
[ web/node_modules/.package-lock.json -nt web/package-lock.json ] || quietly install npm --prefix web ci
quietly build npm --prefix web run build

# Each part runs in its own process group, so stopping it also stops everything it started.
launch() {
  local name=$1
  shift
  set -m
  "$@" > "$logs/$name.log" 2>&1 < /dev/null &
  set +m
  groups+=("$!")
}
alive() { kill -0 -- "-$1" 2>/dev/null; }
end() {
  kill -TERM -- "-$1" 2>/dev/null || return 0
  for _ in $(seq $(($2 * 4))); do
    alive "$1" || return 0
    sleep 0.25
  done
  kill -KILL -- "-$1" 2>/dev/null || true
}

groups=()
stop() {
  trap - EXIT
  trap '' INT TERM HUP
  # The observer started last and stops first, while there is still something to save its last lines to.
  local seconds=25 i
  for ((i = ${#groups[@]} - 1; i >= 0; i--)); do
    end "${groups[i]}" "$seconds"
    seconds=2
  done
}
trap stop EXIT
trap 'echo "Stopping"; exit 130' INT TERM HUP

web() { cd web && exec node_modules/.bin/next start -H 127.0.0.1; }
observer() {
  trap exit TERM
  cd agent
  # A call can carry on without the observer for a moment, so bring it back if it ever fails.
  while true; do
    .venv/bin/python main.py start || true
    echo "The observer stopped. Starting it again."
    sleep 2
  done
}

if command -v caffeinate >/dev/null; then caffeinate -i -w $$ & fi

case "$LIVEKIT_URL" in
  *localhost* | *127.0.0.1*)
    need livekit-server "On a Mac: brew install livekit"
    unused 7880
    launch livekit livekit-server --dev --config-body "logging: { level: warn }"
    ;;
esac
launch web web
launch observer observer

ready() { curl -sf -o /dev/null "$WEB_URL" && grep -q "registered worker" "$logs/observer.log"; }
told=no
while true; do
  for group in "${groups[@]}"; do
    alive "$group" && continue
    echo "Something stopped working. The last lines of each log in data/logs:" >&2
    tail -n 5 "$logs"/{livekit,web,observer}.log >&2 || true
    exit 1
  done
  if [ $told = no ] && ready; then
    echo "Ready. Open $WEB_URL to set up an interview. Press Ctrl+C to stop."
    told=yes
  fi
  sleep 1
done
