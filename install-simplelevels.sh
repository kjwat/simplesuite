#!/bin/sh
# Build as the caller and elevate only the system copy.
set -eu
cd "$(dirname "$0")"
case ${1:-} in
    '') make simplelevels ;;
    --copy-built) ;;
    *) echo "Usage: $0 [--copy-built]" >&2; exit 2 ;;
esac
build=${SIMPLELEVELS_BUILD_DIR:-$PWD/build}
for app in simplelevels simplelevelsd; do
    test -x "$build/$app" || { echo "Missing $build/$app" >&2; exit 1; }
done
dest=${DESTDIR:-}
sh ./install-payload.sh "$dest/usr/local/bin" "$dest/usr/local/share/simplesuite" \
    sh simplelevels/install.sh "$build" "$dest"
if [ -z "$dest" ] && [ "$(id -u)" -ne 0 ] && command -v systemctl >/dev/null &&
    systemctl --user show-environment >/dev/null 2>&1; then
    systemctl --user daemon-reload
    if [ ! -e "${XDG_CONFIG_HOME:-$HOME/.config}/simplelevels/disabled" ]; then
        systemctl --user enable --now simplelevels.service
    fi
fi
