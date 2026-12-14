import sys
from . import VERSION


def main():
    if "--version" in sys.argv:
        print("simpletranslate", VERSION)
        return 0
    try:
        from .app import App
        from gi.repository import GLib
        GLib.set_prgname("org.simplesuite.Simpletranslate")
        GLib.set_application_name("SimpleTranslate")
    except (ImportError, ValueError) as exc:
        print("SimpleTranslate needs its Python and GTK dependencies. "
              "Run ./install-simpletranslate.sh.\n"+str(exc), file=sys.stderr)
        return 1
    if "--check" in sys.argv:
        from .ocr import packs
        try:
            available = packs()
            if not available:
                raise RuntimeError("No Tesseract language packs found.")
        except (OSError, RuntimeError) as exc:
            print("Check Tesseract and its language packs.", exc, file=sys.stderr)
            return 1
        print("SimpleTranslate", VERSION, "· OCR", ", ".join(available))
        return 0
    return App().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
