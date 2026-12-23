# -*- coding: utf-8 -*-
"""「关于」对话框：应用信息、版本、作者、图库致谢与在线检查更新。

单独一个 Toplevel，沿用主窗口当前的浅色 / 深色调色板。检查更新只向
GitHub Releases 查询最新版本号并展示说明，下载按钮打开系统浏览器到发布
页，不会自动下载或替换本机文件。
"""
import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import font as tkfont
import webbrowser

from filmsheet._version import __VERSION__
from filmsheet.updater import RELEASES_PAGE, UpdateError, check_for_update
from ui.rounded import PillButton

APP_TITLE = "FilmSheet · 菲页"
APP_SLOGAN = "用「菲页」生成胶片索引，收入你的私人「银盐册」"
APP_DESCRIPTION = (
    "把数码胶片扫描件排成专业级接触印相页 —— 支持 135 / 120 画幅、"
    "物理级齿孔与边字、包装图叠加，以及多卷归档。"
)
APP_AUTHOR = "Escaper929"
APP_REPO = "https://github.com/Escaper929/FilmSheet"
APP_REPO_LABEL = "github.com/Escaper929/FilmSheet"
APP_LICENSE = "MIT License"
PACK_LIBRARY_CREDIT = "内置胶卷包装图库（56 张原始包装图）由群友 凯旋 提供"
PACK_LIBRARY_THANKS = "感谢所有参与测试与反馈的群友。"

_DEFAULT_COLORS = {
    "bg": "#F5F5F7",
    "surface": "#FFFFFF",
    "fg": "#1D1D1F",
    "fg_muted": "#86868B",
    "accent": "#0071E3",
    "accent_fg": "#FFFFFF",
    "accent_hover": "#1A7FEB",
    "accent_active": "#0062C4",
    "border": "#E2E2E6",
    "hover": "#EDEDF0",
    "active": "#E3E3E8",
    "disabled": "#B0B0B5",
    "success": "#34C759",
    "warning": "#FF9500",
    "error": "#FF3B30",
}


def app_icon_path():
    """定位应用主图标 PNG；源码运行与 PyInstaller / py2app 打包后都适用。"""
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "assets", "icon-1024.png"))
    resource_path = os.environ.get("RESOURCEPATH")
    if resource_path:
        candidates.append(os.path.join(resource_path, "assets", "icon-1024.png"))
    here = os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.join(os.path.dirname(here), "assets", "icon-1024.png"))
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def load_about_icon(size):
    """返回缩放到 size 像素的应用图标 PhotoImage；任何失败都静默返回 None。"""
    path = app_icon_path()
    if not path:
        return None
    try:
        from PIL import Image, ImageTk
        with Image.open(path) as img:
            icon = img.convert("RGBA")
            icon.thumbnail((size, size), Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(icon)
    except Exception:
        return None


class AboutDialog:
    """模态「关于」面板，点关闭 / Esc / Return 退出。"""

    WIDTH = 480
    NOTES_LIMIT = 260

    def __init__(self, parent, colors=None, fonts=None, update_checker=None,
                 known_update=None, on_update_found=None):
        self._colors = dict(_DEFAULT_COLORS)
        if colors:
            self._colors.update({k: v for k, v in colors.items() if v})
        c = self._colors
        self._family = (fonts or {}).get("body", (tkfont.nametofont("TkDefaultFont").actual("family"), 10))[0]
        self._fonts = {
            "title":    (self._family, 18, "bold"),
            "heading":  (self._family, 11, "bold"),
            "body":     (fonts or {}).get("body", (self._family, 10)),
            "caption":  (fonts or {}).get("caption", (self._family, 9)),
            "button":   (fonts or {}).get("button", (self._family, 11)),
        }
        self._parent = parent
        self._checker = update_checker or (lambda: check_for_update())
        self._on_update_found = on_update_found
        self._closed = False
        self._checking = False
        self._release_url = ""
        self._download_visible = False
        self._update_queue = queue.Queue()

        self.window = tk.Toplevel(parent)
        self.window.withdraw()
        self.window.title(f"关于 {APP_TITLE}")
        self.window.configure(bg=c["bg"])
        self.window.resizable(False, False)
        self.window.transient(parent)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", lambda _e: self.close())
        self.window.bind("<Return>", lambda _e: self.close())

        # 文字集中在 self._texts 里，测试可直接核对展示内容是否完整。
        self._texts = []
        self._build(parent, known_update)
        self.window.bind("<Destroy>", self._on_destroy, add="+")

    # ------------------------------------------------------------------ 构建
    def _label(self, parent, text, font_key, fg_key, **kw):
        self._texts.append(text)
        return tk.Label(parent, text=text, font=self._fonts[font_key],
                        bg=kw.pop("bg", self._colors["bg"]),
                        fg=self._colors[fg_key], **kw)

    def _card(self, parent):
        c = self._colors
        return tk.Frame(parent, bg=c["surface"], highlightbackground=c["border"],
                        highlightthickness=1, padx=16, pady=12)

    def _build(self, parent, known_update=None):
        c = self._colors
        body = tk.Frame(self.window, bg=c["bg"], padx=30, pady=22)
        body.pack(fill=tk.BOTH, expand=True)
        self._body = body

        self._icon_photo = load_about_icon(92)
        if self._icon_photo is not None:
            tk.Label(body, image=self._icon_photo, bg=c["bg"], bd=0).pack()

        self._label(body, APP_TITLE, "title", "fg").pack(pady=(10, 0))
        self._label(body, f"版本 v{__VERSION__}", "caption", "fg_muted").pack(pady=(3, 0))
        self._label(body, APP_SLOGAN, "body", "fg").pack(pady=(10, 0))
        self._label(body, APP_DESCRIPTION, "caption", "fg_muted",
                    wraplength=self.WIDTH - 72, justify="center").pack(pady=(6, 14))

        info = self._card(body)
        info.pack(fill=tk.X)
        info.columnconfigure(1, weight=1)
        rows = (("作者", APP_AUTHOR, False),
                ("代码仓库", APP_REPO_LABEL, True),
                ("开源许可", APP_LICENSE, False))
        self._link_label = None
        for r, (key, value, is_link) in enumerate(rows):
            self._label(info, key, "caption", "fg_muted",
                        bg=c["surface"], anchor="w").grid(row=r, column=0, sticky="w", pady=3, padx=(0, 14))
            if is_link:
                link = self._label(info, value, "caption", "accent", bg=c["surface"],
                                   anchor="w", cursor="hand2")
                link.bind("<Button-1>", lambda _e: self.open_repo())
                self._link_font = tkfont.Font(font=self._fonts["caption"])
                self._link_font.configure(underline=True)
                link.configure(font=self._link_font)
                self._link_label = link
                link.grid(row=r, column=1, sticky="w", pady=3)
            else:
                self._label(info, value, "caption", "fg", bg=c["surface"],
                            anchor="w").grid(row=r, column=1, sticky="w", pady=3)

        credit = self._card(body)
        credit.pack(fill=tk.X, pady=(10, 0))
        self._label(credit, "致谢", "heading", "fg", bg=c["surface"], anchor="w").pack(fill=tk.X)
        self._label(credit, PACK_LIBRARY_CREDIT, "body", "fg", bg=c["surface"],
                    anchor="w", justify="left", wraplength=self.WIDTH - 72).pack(fill=tk.X, pady=(5, 0))
        self._label(credit, PACK_LIBRARY_THANKS, "caption", "fg_muted", bg=c["surface"],
                    anchor="w").pack(fill=tk.X, pady=(4, 0))

        # 更新状态与更新说明（初始为空，检查更新后填充）
        self._update_status = tk.Label(body, text="", font=self._fonts["caption"],
                                       bg=c["bg"], fg=c["fg_muted"], anchor="w",
                                       justify="left", wraplength=self.WIDTH - 72)
        self._update_status.pack(fill=tk.X, pady=(10, 0))
        self._update_notes = tk.Label(body, text="", font=self._fonts["caption"],
                                      bg=c["bg"], fg=c["fg_muted"], anchor="w",
                                      justify="left", wraplength=self.WIDTH - 72)
        self._update_notes.pack(fill=tk.X, pady=(4, 0))

        btns = tk.Frame(body, bg=c["bg"])
        btns.pack(fill=tk.X, pady=(16, 0))
        self._btns = btns
        self._close_btn = PillButton(btns, c, self._fonts, text="关闭", command=self.close,
                                     variant="accent", height=32, min_width=88)
        self._close_btn.pack(side=tk.RIGHT)
        self._repo_btn = PillButton(btns, c, self._fonts, text="GitHub 仓库",
                                    command=self.open_repo, variant="secondary", height=32)
        self._repo_btn.pack(side=tk.RIGHT, padx=(0, 8))
        self._download_btn = PillButton(btns, c, self._fonts, text="前往下载",
                                        command=self.open_download, variant="accent", height=32)
        self._check_btn = PillButton(btns, c, self._fonts, text="检查更新",
                                     command=self.check_updates, variant="secondary", height=32)
        self._check_btn.pack(side=tk.LEFT)

        if known_update is not None and getattr(known_update, "has_update", False):
            self._show_update_available(known_update, resize=False)

        self.window.update_idletasks()
        width = max(self.WIDTH, self.window.winfo_reqwidth())
        height = self.window.winfo_reqheight()
        self._center_over(parent, width, height)
        self.window.deiconify()
        try:
            self.window.grab_set()
        except tk.TclError:
            pass
        self._close_btn.focus_set()

    def _center_over(self, parent, width, height):
        try:
            px = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
            py = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
        except tk.TclError:
            px = py = 0
        self.window.geometry(f"{width}x{height}+{max(px, 0)}+{max(py, 0)}")

    def _resize_to_content(self):
        """状态/更新说明改变后按内容高度重新居中，避免文字被截掉。"""
        if self._closed:
            return
        try:
            self.window.update_idletasks()
            width = max(self.WIDTH, self.window.winfo_reqwidth())
            height = self.window.winfo_reqheight()
            self._center_over(self._parent, width, height)
        except (tk.TclError, RuntimeError):
            pass

    # ------------------------------------------------------------------ 行为
    @property
    def texts(self):
        """对话框里展示的静态文本（供测试核对）。"""
        return list(self._texts)

    def alive(self):
        try:
            return not self._closed and bool(self.window.winfo_exists())
        except tk.TclError:
            return False

    def lift(self):
        try:
            self.window.deiconify()
            self.window.lift()
            self.window.focus_force()
            self.window.grab_set()
        except tk.TclError:
            pass

    def open_repo(self):
        try:
            webbrowser.open(APP_REPO)
        except Exception:
            pass

    def open_download(self):
        try:
            webbrowser.open(self._release_url or RELEASES_PAGE)
        except Exception:
            pass

    # ------------------------------------------------------------------ 更新
    def _set_update_status(self, text, kind="muted"):
        color = {
            "muted": self._colors["fg_muted"],
            "ok": self._colors["success"],
            "info": self._colors["accent"],
            "error": self._colors["error"],
        }.get(kind, self._colors["fg_muted"])
        try:
            self._update_status.configure(text=text, fg=color)
        except tk.TclError:
            pass

    @staticmethod
    def _summarize_notes(notes, limit=NOTES_LIMIT):
        lines = []
        for raw in str(notes or "").splitlines():
            line = raw.strip()
            if not line:
                continue
            line = line.lstrip("#").replace("**", "").strip()
            if line.startswith(("- ", "* ")):
                line = "· " + line[2:]
            if line:
                lines.append(line)
        text = " ".join(lines)
        if len(text) > limit:
            text = text[:limit].rstrip() + "…"
        return text

    def _set_download_visible(self, visible):
        if visible == self._download_visible:
            return
        self._download_visible = visible
        if visible:
            self._download_btn.pack(side=tk.RIGHT, padx=(0, 8))
            self._close_btn.variant = "secondary"
        else:
            self._download_btn.pack_forget()
            self._close_btn.variant = "accent"
        try:
            self._close_btn._redraw()
        except (tk.TclError, RuntimeError):
            pass

    def _show_update_available(self, info, resize=True):
        self._release_url = info.release_url or RELEASES_PAGE
        self._set_update_status(
            f"发现新版本 v{info.latest}（当前 v{info.current}），可前往 GitHub 下载。", "info")
        notes = self._summarize_notes(info.notes)
        try:
            self._update_notes.configure(text=(f"更新说明：{notes}" if notes else ""))
        except tk.TclError:
            pass
        self._set_download_visible(True)
        if resize:
            self._resize_to_content()

    def _show_latest(self, info):
        self._release_url = ""
        self._set_update_status(f"已是最新版本 v{info.current}", "ok")
        try:
            self._update_notes.configure(text="")
        except tk.TclError:
            pass
        self._set_download_visible(False)
        self._resize_to_content()

    def check_updates(self):
        """后台检查 GitHub 最新 Release；不会阻塞界面。"""
        if self._checking or self._closed:
            return
        self._checking = True
        self._set_update_status("正在检查更新…", "muted")
        try:
            self._update_notes.configure(text="")
            self._check_btn.set_state(tk.DISABLED)
            self._check_btn.set_text("检查中…")
        except tk.TclError:
            pass
        self._resize_to_content()

        self._update_queue = queue.Queue()

        def worker():
            info, error = None, ""
            try:
                info = self._checker()
            except UpdateError as exc:
                error = str(exc)
            except Exception as exc:  # noqa: BLE001 — 线程里任何异常都要回到 UI 展示
                error = f"检查更新失败：{exc}"
            # 不在工作线程里碰 Tk；交给主线程轮询队列取结果。
            self._update_queue.put((info, error))

        threading.Thread(target=worker, daemon=True, name="filmsheet-about-update").start()
        self.window.after(60, self._poll_update_result)

    def _poll_update_result(self):
        if self._closed:
            return
        try:
            info, error = self._update_queue.get_nowait()
        except queue.Empty:
            try:
                self.window.after(60, self._poll_update_result)
            except (tk.TclError, RuntimeError):
                pass
            return
        self._check_finished(info, error)

    def _check_finished(self, info, error):
        self._checking = False
        if not self.alive():
            return
        try:
            self._check_btn.set_state(tk.NORMAL)
            self._check_btn.set_text("检查更新")
        except tk.TclError:
            return
        if error:
            self._set_update_status(f"检查更新失败：{error}", "error")
            self._resize_to_content()
            return
        if info is None:
            self._set_update_status("检查更新失败：未获取到更新信息", "error")
            self._resize_to_content()
            return
        if info.has_update:
            self._show_update_available(info)
            if self._on_update_found is not None:
                try:
                    self._on_update_found(info)
                except Exception:
                    pass
        else:
            self._show_latest(info)

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self.window.grab_release()
        except tk.TclError:
            pass
        try:
            self.window.destroy()
        except tk.TclError:
            pass

    def _on_destroy(self, event):
        if event.widget is self.window:
            self._closed = True
