#!/bin/sh
# Run from the checkout. An optional unpacked Ubuntu test runtime stays in build/.
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
runtime=$root/build/simpletranslate-runtime/usr
if [ -x "$runtime/bin/tesseract" ] && [ -d "$runtime/lib/python3/dist-packages/fitz" ]; then
    arch=$(/usr/bin/python3 -c 'import sysconfig; print(sysconfig.get_config_var("MULTIARCH"))')
    export PYTHONPATH="$runtime/lib/python3/dist-packages${PYTHONPATH:+:$PYTHONPATH}"
    export LD_LIBRARY_PATH="$runtime/lib/$arch${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    export PATH="$runtime/bin:$PATH" TESSDATA_PREFIX="$runtime/share/tesseract-ocr/5/tessdata"
fi
export PYTHONDONTWRITEBYTECODE=1
if [ ! -x "$root/build/simpletranslate" ] || ! make -s -q -C "$root" build/simpletranslate; then
    make -s -C "$root" build/simpletranslate
fi
exec "$root/build/simpletranslate" "$@"
