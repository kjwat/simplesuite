# SimplePDF

SimplePDF uses the system GTK 3 Evince libraries. Its document window embeds
the same EvView widget as Evince. Both readers use the installed PDF backend,
page cache implementation and Cairo painting code for text and scanned pages.

Run `./install-simplepdf.sh` as your regular user to install dependencies, build,
and install to `/usr/local`. `--no-deps`, `--build-only`, `--uninstall` and an
absolute `DESTDIR` are supported. `make full` / `make install-full` include it on
Linux and FreeBSD. Base terminal builds remain independent of GTK/Evince.

Open with `simplepdf [--] file.pdf` or the desktop launcher. Multiple filenames
open separate windows. Scriptorium supplies `pdf='simplepdf'`. Use `simplebook`
or its `book` shortcut for terminal PDF/EPUB/Kindle reading. Bash's `read` builtin
stays available.

Ctrl+O opens, Ctrl+F searches, Ctrl+G / Ctrl+Shift+G move between matches, Ctrl+L
selects a page number or label, and Ctrl+C copies selection. Pinch and Ctrl+wheel
zoom; Ctrl+plus/minus zoom by steps; Ctrl+0 selects 100%. The menu contains fit
width/page, rotation, history and keyboard help. Alt+Left/Right move through
reading history. F9 opens contents, F7 toggles caret navigation, F11 toggles
fullscreen, and i hides the header. Escape dismisses search/fullscreen/focus.
Letters are shortcuts only outside text fields. Normal two-finger scrolling
and text selection remain native. Ctrl+W or q closes a window.

Reading position and window size are stored privately under
`${XDG_STATE_HOME:-~/.local/state}/simplepdf`, retaining at most 200 documents.
No passwords, document text, or search terms are stored. Source files are never
saved or modified. File changes reload with position preserved. A failed open
keeps the previous document available.

This reader exposes no editor, annotation tools, printing, OCR, conversion,
accounts or document library. Existing annotations and form appearances render
normally. Use SimpleBook for reflowed terminal text and ebook formats.

Pinch requires the session/input driver to deliver native GTK gesture events.
Ctrl+wheel is also available; it is a separate input method, not evidence of a
physical touchpad test. A first open reads Evince's saved sizing mode and zoom
for the PDF when available, then falls back to Evince's defaults. The fallback when neither source supplies a sizing mode is fit-width. Reopening in SimplePDF restores its own saved position and zoom.
Fit-width and fit-page depend on the space available in each reader's window.

For a pixel comparison against the installed GTK 3 Evince application, run
`make test-simplepdf-evince`. The check opens the same document in both programs
on a private display and compares text crops at four scales, including a
half-pixel rounding boundary. It requires Xvfb, xauth, dbus-run-session,
Python with Pillow and Pycairo, and the Evince executable.
