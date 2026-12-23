# -*- coding: utf-8 -*-
"""Installed packaging artwork, shared by desktop, API and renderers.

Only the user-supplied originals that ship inside ``assets/pack-images/photos``
are served. No network, no sandbox path, and no user-supplied server-side file
path is accepted here.
"""
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re


_ROOT = Path(__file__).resolve().parent.parent
_RESOURCE_DIR = _ROOT / "assets" / "pack-images"
_PACK_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


@lru_cache(maxsize=1)
def _entries():
    try:
        data = json.loads((_RESOURCE_DIR / "catalog.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    packs = []
    for item in data.get("packs", []):
        try:
            pack_id, filename = item["id"], item["file"]
            brand, model = item["brand"], item["model"]
            w, h = item["width"], item["height"]
            size = item["bytes"]
            if (not all(isinstance(v, str) and v for v in (pack_id, filename, brand, model))
                    or not _PACK_ID.fullmatch(pack_id)
                    or filename != pack_id + ".jpg"
                    or item["format"] != "JPEG" or type(w) is not int or type(h) is not int
                    or w < 1 or w != h or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
                    or type(size) is not int or size < 1
                    or not _photo_matches(filename, size)):
                continue
        except (KeyError, TypeError, AttributeError):
            continue
        else:
            packs.append(item)
    return tuple(packs)


def _photo_matches(filename: str, size: int) -> bool:
    """原图必须真的在 photos/ 里，且字节数与 catalog 记录一致。

    过去这里比的是 ``胶卷铭牌EINKY.zip`` 的成员表 —— 于是每个安装包都得再
    塞一份 33 MB 的归档，而 photos/ 里的原图与归档成员逐字节相同（catalog
    里的 sha256 就是按归档内容算的）。现在只校验真正会被读到的那一份。
    """
    try:
        return (_RESOURCE_DIR / "photos" / filename).stat().st_size == size
    except OSError:
        return False


def film_packs():
    """The installed artwork catalogue, in the user's original archive order."""
    return _entries()


def pack_artwork(pack_id: str):
    """Resolve a bundled ID to its entry and original file; reject paths."""
    if not isinstance(pack_id, str) or not _PACK_ID.fullmatch(pack_id):
        return None
    for entry in _entries():
        if entry["id"] == pack_id:
            path = _RESOURCE_DIR / "photos" / entry["file"]
            if path.is_file():
                return entry, path
    return None


def pack_image(pack_id: str):
    found = pack_artwork(pack_id)
    return found[1] if found else None


# 同一款胶卷可能有多个包装版本（复古 / 旧包装 / 新一代 / 双联版）。
# 这些词只说明包装，不属于胶卷型号，自动填入拍摄信息时要丢掉。
_PACKAGING_WORDS = ("复古包装", "旧包装", "新一代", "双联版")


def pack_film_name(pack_id: str) -> str:
    """可供拍摄信息「胶卷」栏自动填入的胶卷名（品牌 + 型号）。

    例：25-kodak → "KODAK Portra 400"；16-kodak（复古包装）→ "KODAK Ektachrome E100"。
    未收录或非法 ID 返回空串。包装图本身与 catalog 不受影响。
    """
    if not isinstance(pack_id, str) or not _PACK_ID.fullmatch(pack_id):
        return ""
    for entry in _entries():
        if entry["id"] != pack_id:
            continue
        brand, model = entry["brand"], entry["model"]
        name = f"{brand} {model}"
        # 型号自带品牌前缀（如 LUCKY + "Lucky Color 200"）时不要重复写两遍；
        # 只在整个词匹配时合并，避免把 AgfaPhoto 切成 Photo。
        if model.casefold().startswith(brand.casefold()):
            rest = model[len(brand):]
            if not rest or rest[0] in " -/":
                name = f"{brand}{rest}"
        for word in _PACKAGING_WORDS:
            name = name.replace(word, " ")
        return re.sub(r"\s+", " ", name).strip()
    return ""


def read_pack_bytes(pack_id: str):
    """Original JPG bytes for a built-in or None; never open arbitrary paths."""
    found = pack_artwork(pack_id)
    if found is None:
        return None
    entry, path = found
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    expected = entry.get("sha256")
    if isinstance(expected, str) and sha256(raw).hexdigest() != expected:
        return None
    return raw


def selected_pack_image(config: dict):
    """The active built-in file. Blank preset keeps the original custom path."""
    preset = config.get("pack_preset")
    if preset:
        return pack_image(preset)
    return config.get("pack_image")
