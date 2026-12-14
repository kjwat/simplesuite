#!/bin/sh
# Ubuntu 24.04. Use the suite's reviewed package boundary for live installs only.
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
cd "$root"
stage=${DESTDIR:-}
build=${SIMPLETRANSLATE_BUILD_DIR:-build}
mode=install
deps=${SIMPLESUITE_INSTALL_PACKAGES:-1}
for arg in "$@"; do
    case "$arg" in
        --no-deps) deps=0 ;;
        --uninstall|--copy-built|--build-only) mode=$arg ;;
        --help|-h)
            echo "Usage: ./install-simpletranslate.sh [--no-deps] [--build-only|--copy-built|--uninstall]"
            exit 0 ;;
        *) echo "Unknown argument: $arg" >&2; exit 2 ;;
    esac
done
case "$stage" in
    '') ;;
    /*) mkdir -p -- "$stage"; stage=$(realpath -e -- "$stage"); test "$stage" != /; deps=0 ;;
    *) echo 'DESTDIR must be absolute.' >&2; exit 2 ;;
esac
if [ "$mode" != --uninstall ] && [ "$mode" != --copy-built ]; then
    if [ "$deps" = 1 ]; then
        # Package names are one literal per line.
        # shellcheck disable=SC2046
        ./install-missing-packages.sh debian $(cat simpletranslate/ubuntu-packages.txt)
    fi
    "${MAKE:-make}" --no-print-directory BUILD_DIR="$build" simpletranslate
    [ "$mode" != --build-only ] || exit 0
    mode=--copy-built
fi
if [ -z "$stage" ] && [ "$(id -u)" != 0 ]; then
    exec sudo -- env SIMPLETRANSLATE_BUILD_DIR="$build" /bin/sh "$root/install-simpletranslate.sh" "$mode"
fi
bin=$stage/usr/local/bin
data=$stage/usr/local/share/simplesuite/simpletranslate
apps=$stage/usr/local/share/applications
desktop=org.simplesuite.Simpletranslate.desktop
for dir in "$bin" "$data" "$apps"; do
    if [ -n "$stage" ]; then
        case "$(realpath -m -- "$dir")/" in
            "$stage"/*) ;;
            *) echo "Directory escapes DESTDIR: $dir" >&2; exit 1 ;;
        esac
    fi
done
if [ "$mode" = --uninstall ]; then
    rm -f -- "$bin/simpletranslate" "$data/simpletranslate.svg" "$data/README.md" "$data/ubuntu-packages.txt" "$apps/$desktop"
    rmdir "$data" 2>/dev/null || :
    exit 0
fi
install -d -m 755 "$bin" "$data" "$apps"
copy_file() {
    tmp=$(mktemp "$3.tmp.XXXXXXXX")
    trap 'rm -f -- "$tmp"' EXIT
    install -m "$1" "$2" "$tmp"
    cmp "$2" "$tmp"
    mv -fT -- "$tmp" "$3"
    trap - EXIT
}
copy_file 755 "$build/simpletranslate" "$bin/simpletranslate"
copy_file 644 assets/simpletranslate.svg "$data/simpletranslate.svg"
copy_file 644 simpletranslate/README.md "$data/README.md"
copy_file 644 simpletranslate/ubuntu-packages.txt "$data/ubuntu-packages.txt"
copy_file 644 "assets/$desktop" "$apps/$desktop"
