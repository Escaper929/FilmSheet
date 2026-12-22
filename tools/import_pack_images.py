# -*- coding: utf-8 -*-
"""Refresh a user-supplied packaging archive using an existing catalog.

The ordinary running app does not import files. This is an explicit build step.
"""
from argparse import ArgumentParser
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import shutil
from zipfile import ZipFile

from PIL import Image


def main():
    root = Path(__file__).resolve().parent.parent
    target = root / "assets" / "pack-images"
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=target / "胶卷铭牌EINKY.zip")
    parser.add_argument("--catalog", type=Path, default=target / "catalog.json")
    args = parser.parse_args()
    manifest = json.loads(args.catalog.read_text(encoding="utf-8"))
    entries = manifest["packs"]
    source_files = [e["source_file"] for e in entries]
    if len(set(source_files)) != len(source_files):
        raise ValueError("Catalog includes duplicate zip entry names")
    photos = target / "photos"
    photos.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.source) as archive:
        for item in entries:
            member = f"{item['source']}/{item['source_file']}"
            raw = archive.read(member)
            with Image.open(BytesIO(raw)) as image:
                if not (image.format == "JPEG" and image.width == image.height):
                    raise ValueError(f"Expected square JPEG: {member}")
                if image.getexif().get(274, 1) != 1:
                    raise ValueError(f"Rotated scan needs review before import: {member}")
                item.update(width=image.width, height=image.height)
            (photos / item["file"]).write_bytes(raw)
            item.update(bytes=len(raw), sha256=sha256(raw).hexdigest())
    if args.source != target / "胶卷铭牌EINKY.zip":
        shutil.copyfile(args.source, target / "胶卷铭牌EINKY.zip")
    args.catalog.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(entries)} archive originals imported into {target}")


if __name__ == "__main__":
    main()
