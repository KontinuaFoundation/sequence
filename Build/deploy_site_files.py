"""Overlay generated site files and remove explicitly retired chapter PDFs."""

import os
from pathlib import Path
import re
import shutil
import sys


SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def stage(source, destination, removed):
    source, destination = Path(source), Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    for chapter in removed:
        if not SAFE_ID.fullmatch(chapter):
            raise ValueError(f"Unsafe chapter ID: {chapter!r}")
        pdf = destination / f"{chapter}.pdf"
        pdf.unlink(missing_ok=True)
        print(f"Removed {pdf}")
    for item in source.iterdir():
        if not item.is_file():
            raise ValueError(f"Unexpected deployment entry: {item}")
        shutil.copy2(item, destination / item.name)
        print(f"Staged {item.name}")


if __name__ == "__main__":
    stage(sys.argv[1], sys.argv[2], os.environ.get("REMOVED_CHAPTERS", "").splitlines())
