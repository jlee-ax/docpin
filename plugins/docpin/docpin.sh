#!/bin/sh
# Native bootstrap: no preinstalled Python, Node, sudo or shell profile edits.
set -eu
is_apple_silicon() {
  [ "$(/usr/bin/uname -s)" = Darwin ] || return 1
  case "$(/usr/bin/uname -m)" in
    arm64) return 0 ;;
    x86_64)
      # Rosetta reports x86_64, so confirm the underlying ARM hardware.
      arm64_hardware=$(/usr/sbin/sysctl -n hw.optional.arm64 2>/dev/null) && [ "$arm64_hardware" = 1 ]
      ;;
    *) return 1 ;;
  esac
}
if ! is_apple_silicon; then
  printf '%s\n' 'DocPin supports Apple Silicon macOS and Windows x64 only.' >&2
  exit 1
fi
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
selected_home=${DOCPIN_HOME:-}
if [ "${1:-}" = --home ]; then
  [ "$#" -ge 3 ] || { printf '%s\n' '--home requires a path and action' >&2; exit 1; }
  selected_home=$2
  shift 2
fi
[ "$#" -gt 0 ] || set -- setup
home=${selected_home:-"$HOME/Library/Application Support/DocPin"}
if [ -n "$selected_home" ]; then
  set -- --home "$selected_home" "$@"
fi
sha=95eb8c87d16af37c54e9765e31d8c56c0d8ffa9968ea0f704f73a9b83f84e9f9
url='https://github.com/astral-sh/python-build-standalone/releases/download/20261026/cpython-3.14.10%2B20261026-aarch64-apple-darwin-install_only_stripped.tar.gz'
temporary=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/docpin-bootstrap.XXXXXXXX")
temporary=$(CDPATH= cd -- "$temporary" && pwd -P)
trap '/bin/rm -rf -- "$temporary"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
archive="$temporary/python.tar.gz"
cache="$home.runtime/archives/$sha"
if [ -f "$cache" ] && [ "$(/usr/bin/shasum -a 256 "$cache" | /usr/bin/awk '{print $1}')" = "$sha" ]; then
  /bin/cp -- "$cache" "$archive"
else
  /usr/bin/curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' \
    --connect-timeout 20 --max-time 900 --max-filesize 26753457 --output "$archive" "$url"
fi
[ "$(/usr/bin/shasum -a 256 "$archive" | /usr/bin/awk '{print $1}')" = "$sha" ] || {
  printf '%s\n' 'Bootstrap checksum mismatch; nothing was installed.' >&2; exit 1;
}
/usr/bin/tar -xzf "$archive" -C "$temporary"
PYTHONDONTWRITEBYTECODE=1 "$temporary/python/bin/python3.14" -E -s -B "$root/app/scripts/docpin_setup.py" \
  --bootstrap-archive "$archive" --bundle "$root" "$@"
