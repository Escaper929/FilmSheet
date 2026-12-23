# -*- coding: utf-8 -*-
"""Verify a PACKAGED build can resolve and open every bundled pack image.

The frozen app looks for its artwork under ``<sys._MEIPASS>/assets/pack-images``.
In a PyInstaller build ``processor.pack_library`` lives inside the PYZ, so its
``__file__`` is ``<sys._MEIPASS>/processor/pack_library.py`` and the resource
directory resolves to ``<_MEIPASS>/assets/pack-images``.  This script loads the
same source with that ``__file__`` so the exact shipping resolution logic runs
against the packaged tree — catching "the gallery opens but every card is
blank" before it reaches a release.

    python tools/check_packaged_packs.py [path-to-_internal]
"""
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402


def check(internal: Path) -> bool:
    resource_dir = internal / "assets" / "pack-images"
    fake_module = internal / "processor" / "pack_library.py"

    print("packaged root :", internal, "exists =", internal.exists())
    print("resource dir  :", resource_dir, "exists =", resource_dir.exists())
    catalog = resource_dir / "catalog.json"
    photos = sorted((resource_dir / "photos").glob("*.jpg"))
    print("catalog.json  :", catalog.exists(), "| photos jpg:", len(photos))

    # Load the shipping module with the frozen-style __file__.
    src = (ROOT / "processor" / "pack_library.py").read_text(encoding="utf-8")
    code = compile(src, str(fake_module), "exec")
    mod = types.ModuleType("frozen_pack_library")
    mod.__file__ = str(fake_module)
    exec(code, mod.__dict__)
    print("module _RESOURCE_DIR:", mod._RESOURCE_DIR)
    if mod._RESOURCE_DIR != resource_dir:
        print("!! resource dir mismatch")
        return False

    packs = mod.film_packs()
    print("catalog entries kept:", len(packs))
    if len(packs) != 56:
        print("!! expected 56 entries, got", len(packs))
        return False

    bad = []
    for entry in packs:
        path = mod.pack_image(entry["id"])
        if path is None or not Path(path).is_file():
            bad.append((entry["id"], "missing"))
            continue
        try:
            with Image.open(path) as im:
                im.verify()
        except Exception as exc:  # noqa: BLE001 - report anything that breaks decoding
            bad.append((entry["id"], repr(exc)))
    print("resolved+opened OK:", len(packs) - len(bad), "| broken:", bad[:5])

    served = sum(1 for e in packs if mod.read_pack_bytes(e["id"]))
    print("read_pack_bytes OK:", served, "/", len(packs))

    names = {e["id"]: mod.pack_film_name(e["id"]) for e in packs}
    empty = [k for k, v in names.items() if not v]
    print("empty film names:", len(empty))

    ok = not bad and served == len(packs) and not empty
    print("\nRESULT:", "PASS" if ok else "FAIL")
    return ok


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / "FilmSheet" / "_internal"
    raise SystemExit(0 if check(target) else 1)
