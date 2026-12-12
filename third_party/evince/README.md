# Evince view used by the historical rendering tests

Source: GNOME Evince 48.1, from Debian's `evince_48.1.orig.tar.xz`.
Archive SHA256: `5755a5270c94d58bf300c2367c764b2789176e3c5a288c3d9154b76ebaf0d3ef`.
Upstream: https://gitlab.gnome.org/GNOME/evince/-/tree/48.1/libview

This directory contains the view sources, their headers/generator templates,
the public aggregate view header, and required private document headers.
Individual source files retain their copyright and license notices; see COPYING.
SimplePDF is GPL-3.0-or-later. The two rendering changes are preserved as
`tests/evince-cache-precision.patch` and `tests/evince-damage-origin.patch`.
The caret selection anchor is initialized before cursor movement to keep
optimized builds warning-free; this change is preserved as
`tests/evince-caret-anchor.patch`.
Other view implementation code is unchanged from the audited Evince release.

The production SimplePDF executable links to the system libevview and
libevdocument. This snapshot is built only for the historical
`test-simplepdf-cache-precision` and `test-simplepdf-damage` targets.
The Evince CSS and page-frame artwork used in SimplePDF retain their licenses.
