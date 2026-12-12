#!/usr/bin/env python3
"""Compare text pixels painted by the actual GTK 3 Evince and SimplePDF windows."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time

import cairo
from PIL import ImageChops, ImageGrab


def make_page(path):
    pdf = cairo.PDFSurface(str(path), 432, 648)
    context = cairo.Context(pdf)
    context.set_source_rgb(1, 0, 1)
    # Registration marks locate the same text independently of window chrome.
    for x, y in ((32, 36), (275, 165)):
        context.rectangle(x, y, 5, 5)
        context.fill()
    context.set_source_rgb(0, 0, 0)
    for line in range(7):
        context.select_font_face('DejaVu Serif' if line < 4 else 'DejaVu Sans')
        context.set_font_size(7 + line)
        context.move_to(39, 53 + line * 16)
        context.show_text('The fine print – Wavy fjords, office, 123.')
    pdf.finish()


def page_crop():
    screen = ImageGrab.grab(xdisplay=os.environ['DISPLAY']).convert('RGB')
    red, green, blue = screen.split()
    magenta = ImageChops.subtract(ImageChops.darker(red, blue), green)
    bounds = magenta.point(lambda channel: 255 if channel > 200 else 0).getbbox()
    if bounds and bounds[2] - bounds[0] > 30 and bounds[3] - bounds[1] > 30:
        area = screen.crop(bounds)
        # A marker-only frame or an empty page must never count as a text match.
        if sum(area.convert('L').histogram()[:64]) > 100:
            return area
    return None


def capture(program, path):
    if page_crop() is not None:
        raise RuntimeError('Previous document is still visible')
    process = subprocess.Popen([program, str(path)])
    try:
        deadline = time.monotonic() + 15
        previous = None
        while time.monotonic() < deadline:
            time.sleep(.15)
            if process.poll() is not None:
                raise RuntimeError(f'{program} exited before displaying the PDF')
            current = page_crop()
            if current and previous and current.size == previous.size:
                if current.tobytes() == previous.tobytes():
                    return current
            previous = current
        raise RuntimeError(f'{program} did not display the marked text')
    finally:
        process.terminate()
        process.wait(timeout=5)


def compare(binary, directory):
    def setting(key, value):
        subprocess.run(['gsettings', 'set', 'org.gnome.Evince.Default', key, value], check=True)

    setting('sizing-mode', 'free')
    setting('show-sidebar', 'false')
    for scale in ('0.82854589083773655', '1', '1.25', str(903 / 432)):
        setting('zoom', scale)
        # Separate URIs avoid reusing either application's last zoom.
        path = directory / f'text-{scale}.pdf'
        make_page(path)
        reference = capture('evince', path)
        rendered = capture(binary, path)
        if reference.size != rendered.size or reference.tobytes() != rendered.tobytes():
            raise AssertionError(f'Text differs at model scale {scale}: '
                                 f'Evince {reference.size}, SimplePDF {rendered.size}')
        print(f'Model scale {scale}, {rendered.width} × {rendered.height}: identical RGB pixels')


def main():
    if len(sys.argv) == 4 and sys.argv[1] == '--private-display':
        compare(sys.argv[2], Path(sys.argv[3]))
        return
    binary = str(Path(sys.argv[1]).resolve(strict=True))
    with tempfile.TemporaryDirectory(prefix='simplepdf-evince-') as temporary:
        directory = Path(temporary)
        runtime = directory / 'runtime'
        runtime.mkdir(mode=0o700)
        env = dict(os.environ, XDG_RUNTIME_DIR=str(runtime), XDG_CONFIG_HOME=str(directory/'config'),
                   XDG_STATE_HOME=str(directory/'state'), XDG_DATA_HOME=str(directory/'data'),
                   XDG_CURRENT_DESKTOP='', GIO_USE_VFS='local', GSETTINGS_BACKEND='keyfile',
                   GDK_BACKEND='x11', GTK_USE_PORTAL='0', NO_AT_BRIDGE='1')
        env.pop('WAYLAND_DISPLAY', None)
        subprocess.run(['xvfb-run', '-a', '-s', '-screen 0 2560x1920x24',
                        'dbus-run-session', '--', sys.executable, __file__,
                        '--private-display', binary, temporary], env=env, check=True)


if __name__ == '__main__':
    main()
