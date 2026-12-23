# -*- coding: utf-8 -*-
"""Tests for the update checker (no Tk, no real network)."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError


sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from filmsheet import updater


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self, _n=-1):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _release_payload(**overrides):
    data = {
        "tag_name": "v1.37",
        "html_url": "https://github.com/Escaper929/FilmSheet/releases/tag/v1.37",
        "body": "### 更新\n- 新增在线检查更新\n- 修复若干问题",
        "published_at": "2026-12-24T00:00:00Z",
    }
    data.update(overrides)
    return json.dumps(data).encode("utf-8")


class TestVersionCompare(unittest.TestCase):
    def test_parse_version(self):
        self.assertEqual(updater.parse_version("v1.36"), (1, 36))
        self.assertEqual(updater.parse_version("V1.37.0"), (1, 37, 0))
        self.assertEqual(updater.parse_version(" 2.0-beta "), (2, 0))
        self.assertEqual(updater.parse_version(""), ())
        self.assertEqual(updater.parse_version("abc"), ())

    def test_is_newer(self):
        self.assertTrue(updater.is_newer("1.37", "1.36"))
        self.assertTrue(updater.is_newer("v1.37", "v1.36"))
        self.assertTrue(updater.is_newer("1.100", "1.99"))
        self.assertTrue(updater.is_newer("1.37.1", "1.37"))
        self.assertTrue(updater.is_newer("2.0", "1.99"))
        self.assertFalse(updater.is_newer("1.36", "1.36"))
        self.assertFalse(updater.is_newer("1.36.0", "1.36"))
        self.assertFalse(updater.is_newer("1.35", "1.36"))
        self.assertFalse(updater.is_newer("1.37", "1.37.1"))


class TestFetchRelease(unittest.TestCase):
    def test_newer_release_is_detected(self):
        seen = {}

        def fake_urlopen(request, timeout=None):
            seen["url"] = request.full_url
            seen["timeout"] = timeout
            seen["ua"] = request.get_header("User-agent")
            return _FakeResponse(_release_payload())

        with patch.object(updater, "urlopen", side_effect=fake_urlopen):
            info = updater.check_for_update(current="1.36", timeout=3.5)
        self.assertTrue(info.has_update)
        self.assertEqual(info.latest, "1.37")
        self.assertEqual(info.current, "1.36")
        self.assertEqual(info.release_url, "https://github.com/Escaper929/FilmSheet/releases/tag/v1.37")
        self.assertIn("在线检查更新", info.notes)
        self.assertEqual(info.published_at, "2026-12-24T00:00:00Z")
        self.assertEqual(seen["url"], updater.RELEASES_API)
        self.assertEqual(seen["timeout"], 3.5)
        self.assertIn("FilmSheet/", seen["ua"])

    def test_same_or_older_release_is_not_an_update(self):
        for tag in ("v1.36", "v1.35"):
            with self.subTest(tag=tag), patch.object(
                    updater, "urlopen", return_value=_FakeResponse(_release_payload(tag_name=tag))):
                info = updater.check_for_update(current="1.36")
            self.assertFalse(info.has_update)
            self.assertEqual(info.latest, tag.lstrip("v"))

    def test_missing_html_url_falls_back_to_releases_page(self):
        payload = json.dumps({"tag_name": "v1.37"}).encode("utf-8")
        with patch.object(updater, "urlopen", return_value=_FakeResponse(payload)):
            info = updater.check_for_update(current="1.36")
        self.assertEqual(info.release_url, updater.RELEASES_PAGE)
        self.assertEqual(info.notes, "")

    def test_api_url_can_be_overridden_by_environment(self):
        seen = {}

        def fake_urlopen(request, timeout=None):
            seen["url"] = request.full_url
            return _FakeResponse(_release_payload())

        with patch.dict(os.environ, {"FILMSHEET_UPDATE_API": "https://mirror.example/release.json"}), \
                patch.object(updater, "urlopen", side_effect=fake_urlopen):
            updater.check_for_update(current="1.36")
        self.assertEqual(seen["url"], "https://mirror.example/release.json")

    def test_http_403_explains_rate_limit(self):
        error = HTTPError(updater.RELEASES_API, 403, "Forbidden", {}, None)
        with patch.object(updater, "urlopen", side_effect=error):
            with self.assertRaises(updater.UpdateError) as ctx:
                updater.check_for_update(current="1.36")
        self.assertIn("频率限制", str(ctx.exception))

    def test_network_failure_is_reported(self):
        with patch.object(updater, "urlopen", side_effect=URLError("timed out")):
            with self.assertRaises(updater.UpdateError) as ctx:
                updater.check_for_update(current="1.36")
        self.assertIn("无法连接 GitHub", str(ctx.exception))

    def test_invalid_payloads_are_rejected(self):
        for payload in (b"not json", b"[]", json.dumps({"tag_name": ""}).encode("utf-8")):
            with self.subTest(payload=payload), patch.object(
                    updater, "urlopen", return_value=_FakeResponse(payload)):
                with self.assertRaises(updater.UpdateError):
                    updater.check_for_update(current="1.36")


if __name__ == "__main__":
    unittest.main()
