"""Restore relative library symlinks in an already verified PG fixture."""
import json
import os
from pathlib import Path
import sys


def hydrate(package: Path) -> None:
    native = (package / "native").resolve(strict=True)
    lib = native / "lib"
    for entry in json.loads((native / "pg-symlinks.json").read_text()):
        source, target = (package / entry[key] for key in ("source", "target"))
        if source.parent != lib or target.parent != lib or not source.resolve(strict=True).is_relative_to(lib):
            raise ValueError("unexpected PostgreSQL fixture link path")
        link = os.path.relpath(source, target.parent)
        if target.is_symlink() and os.readlink(target) == link:
            continue
        target.symlink_to(link)


if __name__ == "__main__":
    hydrate(Path(sys.argv[1]).resolve(strict=True))
