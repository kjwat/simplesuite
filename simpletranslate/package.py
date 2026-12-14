"""Build one executable zipapp with all application modules and no vendored libraries."""
import os
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED


def build(target):
    temporary = target.with_suffix(".tmp")
    with temporary.open("wb") as stream:
        stream.write(b"#!/usr/bin/python3\n")
        with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
            for path in sorted(Path(__file__).parent.glob("*.py")):
                if path.name != "package.py":
                    compile(path.read_bytes(), path.name, "exec")
                    archive.write(path, "simpletranslate/" + path.name)
            archive.writestr("__main__.py", "from simpletranslate.__main__ import main\n"
                                            "raise SystemExit(main())\n")
    temporary.chmod(0o755)
    os.replace(temporary, target)


if __name__ == "__main__":
    build(Path(sys.argv[1]))
