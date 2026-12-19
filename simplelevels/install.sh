#!/bin/sh
set -eu
build=$1
prefix=$2/usr/local
share=$prefix/share/simplesuite/simplelevels
copy() {
    install -d "$(dirname "$3")"
    install -m "$1" "$2" "$3.tmp.$$"
    mv -f "$3.tmp.$$" "$3"
}
for name in simplelevels simplelevelsd; do
    copy 755 "$build/$name" "$prefix/bin/$name"
done
copy 644 assets/simplelevels.svg "$share/simplelevels.svg"
copy 644 simplelevels/README.md "$share/README.md"
copy 644 simplelevels/simplelevels.service "$prefix/share/systemd/user/simplelevels.service"
copy 644 assets/org.simplesuite.Simplelevels.desktop "$prefix/share/applications/org.simplesuite.Simplelevels.desktop"
