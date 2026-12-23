"""Smoke tests for the FastAPI rendering endpoint."""

import io
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from api.main import app


class TestRenderAPI(unittest.TestCase):

    def setUp(self):
        # The app enforces a per-client rate limit (20 requests / 60s by default),
        # which this module's request count would otherwise trip. Clear the
        # in-process ledger before every test so each one starts fresh.
        self._reset_rate_limit()
        self.client = TestClient(app)
        image = Image.new("RGB", (360, 240), (128, 64, 32))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        self.image_data = buffer.getvalue()

    def tearDown(self):
        self._reset_rate_limit()

    @staticmethod
    def _reset_rate_limit():
        import api.main as main_module
        main_module._request_times.clear()

    def _image_files(self):
        return [("images", ("frame.png", self.image_data, "image/png"))]

    def test_render_120_returns_an_image(self):
        response = self.client.post(
            "/render",
            files=self._image_files(),
            data={"film_format": "120", "sub_format": "67", "thumb_width": "300", "columns": "1"},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"], "image/jpeg")

    def test_render_135_returns_an_image(self):
        response = self.client.post(
            "/render",
            files=self._image_files(),
            data={"film_format": "135", "sub_format": "标准 36×24", "thumb_width": "300", "columns": "1"},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"], "image/jpeg")

    def test_blank_sub_format_falls_back_to_format_default(self):
        """Omitting sub_format must work for both formats.

        The legal sub-formats differ per format, so an empty value has to resolve
        against film_format — not against a single hardcoded default.
        """
        for film_format in ("135", "120"):
            with self.subTest(film_format=film_format):
                response = self.client.post(
                    "/render",
                    files=self._image_files(),
                    data={"film_format": film_format, "sub_format": "", "thumb_width": "300", "columns": "1"},
                )

                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.headers["content-type"], "image/jpeg")

    def test_rejects_unknown_120_sub_format(self):
        """An unknown 120 sub-format must be rejected, not silently rendered.

        Without the cross-field check the value falls through to a default ratio
        inside image_pipeline and returns a wrong-aspect sheet with HTTP 200.
        """
        response = self.client.post(
            "/render",
            files=self._image_files(),
            data={"film_format": "120", "sub_format": "not-a-format", "thumb_width": "300"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("sub_format", response.text)

    def test_rejects_135_sub_format_on_120(self):
        """A 135 sub-format name is meaningless for 120 and must not pass."""
        response = self.client.post(
            "/render",
            files=self._image_files(),
            data={"film_format": "120", "sub_format": "标准 36×24", "thumb_width": "300"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("sub_format", response.text)

    def test_rejects_120_sub_format_on_135(self):
        """And the reverse direction."""
        response = self.client.post(
            "/render",
            files=self._image_files(),
            data={"film_format": "135", "sub_format": "645", "thumb_width": "300"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("sub_format", response.text)

    def test_validation_error_is_json_like_other_errors(self):
        """A config rejection must be machine-readable JSON, not plain text.

        It previously returned `text/plain`, so a client had to branch on
        content-type just to read a config error, and `r.json()` raised.
        """
        response = self.client.post(
            "/render",
            files=self._image_files(),
            data={"film_format": "135", "sub_format": "645", "thumb_width": "300"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("application/json", response.headers["content-type"])
        detail = response.json()["detail"]
        self.assertIsInstance(detail["message"], str)
        self.assertIsInstance(detail["errors"], list)
        # The specific cause stays available for debugging.
        self.assertTrue(
            any("sub_format" in e for e in detail["errors"]),
            detail["errors"],
        )

    def test_rejects_unknown_film_format(self):
        response = self.client.post(
            "/render",
            files=self._image_files(),
            data={"film_format": "999", "sub_format": "66", "thumb_width": "300"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("film_format", response.text)

    def test_accepts_every_declared_sub_format(self):
        """Every value the frontend offers must render, for both formats."""
        cases = [
            ("135", "标准 36×24"), ("135", "半格 18×24"),
            ("135", "方形 24×24"), ("135", "XPan 65×24"),
            ("120", "645"), ("120", "66"), ("120", "67"), ("120", "68"),
            ("120", "69"), ("120", "612"), ("120", "617"), ("120", "624"),
        ]
        for film_format, sub_format in cases:
            with self.subTest(film_format=film_format, sub_format=sub_format):
                response = self.client.post(
                    "/render",
                    files=self._image_files(),
                    data={
                        "film_format": film_format,
                        "sub_format": sub_format,
                        "thumb_width": "300",
                        "columns": "1",
                    },
                )

                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.headers["content-type"], "image/jpeg")

    def test_120_and_135_produce_different_geometry(self):
        """The 120 branch must be a genuinely different pipeline, not a copy."""
        sizes = {}
        for film_format, sub_format in (("135", "标准 36×24"), ("120", "66")):
            response = self.client.post(
                "/render",
                files=self._image_files(),
                data={
                    "film_format": film_format,
                    "sub_format": sub_format,
                    "thumb_width": "300",
                    "columns": "1",
                    "output_format": "PNG",
                },
            )
            self.assertEqual(response.status_code, 200, response.text)
            sizes[film_format] = Image.open(io.BytesIO(response.content)).size

        self.assertNotEqual(sizes["135"], sizes["120"])

    def test_rejects_invalid_image_upload(self):
        response = self.client.post(
            "/render",
            files=[("images", ("not-an-image.txt", b"not an image", "text/plain"))],
        )

        self.assertEqual(response.status_code, 400)

    def test_rejects_server_pack_image_paths(self):
        response = self.client.post(
            "/render",
            files=self._image_files(),
            data={"pack_image_path": "C:/private/image.png"},
        )

        self.assertEqual(response.status_code, 400)

    @patch("processor.renderers_135.time")
    def test_bundled_pack_is_rendered_and_takes_precedence_over_an_upload(self, mock_time):
        # 135 边字的随机位置以 int(time.time()) 为种子：两次渲染跨秒就会不同，
        # 导致「上传优先于 preset」的字节比对偶发失败。这里冻结渲染器的时间，
        # 保证同参数两次渲染逐字节一致，测的仍是优先级本身。
        mock_time.time.return_value = 1700000000
        packs = self.client.get("/api/pack-library").json()["packs"]
        self.assertEqual(len(packs), 56)
        pack = next(p for p in packs if p["source_file"] == "KODAK PORTRA400.jpg")
        second = next(p for p in packs if p["source_file"] == "乐凯SHD400二代.jpg")
        self.assertEqual(pack["image_url"], f"/api/pack-library/{pack['id']}/image")
        self.assertEqual(pack["source_file"], "KODAK PORTRA400.jpg")
        self.assertEqual(len({p["aliases"] for p in packs}), 56)
        image_response = self.client.get(pack["image_url"])
        self.assertEqual(image_response.status_code, 200)
        self.assertEqual(image_response.headers["content-type"], "image/jpeg")
        self.assertEqual(image_response.headers["x-content-type-options"], "nosniff")
        with Image.open(io.BytesIO(image_response.content)) as image:
            self.assertEqual(image.size, (pack["width"], pack["height"]))
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.width, image.height)
            _, original = __import__("processor.pack_library", fromlist=["pack_artwork"]).pack_artwork(pack["id"])
            self.assertEqual(image_response.content, original.read_bytes(), "serve the original JPG, not a resized thumb")

        def render_pack(preset=None):
            data = {"thumb_width": "300", "columns": "1", "pack_size": "100", "output_format": "PNG"}
            if preset is not None:
                data["pack_preset"] = preset
            response = self.client.post("/render", files=self._image_files(), data=data)
            self.assertEqual(response.status_code, 200, response.text)
            return Image.open(io.BytesIO(response.content)).convert("RGB").copy()

        # Compare real pixels across preset, upload, combination and no-pack.
        custom = io.BytesIO()
        Image.new("RGB", (32, 32), (0, 255, 0)).save(custom, format="PNG")
        no_pack = render_pack()
        bundled = render_pack(pack["id"])
        self.assertNotEqual(bundled.tobytes(), no_pack.tobytes())
        # Precedence uses distinct pack IDs so the two uploaded images really
        # differ: a different stock design must not disappear behind the upload.
        custom_data = {"thumb_width": "300", "columns": "1", "pack_size": "100", "output_format": "PNG"}
        custom_file = [("pack_image_file", ("custom.png", custom.getvalue(), "image/png"))]
        with_custom = self.client.post("/render", files=self._image_files() + custom_file, data=custom_data)
        self.assertEqual(with_custom.status_code, 200, with_custom.text)
        self.assertNotEqual(with_custom.content, bundled)
        override_response = self.client.post("/render", files=self._image_files() + custom_file,
                                             data={**custom_data, "pack_preset": packs[-1]["id"]})
        self.assertEqual(override_response.status_code, 200, override_response.text)
        self.assertEqual(override_response.content, with_custom.content)
        self.assertNotEqual(override_response.content, render_pack(packs[-1]["id"]))
        # A one-column web sheet must really contain the selected artwork;
        # unlike the desktop single-photo mode it doesn't hide extras.
        self.assertNotEqual(render_pack(pack["id"]).tobytes(), render_pack(second["id"]).tobytes())
        # A built-in ID must never become a path traversal or a server-side fetch.
        for invalid in ("../README", "/etc/passwd", "https://example.com/a.png"):
            with self.subTest(invalid=invalid):
                response = self.client.post("/render", files=self._image_files(), data={"pack_preset": invalid})
                self.assertEqual(response.status_code, 400)
                response = self.client.get(f"/api/pack-library/{invalid}/image")
                self.assertIn(response.status_code, (404, 400))

    def test_single_photo_and_multi_frame_keep_user_pack_visible(self):
        packs = self.client.get("/api/pack-library").json()["packs"]
        config = {"thumb_width": "300", "columns": "2", "pack_size": "100", "output_format": "PNG",
                  "single_photo": "true"}
        def render(multiple, preset):
            response = self.client.post("/render", files=self._image_files() * (2 if multiple else 1), data={
                **config, "pack_preset": preset})
            self.assertEqual(response.status_code, 200, response.text)
            return Image.open(io.BytesIO(response.content)).convert("RGB").copy()
        for multiple in (True, False):
            a, b = render(multiple, packs[0]["id"]), render(multiple, packs[-1]["id"])
            self.assertEqual(a.size, b.size)
            compact = Image.open(io.BytesIO(self.client.post("/render", files=self._image_files() * (2 if multiple else 1), data={
                **config, "pack_preset": packs[0]["id"]}).content)).convert("RGB")
            if multiple and not compact.width:
                self.fail("multi-photo single-strip render must return an image")
            self.assertEqual(compact.size, a.size)
            self.assertNotEqual(a.tobytes(), b.tobytes())
            self.assertNotEqual(a.tobytes(), render(multiple, "").tobytes())

    def test_pwa_assets_are_served(self):
        for path, media_type in (
            ("/manifest.json", "application/json"),
            ("/sw.js", "application/javascript"),
            ("/icon-192.png", "image/png"),
            ("/icon-512.png", "image/png"),
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(media_type, response.headers["content-type"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
