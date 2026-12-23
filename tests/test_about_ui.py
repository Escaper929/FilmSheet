# -*- coding: utf-8 -*-
"""Headless Tk tests for the About dialog: content, single instance, repo link."""
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class _Archive:
    def __init__(self, *_args):
        self.enabled = True


class _ArchivePage:
    def __init__(self, _app):
        pass

    def build(self, _parent):
        pass

    def on_container_resized(self, _width):
        pass


class TestAboutUI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="filmsheet-about-ui-")
        self.root = tk.Tk()
        self.root.geometry("900x560+80+100")
        self.patches = [
            patch("utils.helpers._config_dir", return_value=self.tmp.name),
            patch("archive.service.ArchiveService", _Archive),
            patch("ui.app.ArchiveService", _Archive),
            patch("ui.app.ArchivePage", _ArchivePage),
            patch("ui.app.RoundedScale", lambda p, c, f, **kw: type("Slider", (ttk.Scale,), {
                "apply_theme": lambda *_: None})(p, **kw, orient=tk.HORIZONTAL)),
        ]
        for p in self.patches:
            p.start()
        from ui.app import App
        self.app = App(self.root)
        self.root.update_idletasks()

    def tearDown(self):
        dialog = getattr(self.app, "_about_dialog", None)
        if dialog is not None and dialog.alive():
            dialog.close()
        for p in reversed(self.patches):
            p.stop()
        self.root.destroy()
        self.tmp.cleanup()

    def test_about_button_opens_single_dialog_with_version_author_and_credit(self):
        from filmsheet._version import __VERSION__
        app = self.app
        app.about_btn.invoke()
        dialog = app._about_dialog
        self.assertTrue(dialog.alive())
        text = "\n".join(dialog.texts)
        self.assertIn("FilmSheet · 菲页", text)
        self.assertIn(f"v{__VERSION__}", text)
        self.assertIn("Escaper929", text)
        self.assertIn("MIT", text)
        self.assertIn("凯旋", text)
        self.assertIn("群友", text)
        self.assertIn("github.com/Escaper929/FilmSheet", text)
        # Second click raises the existing dialog instead of stacking another.
        app.show_about()
        self.assertIs(app._about_dialog, dialog)
        self.assertEqual(len([w for w in app.root.winfo_children()
                              if isinstance(w, tk.Toplevel)]), 1)
        dialog.close()
        self.assertFalse(dialog.alive())
        # Closed dialogs can be reopened.
        app.show_about()
        self.assertIsNot(app._about_dialog, dialog)
        self.assertTrue(app._about_dialog.alive())

    def test_repo_link_and_button_open_project_url(self):
        from ui.about_dialog import APP_REPO
        self.app.show_about()
        dialog = self.app._about_dialog
        with patch("ui.about_dialog.webbrowser.open") as open_url:
            dialog.open_repo()
            open_url.assert_called_once_with(APP_REPO)
            dialog._repo_btn.invoke()
            self.assertEqual(open_url.call_count, 2)

    def test_dialog_uses_active_theme_palette(self):
        from ui.app import THEMES
        self.app.colors = THEMES["dark"]
        self.app._apply_theme(self.app.colors)
        self.app.show_about()
        dialog = self.app._about_dialog
        self.assertEqual(dialog.window.cget("bg"), THEMES["dark"]["bg"])
        self.assertTrue(dialog.alive())

    def _pump_until(self, predicate, timeout=3.0):
        import time
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.root.update()
            if predicate():
                return True
            time.sleep(0.01)
        return predicate()

    def test_manual_update_check_shows_new_version_and_download_button(self):
        from filmsheet.updater import ReleaseInfo
        from ui.about_dialog import AboutDialog
        info = ReleaseInfo(current="1.36", latest="1.37", has_update=True,
                           release_url="https://example.test/releases/v1.37",
                           notes="新增在线检查更新\n修复若干问题")
        dialog = AboutDialog(self.root, colors=self.app.colors, fonts=self.app.fonts,
                             update_checker=lambda: info)
        try:
            self.assertIn("检查更新", dialog._check_btn.text)
            dialog._check_btn.invoke()
            self.assertTrue(self._pump_until(
                lambda: "发现新版本" in dialog._update_status.cget("text")))
            status = dialog._update_status.cget("text")
            self.assertIn("v1.37", status)
            self.assertIn("v1.36", status)
            self.assertIn("新增在线检查更新", dialog._update_notes.cget("text"))
            self.assertTrue(dialog._download_visible)
            self.assertEqual(dialog._check_btn.state, tk.NORMAL)
            with patch("ui.about_dialog.webbrowser.open") as open_url:
                dialog._download_btn.invoke()
                open_url.assert_called_once_with("https://example.test/releases/v1.37")
        finally:
            dialog.close()

    def test_manual_update_check_reports_latest_and_errors(self):
        from filmsheet.updater import ReleaseInfo, UpdateError
        from ui.about_dialog import AboutDialog
        latest = ReleaseInfo(current="1.36", latest="1.36", has_update=False,
                             release_url="https://example.test/releases/latest")
        dialog = AboutDialog(self.root, colors=self.app.colors, fonts=self.app.fonts,
                             update_checker=lambda: latest)
        try:
            dialog._check_btn.invoke()
            self.assertTrue(self._pump_until(
                lambda: "已是最新版本" in dialog._update_status.cget("text")))
            self.assertFalse(dialog._download_visible)
            self.assertEqual(dialog._check_btn.state, tk.NORMAL)
        finally:
            dialog.close()

        def failing():
            raise UpdateError("无法连接 GitHub 检查更新（离线）")

        dialog = AboutDialog(self.root, colors=self.app.colors, fonts=self.app.fonts,
                             update_checker=failing)
        try:
            dialog._check_btn.invoke()
            self.assertTrue(self._pump_until(
                lambda: "检查更新失败" in dialog._update_status.cget("text")))
            self.assertIn("离线", dialog._update_status.cget("text"))
            self.assertFalse(dialog._download_visible)
            self.assertEqual(dialog._check_btn.state, tk.NORMAL)
        finally:
            dialog.close()

    def test_auto_check_runs_once_per_day_and_surfaces_update_in_about(self):
        from filmsheet.updater import ReleaseInfo
        info = ReleaseInfo(current="1.36", latest="1.37", has_update=True,
                           release_url="https://example.test/releases/tag/v1.37",
                           notes="更新说明")
        with patch("filmsheet.updater.check_for_update", return_value=info) as checker:
            self.app.auto_check_update()
            self.assertTrue(self._pump_until(lambda: self.app._update_info is info))
            self.assertIn("v1.37", self.app.status_lbl.cget("text"))
            self.app.auto_check_update()
            self.assertEqual(checker.call_count, 1)
        self.app.show_about()
        dialog = self.app._about_dialog
        self.assertIn("发现新版本 v1.37", dialog._update_status.cget("text"))
        self.assertTrue(dialog._download_visible)


if __name__ == "__main__":
    unittest.main()
