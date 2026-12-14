"""Local page rasterization and Tesseract layout recognition."""
import io
import subprocess
from collections import defaultdict

import fitz
from PIL import Image, ImageOps

from .importers import PDF_LOCK
from .text import identify


def page_image(path, number):
    if path.suffix.lower() == ".pdf":
        with PDF_LOCK, fitz.open(str(path)) as doc:
            page = doc[number-1]
            scale = min(3.5, 3600/max(page.rect.width, page.rect.height))
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB)
            return pix.tobytes("png")
    with Image.open(path) as img:
        img.seek(number-1)
        image = ImageOps.exif_transpose(img).convert("RGBA")
        image.thumbnail((3600, 3600))
        out = Image.new("RGB", image.size, "white")
        out.paste(image, mask=image.getchannel("A"))
        buf = io.BytesIO()
        out.save(buf, "PNG")
        return buf.getvalue()


def packs():
    output = subprocess.check_output(["tesseract", "--list-langs"], timeout=10, text=True)
    return [s for s in output.splitlines()[1:] if s not in ("osd", "equ")]


def recognize(png, languages):
    available = packs()
    languages = languages.strip() or ("eng" if "eng" in available else next(iter(available), ""))
    if not languages or not set(languages.split("+")) <= set(available):
        raise ValueError("Choose installed Tesseract languages, e.g. fra+lat. Installed: "
                         + ", ".join(available))
    # A tight crop or a single line may be missed by page layout detection.
    text, unsure = read_layout(png, languages, "3")
    if not text:
        text, unsure = read_layout(png, languages, "6")
    language, script = identify(text)
    warning = "Check readings of " + ", ".join(dict.fromkeys(unsure))[:400] if unsure else ""
    if not text:
        warning = "No words found. Try another language, Vision, or enter text manually."
    return dict(text=text, language=language, script=script, uncertain=warning)


def read_layout(png, languages, layout):
    run = subprocess.run(["tesseract", "stdin", "stdout", "-l", languages, "--psm", layout, "tsv"],
                         input=png, capture_output=True, timeout=120)
    if run.returncode:
        raise ValueError(run.stderr.decode(errors="replace")[-500:])
    groups = defaultdict(lambda: defaultdict(list))
    unsure = []
    for row in run.stdout.decode("utf-8").splitlines()[1:]:
        fields = row.split("\t", 11)
        if len(fields) < 12 or fields[0] != "5" or not fields[11].strip():
            continue
        groups[tuple(fields[1:4])][fields[4]].append(fields[11])
        if float(fields[10]) < 65:
            unsure.append(fields[11])
    text = "\n\n".join("\n".join(" ".join(words) for words in lines.values())
                       for lines in groups.values())
    return text, unsure
