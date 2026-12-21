#!/bin/sh
set -eu

parent="$HOME/.local/share/auto-smoke"
destination="$parent/ios-search"
if [ -x "$destination/axe" ]; then
  exit 0
fi
if [ -e "$destination" ]; then
  echo "Incomplete AXe installation: $destination" >&2
  exit 1
fi
umask 077
mkdir -p "$parent"
stage=$(mktemp -d "$parent/.ios-search.XXXXXXXX")
trap 'rm -rf "$stage"' EXIT
if [ "$#" -eq 1 ]; then
  cp "$1" "$stage/axe.tar.gz"
else
  curl --fail --silent --show-error --location --proto '=https' --max-time 90 \
    https://github.com/cameroncooke/AXe/releases/download/v2.3.0/AXe-macOS-v2.3.0-universal.tar.gz \
    -o "$stage/axe.tar.gz"
fi
cd "$stage"
printf '%s  axe.tar.gz\n' '30ce35792b98bf65374383ff68c764a55241402b4948f8bf660b156ddcb0357a' | shasum -a 256 -c -
mkdir payload
tar -xzf axe.tar.gz -C payload
codesign --verify --deep --strict payload/axe
payload/axe --version
python3 -c 'import os, sys; os.rename("payload", sys.argv[1])' "$destination"
