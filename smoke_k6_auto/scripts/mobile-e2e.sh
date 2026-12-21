#!/bin/sh
# Run one local simulator command in the same named session throughout a journey.
set -eu
if [ "$#" -lt 4 ]; then
  echo "Usage: mobile-e2e.sh ios|android SIMULATOR_ID SESSION COMMAND [ARGS...]" >&2
  exit 2
fi
platform=$1
device=$2
session=$3
shift 3
case "$platform" in
  ios) selector=--udid ;;
  android)
    if ! printf '%s\n' "$device" | grep -Eq '^emulator-[0-9]+$'; then
      echo "Android target must be an emulator serial from adb devices." >&2
      exit 2
    fi
    selector=--serial ;;
  *) echo "Select ios or android." >&2; exit 2 ;;
esac
case "$session" in ''|-*|*[!A-Za-z0-9_-]*) echo "Invalid session name." >&2; exit 2 ;; esac
# This entry point is for local E2E only. Selection belongs to the positional arguments.
for arg in "$@"; do
  case "$arg" in
    --udid*|--serial*|--device*|--platform*|--session*|--physical*|--target*|--remote*|--provider*)
      echo "Conflicting target option: $arg" >&2; exit 2 ;;
  esac
done
if [ "$1" = form ]; then
  shift
  exec node "$(dirname "$0")/mobile-form.cjs" "$platform" "$device" "$session" "$@"
fi
if [ "$platform" = ios ] && [ "$1" = open ]; then
  devices=$(xcrun simctl list devices available -j)
  if ! printf '%s' "$devices" | python3 -c '
import json, sys
groups = json.load(sys.stdin)["devices"]
sys.exit(0 if any(d["udid"] == sys.argv[1] for runtime, ds in groups.items()
                 if ".iOS-" in runtime for d in ds) else 1)
' "$device"; then
    echo "Unknown iOS Simulator UDID." >&2; exit 2
  fi
fi
driver=${AUTO_SMOKE_AGENT_DEVICE:-}
if [ -z "$driver" ]; then
  driver=$(command -v agent-device || true)
fi
if [ -z "$driver" ]; then
  driver="$HOME/.local/share/auto-smoke/mobile-driver/node_modules/.bin/agent-device"
fi
if [ ! -x "$driver" ]; then
  echo "Missing agent-device; see auto-smoke/references/app.md." >&2; exit 2
fi
if [ "${AUTO_SMOKE_TIMING:-0}" = 1 ]; then
  exec /usr/bin/time -p "$driver" "$@" --platform "$platform" "$selector" "$device" --session "$session"
fi
exec "$driver" "$@" --platform "$platform" "$selector" "$device" --session "$session"
