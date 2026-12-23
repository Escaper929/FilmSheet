# -*- coding: utf-8 -*-
"""Tests for FilmSheet core rendering logic.

Tests pure functions and rendering pipelines without requiring
GUI, network, or actual image files.
"""

import io
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

# Ensure project root is on path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image

from processor.edge_text import generate_edge_text
from processor.pack_library import (film_packs, pack_artwork, pack_film_name, pack_image,
                                    read_pack_bytes, selected_pack_image)
from processor.filename_utils import generate_output_filename
from processor.image_pipeline import (
    process_135_image,
    process_120_image,
    cover_resize_crop,
    _crop_to_135_ratio,
)
from processor.config_schema import (
    validate_config,
    sanitize_config,
    default_sub_format,
    FIELD_DEFS,
    SUB_FORMATS_135,
    SUB_FORMATS_120,
    SUB_FORMATS_BY_FORMAT,
    DEFAULT_SUB_FORMAT_BY_FORMAT,
    RENDER_STYLES,
    FILM_FORMATS,
    THUMB_WIDTH_MIN,
    THUMB_WIDTH_MAX,
)
from utils.helpers import STYLE_COLORS, FILM_FORMAT_RATIOS, LABEL_MAP, INFO_LAYOUT, NO_COLON_FIELDS
from ui.pack_library import pack_matches


class _ImmediateFuture:
    """Minimal Future substitute used to control completion order in tests."""

    def __init__(self, result, index):
        self._result = result
        self.index = index

    def result(self):
        return self._result


class _ImmediateExecutor:
    """Executor substitute that eagerly runs submitted work."""

    def __init__(self, *args, **kwargs):
        self._index = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def shutdown(self, wait=True, cancel_futures=False):
        pass

    def submit(self, fn, *args, **kwargs):
        future = _ImmediateFuture(fn(*args, **kwargs), self._index)
        self._index += 1
        return future


# ====================================================================
# Supplied square artwork
# ====================================================================

class TestPackLibrary(unittest.TestCase):
    def test_all_supplied_originals_are_square_and_identical_to_the_archive(self):
        from hashlib import sha256
        from zipfile import ZipFile
        from processor.pack_library import _RESOURCE_DIR
        packs = film_packs()
        self.assertEqual(len(packs), 56)
        self.assertEqual(len({item["id"] for item in packs}), 56)
        self.assertEqual(len({item["sha256"] for item in packs}), 56)
        with ZipFile(_RESOURCE_DIR / "胶卷铭牌EINKY.zip") as archive:
            members = [item for item in archive.namelist() if item.lower().endswith(".jpg")]
            self.assertEqual(len(members), 56)
            for index, (member, item) in enumerate(zip(members, packs), 1):
                with self.subTest(item=item["id"]):
                    _, path = pack_artwork(item["id"])
                    raw = archive.read(member)
                    self.assertEqual(path.name, item["file"])
                    self.assertEqual(member, item["source"] + "/" + item["source_file"])
                    self.assertEqual(item["source_row"], index)
                    self.assertEqual(path.read_bytes(), raw)
                    self.assertEqual(read_pack_bytes(item["id"]), raw)
                    self.assertEqual(sha256(raw).hexdigest(), item["sha256"])
                    self.assertEqual(len(raw), item["bytes"])
                    with Image.open(path) as image:
                        self.assertEqual(image.format, "JPEG")
                        self.assertEqual(image.width, image.height)
                        self.assertEqual((image.width, image.height), (item["width"], item["height"]))
                        self.assertEqual(image.getexif().get(274, 1), 1)
        self.assertEqual([item["id"] for item in packs[:3]], ["01-agfa", "02-fomapan", "03-fomapan"])
        self.assertEqual(next(item for item in packs if item["id"] == "42-lucky")["source_file"], "乐凯SHD400二代.jpg")

    def test_only_the_bundled_id_resolves(self):
        self.assertEqual(pack_image("../README"), None)
        self.assertEqual(pack_image(str(pack_artwork(film_packs()[0]["id"])[1])), None)
        self.assertEqual(pack_image("https://example.com/pack.png"), None)
        self.assertEqual(pack_image(""), None)
        self.assertIsNone(read_pack_bytes("../../Downloads/胶卷铭牌EINKY.zip"))

    def test_preset_and_legacy_custom_path_are_independent(self):
        item = film_packs()[0]
        custom = "/用户/图片/custom.jpg"
        self.assertEqual(selected_pack_image({"pack_preset": item["id"], "pack_image": custom}),
                         pack_artwork(item["id"])[1])
        self.assertEqual(selected_pack_image({"pack_preset": "", "pack_image": custom}), custom)
        self.assertEqual(selected_pack_image({"pack_image": custom}), custom)
        self.assertEqual(selected_pack_image({"pack_preset": "not-bundled", "pack_image": custom}), None)
        self.assertFalse(sanitize_config({"pack_image": custom})["pack_preset"])
        for invalid in ("../path", "https://example.com", 123):
            with self.subTest(invalid=invalid):
                ok, _ = validate_config({"pack_preset": invalid})
                self.assertFalse(ok)

    def test_catalogue_search_uses_all_brand_and_model_tokens(self):
        gold = next(p for p in film_packs() if p["source_file"] == "KODAK Glod200.jpg")
        self.assertTrue(pack_matches(gold, "KODAK 200"))
        self.assertTrue(pack_matches(gold, "柯达 gold"))
        self.assertTrue(pack_matches(gold, "Glod200"))
        self.assertFalse(pack_matches(gold, "velvia"))
        self.assertFalse(pack_matches(gold, "kodak velvia"))
        fuji = [item for item in film_packs() if item["source_file"] == "富士C200旧版.jpg"]
        self.assertEqual(len(fuji), 1)
        self.assertTrue(pack_matches(fuji[0], "旧包装 C200"))
        self.assertFalse(pack_matches(fuji[0], "SHD 400"))

    def test_film_name_for_shooting_info_drops_packaging_edition_words(self):
        self.assertEqual(pack_film_name("25-kodak"), "KODAK Portra 400")
        self.assertEqual(pack_film_name("16-kodak"), "KODAK Ektachrome E100")
        self.assertEqual(pack_film_name("20-kodak"), "KODAK Ektar 100")
        self.assertEqual(pack_film_name("21-kodak"), "KODAK Gold")
        self.assertEqual(pack_film_name("42-lucky"), "LUCKY SHD 400")
        self.assertEqual(pack_film_name("49-fujifilm"), "FUJIFILM C200")
        self.assertEqual(pack_film_name("52-fujifilm"), "FUJIFILM Provia 100F / RDP III")
        self.assertEqual(pack_film_name("40-lucky"), "LUCKY Color 200")
        self.assertEqual(pack_film_name("01-agfa"), "AGFA AgfaPhoto 400")
        self.assertEqual(pack_film_name("08-ilford"), "ILFORD HP5 Plus")
        self.assertEqual(pack_film_name("not-bundled"), "")
        self.assertEqual(pack_film_name("../25-kodak"), "")
        # Every packaged stock yields a non-empty name with no leftover packaging word.
        for item in film_packs():
            name = pack_film_name(item["id"])
            self.assertTrue(name, item["id"])
            for word in ("复古包装", "旧包装", "新一代", "双联版"):
                self.assertNotIn(word, name, item["id"])

    def test_packaging_configs_ship_the_original_photos(self):
        """打包必须带上 assets/pack-images/photos/。

        漏打这层目录时，打包出来的程序能打开图库但每张卡片都是空白：
        渲染器与缩略图都从 photos/ 读原图，catalog.json 顶不上。
        （v1.36 的 Windows 包就是这样坏的。）
        """
        root = pathlib.Path(__file__).resolve().parent.parent
        for name in ("main.spec", "Dockerfile", "setup.py"):
            with self.subTest(config=name):
                text = (root / name).read_text(encoding="utf-8")
                self.assertIn("photos", text,
                              f"{name} 没有引用 assets/pack-images/photos，打包后会丢原图")
        self.assertTrue((root / "assets" / "pack-images" / "photos").is_dir())
        self.assertEqual(len(list((root / "assets" / "pack-images" / "photos").glob("*.jpg"))), 56)

    def test_packaging_configs_do_not_ship_the_duplicate_archive(self):
        """胶卷铭牌EINKY.zip 与 photos/ 逐字节相同，不该再随包分发。

        它是 import_pack_images.py 的来源档案，留在仓库里即可；每多打一份
        就在每个安装包里白背 33 MB（Windows 包因此从 24 MB 涨到 90 MB）。
        """
        root = pathlib.Path(__file__).resolve().parent.parent
        for name in ("main.spec", "Dockerfile", "setup.py"):
            with self.subTest(config=name):
                text = (root / name).read_text(encoding="utf-8")
                for line in text.splitlines():
                    if "EINKY" in line and not line.lstrip().startswith("#"):
                        self.fail(f"{name} 仍会打包胶卷铭牌EINKY.zip：{line.strip()}")

    def test_runtime_works_without_the_source_archive(self):
        """运行时只依赖 photos/：没有 zip 的资源树也必须照样出图。

        这正是安装包里的形态（zip 不再分发），也是 v1.37 之前打包版图库
        全空白的根因所在 —— catalog 校验当时依赖 zip 的成员表。
        """
        import shutil
        from processor import pack_library as pl

        root = pathlib.Path(__file__).resolve().parent.parent
        source = root / "assets" / "pack-images"
        with tempfile.TemporaryDirectory() as tmp:
            slim = pathlib.Path(tmp) / "pack-images"
            slim.mkdir()
            shutil.copyfile(source / "catalog.json", slim / "catalog.json")
            shutil.copytree(source / "photos", slim / "photos")
            self.assertFalse((slim / "胶卷铭牌EINKY.zip").exists())

            with mock.patch.object(pl, "_RESOURCE_DIR", slim):
                pl._entries.cache_clear()
                try:
                    packs = pl.film_packs()
                    self.assertEqual(len(packs), 56)
                    self.assertIsNotNone(pl.pack_image(packs[0]["id"]))
                    self.assertEqual(pl.read_pack_bytes(packs[0]["id"]),
                                     (slim / "photos" / packs[0]["file"]).read_bytes())
                finally:
                    pl._entries.cache_clear()

    def test_catalog_entries_require_the_photo_to_match_the_recorded_size(self):
        """catalog 记的字节数与原图对不上时，该条目必须被剔除。"""
        from processor import pack_library as pl
        item = film_packs()[0]
        photo = pathlib.Path(pack_artwork(item["id"])[1])
        real = photo.stat().st_size
        try:
            with mock.patch.object(pl, "_RESOURCE_DIR", photo.parent.parent):
                with mock.patch.object(pl, "_photo_matches",
                                       return_value=False):
                    pl._entries.cache_clear()
                    self.assertEqual(pl.film_packs(), ())
                pl._entries.cache_clear()
                self.assertEqual(len(pl.film_packs()), 56)
        finally:
            pl._entries.cache_clear()
        self.assertEqual(real, item["bytes"])

# ====================================================================
# Edge text tests
# ====================================================================

class TestEdgeText(unittest.TestCase):
    """Test pure edge text generation."""

    def test_koda_portra_mapping(self):
        result = generate_edge_text("柯达 Portra 400", "")
        self.assertEqual(result["brand"], "KODAK")
        self.assertEqual(result["film_type"], "Portra 400")
        self.assertFalse(result["custom"])

    def test_fujifilm_superia_mapping(self):
        result = generate_edge_text("富士 Superia 400", "")
        self.assertEqual(result["brand"], "FUJIFILM")
        self.assertEqual(result["film_type"], "Superia 400")

    def test_cinema_vision3(self):
        result = generate_edge_text("柯达 Vision3 500T", "")
        self.assertEqual(result["brand"], "EASTMAN")
        # Brand prefix should be stripped
        self.assertNotIn("Vision3", result["brand"])

    def test_cinema_5207(self):
        result = generate_edge_text("5207", "")
        self.assertEqual(result["brand"], "EASTMAN")

    def test_custom_edge_text(self):
        result = generate_edge_text("", "My Custom Text")
        self.assertTrue(result["custom"])
        self.assertEqual(result["brand"], "My Custom Text")
        self.assertEqual(result["film_type"], "")

    def test_empty_input(self):
        result = generate_edge_text("", "")
        self.assertEqual(result["brand"], "")
        self.assertFalse(result["custom"])

    def test_ilford_black_white(self):
        result = generate_edge_text("伊尔福 Tri-X 400", "")
        self.assertEqual(result["brand"], "ILFORD")
        self.assertEqual(result["film_type"], "Tri-X 400")

    def test_consistent_lot_code(self):
        """Lot code should be deterministic for same brand+film."""
        r1 = generate_edge_text("柯达 Portra 400", "")
        r2 = generate_edge_text("柯达 Portra 400", "")
        self.assertEqual(r1["lot_code"], r2["lot_code"])


# ====================================================================
# Filename utils tests
# ====================================================================

class TestFilenameUtils(unittest.TestCase):

    def test_default_generates_from_info(self):
        result = generate_output_filename(
            "filmsheet_output.jpg",
            info_roll="卷1",
            info_camera="RZ67",
            info_film="Portra 400",
            info_shoot_date="2024-01-15",
        )
        self.assertIn("卷1", result)
        self.assertIn("RZ67", result)
        self.assertIn("Portra 400", result)

    def test_custom_filename_unchanged(self):
        result = generate_output_filename("my_custom_output.jpg")
        self.assertEqual(result, "my_custom_output.jpg")

    def test_special_chars_sanitized(self):
        result = generate_output_filename(
            "filmsheet_output.jpg",
            info_roll="卷/1",
            info_film="Portra 400",
        )
        # The slash in "卷/1" should be sanitized to underscore
        self.assertNotIn("卷/", result)

    def test_no_info_returns_original(self):
        result = generate_output_filename("filmsheet_output.jpg")
        self.assertEqual(result, "filmsheet_output.jpg")


# ====================================================================
# Image pipeline tests
# ====================================================================

class TestImagePipeline(unittest.TestCase):

    def _make_test_image(self, width, height, color=(255, 0, 0)):
        """Create a small solid-color test image."""
        img = Image.new("RGB", (width, height), color)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        return buf

    def test_cover_resize_crop_square(self):
        img = Image.new("RGB", (100, 200), (255, 0, 0))
        result = cover_resize_crop(img, 100, 100)
        self.assertEqual(result.size, (100, 100))

    def test_cover_resize_crop_landscape(self):
        img = Image.new("RGB", (200, 100), (0, 255, 0))
        result = cover_resize_crop(img, 100, 50)
        self.assertEqual(result.size, (100, 50))

    def test_cover_resize_crop_preserves_aspect(self):
        """Cover mode should fill target, possibly cropping edges."""
        img = Image.new("RGB", (100, 100), (0, 0, 255))
        result = cover_resize_crop(img, 200, 100)
        self.assertEqual(result.size, (200, 100))

    def test_crop_to_135_ratio_wide(self):
        """Wide image should be cropped to 3:2."""
        img = Image.new("RGB", (300, 200), (255, 255, 0))
        result = _crop_to_135_ratio(img)
        # 300x200 → target ratio 1.5 → 300/200=1.5, already correct
        self.assertEqual(result.size, (300, 200))

    def test_crop_to_135_ratio_tall(self):
        """Tall image should be cropped to 3:2."""
        img = Image.new("RGB", (200, 300), (0, 255, 255))
        result = _crop_to_135_ratio(img)
        w, h = result.size
        self.assertAlmostEqual(w / h, 1.5, places=1)

    def test_process_135_image_positive(self):
        buf = self._make_test_image(360, 240)
        result = process_135_image(io.BytesIO(buf.getvalue()), 360, "positive", True)
        self.assertIsNotNone(result)
        self.assertEqual(result.size, (360, 240))

    def test_process_135_image_negative(self):
        buf = self._make_test_image(360, 240, color=(0, 0, 0))
        result = process_135_image(io.BytesIO(buf.getvalue()), 360, "negative", True)
        self.assertIsNotNone(result)
        # Inverted black should be white
        pixel = result.getpixel((0, 0))
        self.assertEqual(pixel, (255, 255, 255))

    def test_process_135_rotate_portrait(self):
        """Portrait image should be rotated when force_landscape=True."""
        buf = self._make_test_image(240, 360, color=(255, 128, 0))
        result = process_135_image(io.BytesIO(buf.getvalue()), 360, "positive", True)
        self.assertIsNotNone(result)
        w, h = result.size
        self.assertGreaterEqual(w, h)

    def test_process_120_image_66(self):
        buf = self._make_test_image(560, 560)
        result = process_120_image(io.BytesIO(buf.getvalue()), 1.0, 560, "positive", True)
        self.assertIsNotNone(result)
        self.assertEqual(result.size, (560, 560))

    def test_process_120_image_645(self):
        """645 ratio is 1.25:1."""
        buf = self._make_test_image(500, 400)
        result = process_120_image(io.BytesIO(buf.getvalue()), "645", 500, "positive", True)
        self.assertIsNotNone(result)

    def test_process_image_accepts_a_pil_image(self):
        source = Image.new("RGB", (360, 240), (12, 34, 56))
        result = process_135_image(source, 180, "positive", True)
        self.assertEqual(result.size, (180, 120))

    def test_undecodable_135_file_returns_none(self):
        """回归：坏文件/隐藏文件曾抛 NameError 而不是返回 None。

        except 元组里引用了未导入的 UnidentifiedImageError，Python 在求值
        except 子句时先抛 NameError，整个批量渲染就崩在这里。
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "._DSC0001.JPG")   # AppleDouble 同名残留
            with open(path, "wb") as f:
                f.write(b"\x00\x05\x16\x07not-an-image")
            self.assertIsNone(process_135_image(path, 180, "positive", True))

    def test_undecodable_120_file_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "broken.jpg")
            with open(path, "wb") as f:
                f.write(b"PK\x03\x04 definitely not a jpeg")
            self.assertIsNone(process_120_image(path, "66", 180, "positive", True))


class TestImageFileFilter(unittest.TestCase):
    """文件夹里的隐藏文件不该进入渲染队列。"""

    def test_accepts_regular_images(self):
        from utils.helpers import is_image_file
        for name in ("DSC0001.JPG", "dsc0002.jpeg", "scan.tiff", "x.png", "y.BMP"):
            self.assertTrue(is_image_file(name), name)

    def test_rejects_apple_double_sidecars(self):
        """macOS 在 NAS/SMB/exFAT 上会写 ._ 开头的资源叉副本，后缀仍是 .JPG。"""
        from utils.helpers import is_image_file
        self.assertFalse(is_image_file("._DSC0001.JPG"))
        self.assertFalse(is_image_file("._DSC0002.jpg"))
        self.assertFalse(is_image_file(".hidden.jpg"))

    def test_rejects_system_junk_and_other_types(self):
        from utils.helpers import is_image_file
        for name in (".DS_Store", "Thumbs.db", "desktop.ini", "notes.txt", ""):
            self.assertFalse(is_image_file(name), name)

    def test_resolve_image_list_skips_hidden_files(self):
        """预览与出图共用这条路径：隐藏文件混进来会让「张数」对不上。"""
        from processor.film_processor import FilmProcessor
        from PIL import Image as _Image

        with tempfile.TemporaryDirectory() as tmp:
            _Image.new("RGB", (360, 240)).save(os.path.join(tmp, "A.JPG"))
            _Image.new("RGB", (360, 240)).save(os.path.join(tmp, "B.jpg"))
            with open(os.path.join(tmp, "._A.JPG"), "wb") as f:
                f.write(b"\x00\x05\x16\x07junk")
            with open(os.path.join(tmp, ".DS_Store"), "wb") as f:
                f.write(b"\x00\x00\x00\x01")

            proc = FilmProcessor({"input_folder": tmp, "film_format": "135"})
            files, err = proc._resolve_image_list()
            self.assertIsNone(err)
            self.assertEqual([os.path.basename(p) for p in files], ["A.JPG", "B.jpg"])


# ====================================================================
# Parallel processing order tests
# ====================================================================

class TestParallelProcessingOrder(unittest.TestCase):

    @mock.patch("processor.film_processor._process_135_image", side_effect=lambda path, *_: path)
    @mock.patch("processor.film_processor.as_completed", side_effect=lambda futures: sorted(futures, key=lambda future: future.index, reverse=True))
    @mock.patch("processor.film_processor.ThreadPoolExecutor", _ImmediateExecutor)
    def test_135_images_keep_input_order_when_futures_finish_out_of_order(self, _completed, _process):
        from processor.film_processor import FilmProcessor

        files = ["frame-01.jpg", "frame-02.jpg", "frame-03.jpg"]
        processor = FilmProcessor({})
        config = {
            "thumb_width": 400,
            "processing_mode": "positive",
            "force_landscape": True,
            "sub_format": "标准 36×24",
        }

        result = processor._process_images(files, False, len(files), config, lambda _: None, lambda *_: None)

        self.assertEqual(result, files)

    @mock.patch("processor.film_processor._process_120_image", side_effect=lambda _path, sub_format, *_: sub_format)
    @mock.patch("processor.film_processor.as_completed", side_effect=lambda futures: list(futures))
    @mock.patch("processor.film_processor.ThreadPoolExecutor", _ImmediateExecutor)
    def test_120_preview_uses_the_selected_sub_format(self, _completed, _process):
        from processor.film_processor import FilmProcessor

        processor = FilmProcessor({"film_format": "120", "sub_format": "67"})
        processor._resolve_image_list = mock.Mock(return_value=(["frame-01.jpg"], None))
        processor._render_preview_120 = mock.Mock(side_effect=lambda images: images)

        image, error = processor.render_preview()

        self.assertIsNone(error)
        self.assertEqual(image, ["67"])


# ====================================================================
# Config schema tests
# ====================================================================

class TestConfigSchema(unittest.TestCase):

    def test_validate_valid_config(self):
        config = {
            "film_format": "135",
            "sub_format": "标准 36×24",
            "thumb_width": 400,
            "columns": 6,
            "render_style": "lightbox",
            "processing_mode": "positive",
            "output_format": "JPG",
            "quality": 95,
        }
        valid, errors = validate_config(config)
        self.assertTrue(valid)
        self.assertEqual(errors, [])

    def test_validate_out_of_range_thumb_width(self):
        # thumb_width is bounded again (see TestThumbWidthRange): the ceiling is
        # a memory limit, since the 4x supersampled canvas grows with its square.
        config = {"thumb_width": 100}
        valid, errors = validate_config(config)
        self.assertFalse(valid)
        self.assertTrue(any("thumb_width" in e for e in errors), errors)

    def test_validate_invalid_render_style(self):
        config = {"render_style": "invalid_style"}
        valid, errors = validate_config(config)
        self.assertFalse(valid)

    def test_sanitize_applies_defaults(self):
        config = {"film_format": "135"}
        result = sanitize_config(config)
        self.assertEqual(result["thumb_width"], 400)
        self.assertEqual(result["columns"], 6)
        self.assertEqual(result["render_style"], "lightbox")

    def test_sub_formats_135(self):
        self.assertEqual(SUB_FORMATS_135, ["标准 36×24", "半格 18×24", "方形 24×24", "XPan 65×24"])

    def test_sub_formats_120(self):
        self.assertEqual(SUB_FORMATS_120, ["645", "66", "67", "68", "69", "612", "617", "624"])

    def test_film_formats(self):
        self.assertEqual(FILM_FORMATS, ["135", "120"])

    def test_render_styles(self):
        self.assertEqual(RENDER_STYLES, ["lightbox", "contact_sheet"])


class TestSubFormatValidation(unittest.TestCase):
    """sub_format is a cross-field constraint: legal values depend on film_format."""

    def test_each_declared_sub_format_validates_for_its_format(self):
        for film_format, allowed in SUB_FORMATS_BY_FORMAT.items():
            for sub_format in allowed:
                with self.subTest(film_format=film_format, sub_format=sub_format):
                    valid, errors = validate_config(
                        {"film_format": film_format, "sub_format": sub_format}
                    )
                    self.assertTrue(valid, errors)

    def test_unknown_sub_format_is_rejected(self):
        valid, errors = validate_config({"film_format": "120", "sub_format": "nope"})
        self.assertFalse(valid)
        self.assertTrue(any("sub_format" in e for e in errors))

    def test_135_sub_format_rejected_for_120(self):
        """Cross-contamination is the exact failure this check exists to stop."""
        valid, errors = validate_config({"film_format": "120", "sub_format": "标准 36×24"})
        self.assertFalse(valid)
        self.assertTrue(any("sub_format" in e for e in errors))

    def test_120_sub_format_rejected_for_135(self):
        valid, errors = validate_config({"film_format": "135", "sub_format": "645"})
        self.assertFalse(valid)
        self.assertTrue(any("sub_format" in e for e in errors))

    def test_blank_sub_format_is_allowed(self):
        """Empty means 'use the format default'; it must not be an error."""
        for film_format in FILM_FORMATS:
            with self.subTest(film_format=film_format):
                valid, errors = validate_config({"film_format": film_format, "sub_format": ""})
                self.assertTrue(valid, errors)

    def test_missing_sub_format_is_allowed(self):
        valid, errors = validate_config({"film_format": "120"})
        self.assertTrue(valid, errors)

    def test_unknown_film_format_does_not_double_report(self):
        """film_format is already invalid on its own; don't pile sub_format on too."""
        valid, errors = validate_config({"film_format": "999", "sub_format": "nope"})
        self.assertFalse(valid)
        self.assertFalse(any("sub_format" in e for e in errors))

    def test_default_sub_format_per_format(self):
        self.assertEqual(default_sub_format("135"), "标准 36×24")
        self.assertEqual(default_sub_format("120"), "66")

    def test_sanitize_fills_blank_sub_format_per_format(self):
        """Otherwise the blank reaches the renderer and it picks its own default."""
        self.assertEqual(
            sanitize_config({"film_format": "120", "sub_format": ""})["sub_format"], "66"
        )
        self.assertEqual(
            sanitize_config({"film_format": "135", "sub_format": ""})["sub_format"], "标准 36×24"
        )
        self.assertEqual(
            sanitize_config({"film_format": "120"})["sub_format"], "66"
        )

    def test_sanitize_keeps_explicit_sub_format(self):
        result = sanitize_config({"film_format": "120", "sub_format": "645"})
        self.assertEqual(result["sub_format"], "645")

    def test_default_map_covers_all_formats(self):
        self.assertEqual(set(DEFAULT_SUB_FORMAT_BY_FORMAT), set(FILM_FORMATS))
        for film_format, sub_format in DEFAULT_SUB_FORMAT_BY_FORMAT.items():
            with self.subTest(film_format=film_format):
                self.assertIn(sub_format, SUB_FORMATS_BY_FORMAT[film_format])


class TestThumbWidthRange(unittest.TestCase):
    """thumb_width bounds must be declared once and enforced by validate_config.

    The three frontends used to disagree (desktop 300-1600, API 300-1200,
    FIELD_DEFS unbounded), which let a config file hold a value the UI could not
    represent and let negative widths through validation.
    """

    def test_field_defs_uses_the_shared_bounds(self):
        self.assertEqual(
            FIELD_DEFS["thumb_width"]["range"], (THUMB_WIDTH_MIN, THUMB_WIDTH_MAX)
        )

    def test_field_defs_default_is_inside_the_range(self):
        default = FIELD_DEFS["thumb_width"]["default"]
        self.assertGreaterEqual(default, THUMB_WIDTH_MIN)
        self.assertLessEqual(default, THUMB_WIDTH_MAX)

    def test_bounds_are_sane(self):
        self.assertEqual(THUMB_WIDTH_MIN, 300)
        self.assertEqual(THUMB_WIDTH_MAX, 1200)

    def test_values_inside_the_range_are_accepted(self):
        for value in (THUMB_WIDTH_MIN, 400, 800, THUMB_WIDTH_MAX):
            with self.subTest(value=value):
                valid, errors = validate_config({"thumb_width": value})
                self.assertTrue(valid, errors)

    def test_values_outside_the_range_are_rejected(self):
        """Without this, a bad config silently renders at a wasteful size."""
        for value in (THUMB_WIDTH_MIN - 1, 0, -500, 99999, THUMB_WIDTH_MAX + 1):
            with self.subTest(value=value):
                valid, errors = validate_config({"thumb_width": value})
                self.assertFalse(valid, f"{value} should be rejected")
                self.assertTrue(any("thumb_width" in e for e in errors), errors)

    def test_bounds_are_ordered(self):
        self.assertLess(THUMB_WIDTH_MIN, THUMB_WIDTH_MAX)

    def test_api_form_bounds_match_the_shared_constants(self):
        """The API declares its own ge/le; they must not drift from the schema.

        Read as source text on purpose -- importing api.main pulls in FastAPI and
        the whole render stack, which this headless test module avoids.
        """
        api = pathlib.Path(__file__).resolve().parent.parent / "api" / "main.py"
        text = api.read_text(encoding="utf-8")
        self.assertIn("ge=THUMB_WIDTH_MIN", text)
        self.assertIn("le=THUMB_WIDTH_MAX", text)

    def test_desktop_spinbox_uses_the_shared_constants(self):
        """Same reasoning: assert on source text, not on Tk widget state."""
        ui = pathlib.Path(__file__).resolve().parent.parent / "ui" / "app.py"
        text = ui.read_text(encoding="utf-8")
        self.assertIn("from_=THUMB_WIDTH_MIN", text)
        self.assertIn("to=THUMB_WIDTH_MAX", text)
        # The old hardcoded literal must be gone, or the Spinbox drifts again.
        self.assertNotIn("from_=300, to=1600", text)

    def test_desktop_clamps_out_of_range_stored_value(self):
        """A config written by an older build (limit was 1600) must not brick
        the app: FilmProcessor.run() rejects it outright, so the desktop side has
        to clamp on load rather than let the user hit an opaque config error.
        """
        ui = pathlib.Path(__file__).resolve().parent.parent / "ui" / "app.py"
        text = ui.read_text(encoding="utf-8")
        self.assertIn("max(THUMB_WIDTH_MIN, min(THUMB_WIDTH_MAX", text)

    def test_clamp_produces_an_acceptable_value_for_any_input(self):
        """Mirror of the desktop clamp expression, over the nasty inputs."""
        default = FIELD_DEFS["thumb_width"]["default"]
        for stored in (None, 0, -500, 100, 299, 1600, 99999, 10**9):
            with self.subTest(stored=stored):
                value = stored or default
                if not (THUMB_WIDTH_MIN <= value <= THUMB_WIDTH_MAX):
                    value = max(THUMB_WIDTH_MIN, min(THUMB_WIDTH_MAX, value))
                valid, errors = validate_config({"thumb_width": value})
                self.assertTrue(valid, f"clamp({stored}) -> {value}: {errors}")


# ====================================================================
# Constants tests
# ====================================================================

class TestConstants(unittest.TestCase):

    def test_style_colors_exist(self):
        self.assertIn("lightbox", STYLE_COLORS)
        self.assertIn("contact_sheet", STYLE_COLORS)

    def test_film_format_ratios(self):
        self.assertEqual(FILM_FORMAT_RATIOS["135"], 1.5)
        self.assertEqual(FILM_FORMAT_RATIOS["66"], 1.0)
        # 645 ratio: 56/41.5 ≈ 1.35
        self.assertAlmostEqual(FILM_FORMAT_RATIOS["645"], 56/41.5, places=3)

    def test_label_map_complete(self):
        expected_keys = {"roll", "camera", "film", "shoot_date", "dev_date", "proc", "lab", "scanner"}
        self.assertEqual(set(LABEL_MAP.keys()), expected_keys)

    def test_info_layout_structure(self):
        self.assertEqual(len(INFO_LAYOUT), 3)
        for row in INFO_LAYOUT:
            for key in row:
                if key is not None:
                    self.assertIn(key, LABEL_MAP)

    def test_no_colon_fields(self):
        self.assertIn("roll", NO_COLON_FIELDS)


# ====================================================================
# Film engine tests
# ====================================================================

class TestFilmEngine(unittest.TestCase):

    def test_mm_to_px(self):
        from engine.film_engine import Strict135FilmEngine
        eng = Strict135FilmEngine(dpi=300)
        # 1 inch = 25.4mm, at 300dpi → 300px
        px = eng.mm_to_px(25.4)
        self.assertEqual(px, 300)

    def test_determine_perf_ks(self):
        from engine.film_engine import Strict135FilmEngine
        eng = Strict135FilmEngine()
        # Portra is not cinema → KS
        self.assertEqual(eng.determine_perf_type("Portra 400", "Auto"), "KS")

    def test_determine_perf_bh(self):
        from engine.film_engine import Strict135FilmEngine
        eng = Strict135FilmEngine()
        # Vision3 is cinema → BH
        self.assertEqual(eng.determine_perf_type("Vision3 500T", "Auto"), "BH")

    def test_determine_perf_manual_ks(self):
        from engine.film_engine import Strict135FilmEngine
        eng = Strict135FilmEngine()
        self.assertEqual(eng.determine_perf_type("", "KS (民用)"), "KS")

    def test_determine_perf_manual_bh(self):
        from engine.film_engine import Strict135FilmEngine
        eng = Strict135FilmEngine()
        self.assertEqual(eng.determine_perf_type("", "BH (电影)"), "BH")

    def test_perf_pitch_ks(self):
        from engine.film_engine import Strict135FilmEngine
        eng = Strict135FilmEngine()
        self.assertAlmostEqual(eng.get_perf_pitch("KS"), 4.750, places=3)

    def test_perf_pitch_bh(self):
        from engine.film_engine import Strict135FilmEngine
        eng = Strict135FilmEngine()
        self.assertAlmostEqual(eng.get_perf_pitch("BH"), 4.740, places=3)


# ====================================================================
# Integration: render layout consistency
# ====================================================================

class TestLayoutConsistency(unittest.TestCase):
    """Test that layout calculations are internally consistent."""

    def test_135_standard_ratio(self):
        """36x24 → 1.5 ratio matches FILM_FORMAT_RATIOS['135']."""
        self.assertAlmostEqual(36.0 / 24.0, FILM_FORMAT_RATIOS["135"], places=3)

    def test_120_66_is_square(self):
        """6x6 → 1.0 ratio."""
        self.assertAlmostEqual(FILM_FORMAT_RATIOS["66"], 1.0, places=3)

    def test_info_layout_has_three_rows(self):
        self.assertEqual(len(INFO_LAYOUT), 3)

    def test_all_info_keys_in_label_map(self):
        for row in INFO_LAYOUT:
            for key in row:
                if key is not None:
                    self.assertIn(key, LABEL_MAP, f"{key} not in LABEL_MAP")

    def test_135_layout_accounts_for_lead_frames(self):
        from processor.renderers_135 import Renderer135
        from processor.renderer_stub import FilmProcessorStub

        config = {
            "thumb_width": 400, "spacing": 20, "columns": 6,
            "sub_format": "标准 36×24", "render_style": "lightbox",
        }
        images = [Image.new("RGB", (400, 267)) for _ in range(72)]
        layout = Renderer135(config, FilmProcessorStub(config), images).compute_layout()
        self.assertEqual(layout["rows"], 13)


# ====================================================================
# 成片字体
# ====================================================================

class TestOutputFont(unittest.TestCase):
    """成片字体（`utils.helpers.get_system_font`）必须是**简体**字面。

    回归的是三个叠在一起的老问题，每一个单独看都不显眼：

    1. macOS 14 起 `/System/Library/Fonts/PingFang.ttc` 不再提供（改由
       MobileAsset 下发、路径带内容哈希），写死路径就会**静默跳到下一候选**；
    2. 老代码 `ImageFont.truetype(path, size)` 没给 index，而 .ttc 的 **index 0
       是繁体面**（`STHeiti*.ttc` 0=Heiti TC / 1=Heiti SC，`PingFang.ttc`
       0=HK 3=SC）—— 等于给简体界面配繁体字形；
    3. 修 ② 时立的规则：候选按「期望家族」扫字面，**家族对不上要跳过**，
       退回 index 0 就等于把 ② 又犯一遍。
    """

    @classmethod
    def setUpClass(cls):
        import utils.helpers as H
        cls.H = H
        cls.path, cls.idx = H._resolve_font()

    def _face_family(self, path, idx):
        from PIL import ImageFont
        return ImageFont.truetype(path, 20, index=idx).getname()[0]

    # ---- 通用不变量（跨平台都该成立） ----

    def test_resolved_face_is_simplified(self):
        """选中的字面不能是繁体/香港/澳门面。"""
        if not self.path:
            self.skipTest("本机没有可用字体")
        fam = self._face_family(self.path, self.idx)
        for bad in ("TC", "HK", "MO"):
            self.assertFalse(fam.endswith(bad), "选到了非简体面: %s" % fam)

    def test_get_system_font_honours_the_face_index(self):
        """端到端：get_system_font 必须用解析出的**那个字面**，而不是 index 0。

        老代码在这里会红 —— 它拿到的是同一文件里的繁体面。
        """
        if not self.path:
            self.skipTest("本机没有可用字体")
        got = self.H.get_system_font(20)
        self.assertEqual(got.getname()[0], self._face_family(self.path, self.idx))

    @unittest.skipUnless(sys.platform == "darwin", "候选表按平台分叉，此处只测 macOS")
    def test_pingfang_precedes_the_heiti_fallback(self):
        """PingFang SC 必须排在 STHeiti 之前，否则简体面永远轮不到。"""
        specs = [spec for spec, _fam, _sty in self.H._font_candidates()]
        i_pf = next(i for i, s in enumerate(specs) if "PingFang" in s)
        i_st = next(i for i, s in enumerate(specs) if "STHeiti" in s)
        self.assertLess(i_pf, i_st)

    @unittest.skipUnless(sys.platform == "darwin", "MobileAsset 布局是 macOS 专有")
    def test_mobileasset_glob_matches_dot_asset_layout(self):
        """MobileAsset 的目录形态是 `<哈希>.asset/AssetData/`，**带 `.asset` 后缀**。

        glob 漏掉后缀时它永远匹配不到东西，PingFang 候选就此形同虚设，
        而且降级是全静默的 —— 成片字体变了却没有任何提示。
        """
        self.assertIn("*.asset/AssetData/", self.H._PINGFANG_GLOB)

    def test_font_diagnostics_explains_the_choice(self):
        """诊断输出必须点明最终选中的文件，否则降级依旧不可解释。"""
        lines = self.H.font_diagnostics()
        self.assertTrue(lines, "诊断不该返回空列表")
        self.assertTrue(
            any(line.startswith("最终:") for line in lines),
            lines,
        )
        if self.path:
            # 选中路径必须出现在诊断里，方便对照「为什么是它」。
            self.assertTrue(any(self.path in line for line in lines), lines)

    # ---- 字形级证据 ----

    @unittest.skipUnless(sys.platform == "darwin", "只在 macOS 上验简繁字形")
    def test_glyphs_are_simplified_not_traditional(self):
        """字形级证据：成片字体画出来的字必须等于 **SC** 面、不等于 HK/TC 面。

        ⚠️ **别拿 getbbox 当判据** —— PingFang 各地区面的轮廓差异极细微，
        140 个常用字里只有 4 个的 bbox 差 1px，而且「写」在 TC/SC 两面 bbox
        **完全相同**（它是 HK/SC 才不同）。要拿字形**位图**逐像素比：同一个字
        HK 与 SC 差 500+ 像素，信号足够强，也不会被 1px 噪声带偏。
        """
        from PIL import Image, ImageDraw, ImageFont

        if not self.H._expand(self.H._PINGFANG_GLOB):
            self.skipTest("本机没有 PingFang（退到 Heiti 的情形由 "
                          "test_family_is_matched_not_index0 覆盖）")

        # 本机能提供 PingFang SC，就**必须**用它 —— 不能悄悄退到 Hiragino/STHeiti
        self.assertEqual(self._face_family(self.path, self.idx), "PingFang SC",
                         "本机有 PingFang，成片字体却选用了 %s" % self.path)

        # 对照面取自**解析出的那个文件**：若机器上同时存在旧位置与新位置两份
        # PingFang，版本不同会让位图有细微差别，跨文件比会误报。
        sc_i = self.H._scan_face(self.path, "PingFang SC", "regular")
        hk_i = self.H._scan_face(self.path, "PingFang HK", "regular")
        self.assertIsNotNone(hk_i, "同一文件里应有 HK 面可作对照")
        self.assertNotEqual(sc_i, hk_i)

        px = 48

        def ink(font, ch):
            im = Image.new("L", (px * 2, px * 2), 0)
            ImageDraw.Draw(im).text((px // 2, px // 2), ch, font=font, fill=255)
            return im.tobytes()

        def face(idx):
            return ImageFont.truetype(self.path, px, index=idx)

        got = self.H.get_system_font(px)          # 走生产路径拿到的字体
        probes = "写录似俊龙丑丰丽亲优令"
        differs_from_hk = 0
        for ch in probes:
            sc_ink = ink(face(sc_i), ch)
            self.assertEqual(ink(got, ch), sc_ink, "「%s」不是 SC 面字形" % ch)
            if ink(face(hk_i), ch) != sc_ink:
                differs_from_hk += 1
        # 探针本身要有鉴别力：若这 12 个字的 HK/SC 位图都一样，这个断言就测不出
        # 任何东西（老代码会静默通过）。
        self.assertGreaterEqual(
            differs_from_hk, 5,
            "探针 %s 的 HK/SC 字形差异不足，断言没有鉴别力" % probes)

    # ---- _scan_face 的规则本身 ----

    @unittest.skipUnless(os.path.exists("/System/Library/Fonts/STHeiti Medium.ttc"),
                         "需要 STHeiti 才能验证 index 0/1 的区别")
    def test_family_is_matched_not_index0(self):
        p = "/System/Library/Fonts/STHeiti Medium.ttc"
        self.assertEqual(self._face_family(p, 0), "Heiti TC", "前提：index 0 是繁体")
        self.assertEqual(self.H._scan_face(p, "Heiti SC", "medium"), 1)
        self.assertEqual(self.H._scan_face(p, "Heiti TC", "medium"), 0)

    def test_unknown_family_yields_none(self):
        """找不到该家族必须返回 None（让调用方跳到下一候选），不能退回 index 0。"""
        p = next((x for x in self.H._expand("/System/Library/Fonts/STHeiti Medium.ttc")), None)
        if not p:
            self.skipTest("需要 STHeiti")
        self.assertIsNone(self.H._scan_face(p, "No Such Family", "regular"))
        # family=None 表示「不挑家族」，这时取 index 0 是对的
        self.assertEqual(self.H._scan_face(p, None, None), 0)

    def test_style_words_cover_the_w3_w6_naming(self):
        """Hiragino 的字面名是 W3/W6 而不是 Regular —— 关键词表必须认。"""
        p = next((x for x in self.H._expand("/System/Library/Fonts/Hiragino Sans GB.ttc")), None)
        if not p:
            self.skipTest("需要 Hiragino Sans GB")
        idx = self.H._scan_face(p, "Hiragino Sans GB", "regular")
        self.assertEqual(idx, 0, "W3 应被判为 regular")
        self.assertEqual(self._face_family(p, idx), "Hiragino Sans GB")


# ====================================================================
# Run
# ====================================================================

if __name__ == "__main__":
    unittest.main(verbosity=2)
