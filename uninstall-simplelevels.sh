#!/bin/sh
# Keep the user's calibration profiles and history.
set -eu
cd "$(dirname "$0")"
dest=${DESTDIR:-}
if [ -z "$dest" ] && command -v systemctl >/dev/null &&
    systemctl --user show-environment >/dev/null 2>&1; then
    systemctl --user disable --now simplelevels.service || :
fi
prefix=$dest/usr/local
sh ./install-payload.sh "$prefix/bin" "$prefix/share/simplesuite" \
    rm -f -- "$prefix/bin/simplelevels" "$prefix/bin/simplelevelsd" \
    "$prefix/share/simplesuite/simplelevels/simplelevels.svg" \
    "$prefix/share/simplesuite/simplelevels/README.md" \
    "$prefix/share/applications/org.simplesuite.Simplelevels.desktop" \
    "$prefix/share/systemd/user/simplelevels.service"
