# -*- coding: utf-8 -*-
"""Headless Tk regression tests for viewing and applying the provided gallery."""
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


class TestGalleryUI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="filmsheet-gallery-ui-")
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
        self.custom = str(Path(self.tmp.name) / "我的包装.jpg")
        from PIL import Image
        Image.new("RGB", (16, 16), (100, 200, 255)).save(self.custom)

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.root.destroy()
        self.tmp.cleanup()

    def test_gallery_uses_originals_and_preserves_custom_upload_and_templates(self):
        from ui.pack_library import PackLibraryDialog
        app = self.app
        app.vars['pack_image'].set(self.custom)
        app.vars['pack_custom'].set(self.custom)
        app.refresh_pack_combo()
        self.assertEqual(app.pack_combo.get(), self.custom)
        dialog = PackLibraryDialog(self.root, app.use_pack_preset)
        try:
            self.assertEqual(len(dialog._tiles), 56)
            for photo in dialog._photos.values():
                self.assertEqual(photo.width(), photo.height())
            self.assertEqual(next(iter(dialog._tiles)), "01-agfa")
            dialog.query.set("PORTRA 400")
            self.root.update_idletasks()
            self.assertEqual(list(dialog._tiles), ["25-kodak"])
            dialog.select("25-kodak")
            self.assertIn("KODAK PORTRA400.jpg", dialog.details.cget("text"))
            dialog.query.set("")
            self.root.update_idletasks()
            dialog.select("25-kodak")
            dialog.apply()
            self.assertEqual(app.vars['pack_preset'].get(), "25-kodak")
            self.assertEqual(app.vars['pack_image'].get(), self.custom)
            self.assertEqual(app.pack_combo.get(), "内置 · KODAK Portra 400")
            # A saved template round-trips the gallery ID, then clear restores custom.
            cfg = {}
            with patch("tkinter.simpledialog.askstring", return_value="Portra 400"), \
                    patch("ui.app.save_config", side_effect=lambda data: cfg.update(data) or True):
                app.save_new_template()
            self.assertEqual(cfg["templates"]["Portra 400"]["pack_preset"], "25-kodak")
            self.assertEqual(cfg["templates"]["Portra 400"]["pack_image"], self.custom)
            app.vars['pack_preset'].set("")
            app.vars['pack_custom'].set("")
            app.refresh_pack_combo()
            cfg["current_template"] = "Portra 400"
            app.vars["current_template"].set("Portra 400")
            with patch("ui.app.load_config", return_value=cfg) as get, patch("ui.app.save_config"):
                app.vars['pack_image'].set("")
                app.vars['pack_custom'].set("")
                app.load_selected_template()
            self.assertEqual(app.vars['pack_preset'].get(), "25-kodak")
            self.assertEqual(app.vars['pack_image'].get(), self.custom)
            app.clear_pack_image()
            self.assertEqual(app.vars['pack_image'].get(), "")
            self.assertEqual(app.vars['pack_custom'].get(), "")
            self.assertFalse(app.vars['pack_preset'].get())
            self.assertEqual(app.pack_combo.get(), "(无)")
        finally:
            if not dialog._closed:
                dialog.close()

    def test_search_can_empty_and_fill_again_without_destroying_raised_dialog(self):
        from ui.pack_library import PackLibraryDialog
        dialog = PackLibraryDialog(self.root, lambda _pack_id: True)
        try:
            self.assertTrue(dialog.window.winfo_exists())
            dialog.query.set("not-a-real-film-99999")
            self.root.update_idletasks()
            self.assertEqual(dialog._tiles, {})
            dialog.query.set("SHD 400")
            self.root.update_idletasks()
            self.assertEqual(list(dialog._tiles), ["42-lucky"])
        finally:
            dialog.close()
            dialog.close()

    def test_browse_local_custom_pack_image_is_kept_and_selected(self):
        app = self.app
        from processor.pack_library import selected_pack_image
        with patch("ui.app.filedialog.askopenfilename", return_value=self.custom):
            app.browse_pack_image()
        self.assertEqual(app.vars['pack_preset'].get(), "")
        self.assertEqual(app.vars['pack_custom'].get(), self.custom)
        self.assertEqual(app.vars['pack_image'].get(), self.custom)
        self.assertEqual(app.pack_combo.get(), self.custom)
        config = {k: v.get() if hasattr(v, "get") else v for k, v in app.vars.items()}
        self.assertEqual(selected_pack_image(config), self.custom)

    def test_use_legacy_template_without_gallery_preset(self):
        app = self.app
        app.vars['pack_custom'].set(self.custom)
        app.vars['pack_image'].set(self.custom)
        app.refresh_pack_combo()
        cfg = {"templates": {"legacy": {"pack_image": self.custom}}}
        app.vars['current_template'].set("legacy")
        with patch("ui.app.load_config", return_value=cfg):
            app.load_selected_template()
        self.assertEqual(app.vars['pack_preset'].get(), "")
        self.assertEqual(app.pack_combo.get(), self.custom)
        self.assertEqual(app.vars['pack_image'].get(), self.custom)

    def test_selecting_pack_autofills_shooting_info_film(self):
        app = self.app
        app.vars['info_film'].set("手动填写")
        self.assertTrue(app.use_pack_preset("25-kodak"))
        self.assertEqual(app.vars['info_film'].get(), "KODAK Portra 400")
        app.use_pack_preset("16-kodak")
        self.assertEqual(app.vars['info_film'].get(), "KODAK Ektachrome E100")
        # Refreshing the combo (template load etc.) must not clobber a manual edit.
        app.vars['info_film'].set("我的 Portra")
        app.refresh_pack_combo()
        self.assertEqual(app.vars['info_film'].get(), "我的 Portra")
        # Picking a bundled entry from the dropdown links the film field too.
        app._pack_combo_display.set("内置 · ILFORD HP5 Plus")
        self.assertEqual(app.vars['pack_preset'].get(), "08-ilford")
        self.assertEqual(app.vars['info_film'].get(), "ILFORD HP5 Plus")
        # Choosing a local file or clearing the pack leaves the film field alone.
        app._pack_combo_display.set(self.custom)
        self.assertEqual(app.vars['pack_preset'].get(), "")
        self.assertEqual(app.vars['info_film'].get(), "ILFORD HP5 Plus")
        app.clear_pack_image()
        self.assertEqual(app.vars['info_film'].get(), "ILFORD HP5 Plus")

    def test_gallery_apply_autofills_shooting_info_film(self):
        from ui.pack_library import PackLibraryDialog
        dialog = PackLibraryDialog(self.root, self.app.use_pack_preset,
                                   colors=self.app.colors)
        try:
            dialog.select("08-ilford")
            dialog.apply()
            self.assertEqual(self.app.vars['pack_preset'].get(), "08-ilford")
            self.assertEqual(self.app.vars['info_film'].get(), "ILFORD HP5 Plus")
        finally:
            if not dialog._closed:
                dialog.close()

    def test_missing_artwork_falls_back_to_readable_cards(self):
        """素材缺失时卡片不能变成几千像素的空白块。"""
        from ui.pack_library import PackLibraryDialog
        with patch("ui.pack_library.pack_image", return_value=None):
            dialog = PackLibraryDialog(self.root, lambda _pack_id: True)
            try:
                tile = dialog._tiles["01-agfa"]
                self.assertIn("图片不可用", tile.cget("text"))
                self.assertLessEqual(tile.winfo_reqwidth(), PackLibraryDialog.CARD_W + 40)
                self.assertLessEqual(tile.winfo_reqheight(), PackLibraryDialog.CARD_H + 40)
            finally:
                dialog.close()

    def test_templates_keep_saved_film_and_backfill_legacy_preset(self):
        app = self.app
        cfg = {"templates": {
            "saved": {"pack_preset": "25-kodak", "info_film": "我的 Portra", "pack_image": ""},
            "legacy": {"pack_preset": "09-ilford"},
        }}
        app.vars['current_template'].set("saved")
        with patch("ui.app.load_config", return_value=cfg):
            app.load_selected_template()
        self.assertEqual(app.vars['info_film'].get(), "我的 Portra")
        app.vars['current_template'].set("legacy")
        with patch("ui.app.load_config", return_value=cfg):
            app.load_selected_template()
        self.assertEqual(app.vars['info_film'].get(), "ILFORD Pan 100")


class TestGalleryScrolling(unittest.TestCase):
    """Regression tests for scrolling through all 56 bundled packages."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="filmsheet-gallery-scroll-")
        self.root = tk.Tk()
        self.root.geometry("900x560+80+100")
        self.root.update_idletasks()
        self.patch = patch("utils.helpers._config_dir", return_value=self.tmp.name)
        self.patch.start()
        from ui.pack_library import PackLibraryDialog
        self.dialog = PackLibraryDialog(self.root, lambda _pack_id: True)
        self._pump(30)

    def tearDown(self):
        if not self.dialog._closed:
            self.dialog.close()
        self.patch.stop()
        self.root.destroy()
        self.tmp.cleanup()

    def _pump(self, n=8):
        import time
        for _ in range(n):
            self.root.update()
            time.sleep(0.005)

    def _viewport(self):
        return self.dialog._viewport

    def test_grid_is_taller_than_viewport_and_reaches_last_package(self):
        vp = self._viewport()
        self.assertEqual(len(self.dialog._tiles), 56)
        self.assertGreater(self.dialog._grid_height, vp.winfo_height())
        vp.yview_moveto(1.0)
        self._pump()
        last = self.dialog._tiles["56-orwo"]
        self.assertTrue(last.winfo_ismapped())
        # Bottom row fits inside the visible area at max scroll.
        self.assertLessEqual(last.winfo_rooty() - vp.winfo_rooty() + last.winfo_height(),
                             vp.winfo_height() + 1)
        first, last_frac = vp.yview()
        self.assertGreater(first, 0.0)
        self.assertEqual(round(last_frac, 3), 1.0)

    def test_wheel_over_a_card_scrolls_the_list(self):
        vp = self._viewport()
        card = self.dialog._tiles["05-ilford"]
        before = vp.canvasy(0)
        card.event_generate("<MouseWheel>", delta=-5)
        self._pump()
        self.assertGreater(vp.canvasy(0), before)

    def test_wheel_over_canvas_and_chrome_scrolls_once(self):
        vp = self._viewport()
        for widget in (vp, self.dialog.entry, self.dialog.details, self.dialog.count,
                       self.dialog._scroll):
            vp.yview_moveto(0.2)
            self._pump()
            before = vp.canvasy(0)
            widget.event_generate("<MouseWheel>", delta=-1)
            self._pump()
            moved = vp.canvasy(0) - before
            self.assertAlmostEqual(moved, 28, delta=1,
                                   msg=f"delta -1 over {widget} should move one unit")

    def test_wheel_up_down_are_reversible_and_do_not_leave_other_windows(self):
        vp = self._viewport()
        vp.yview_moveto(0.5)
        self._pump()
        start = vp.canvasy(0)
        vp.event_generate("<MouseWheel>", delta=-3)
        self._pump()
        down = vp.canvasy(0)
        vp.event_generate("<MouseWheel>", delta=3)
        self._pump()
        self.assertGreater(down, start)
        self.assertAlmostEqual(vp.canvasy(0), start, delta=1)
        # A wheel event over the parent window must not scroll the gallery.
        start = vp.canvasy(0)
        self.root.event_generate("<MouseWheel>", delta=-5, x=10, y=10)
        self._pump()
        self.assertEqual(vp.canvasy(0), start)

    def test_page_keys_cover_the_whole_viewport(self):
        vp = self._viewport()
        vp.focus_force()
        self._pump()
        self.root.event_generate("<End>")
        self._pump()
        self.assertEqual(round(vp.yview()[1], 3), 1.0)
        self.root.event_generate("<Home>")
        self._pump()
        self.assertEqual(round(vp.yview()[0], 3), 0.0)
        self.root.event_generate("<Next>")
        self._pump()
        self.assertGreater(vp.canvasy(0), 0)
        self.root.event_generate("<Prior>")
        self._pump()
        self.assertEqual(vp.canvasy(0), 0.0)

    def test_keyboard_selection_follows_into_scrolled_rows(self):
        vp = self._viewport()
        self.dialog.select("01-agfa")
        for _ in range(9):
            self.dialog._move(self.dialog._cols)
            self._pump(2)
        self.assertEqual(self.dialog.selected, "28-kodak")
        selected_tile = self.dialog._tiles[self.dialog.selected]
        self.assertTrue(selected_tile.winfo_ismapped())
        self.assertGreater(vp.canvasy(0), 0)

    def test_clicking_a_card_after_scrolling_selects_it(self):
        vp = self._viewport()
        vp.yview_moveto(1.0)
        self._pump()
        last = self.dialog._tiles["56-orwo"]
        self.assertNotEqual(self.dialog.selected, "56-orwo")
        last.event_generate("<Button-1>", x=10, y=10)
        self._pump()
        self.assertEqual(self.dialog.selected, "56-orwo")

    def test_filtering_resets_scroll_and_refill_restores_full_height(self):
        vp = self._viewport()
        vp.yview_moveto(1.0)
        self._pump()
        self.dialog.query.set("portra")
        self._pump()
        self.assertEqual(len(self.dialog._tiles), 3)
        first, last = vp.yview()
        self.assertEqual((round(first, 3), round(last, 3)), (0.0, 1.0))
        self.dialog.query.set("")
        self._pump()
        self.assertEqual(len(self.dialog._tiles), 56)
        self.assertGreater(self.dialog._grid_height, vp.winfo_height())
        self.assertEqual(round(vp.yview()[0], 3), 0.0)


if __name__ == "__main__":
    unittest.main()
