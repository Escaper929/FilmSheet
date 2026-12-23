# -*- coding: utf-8 -*-
"""Offline gallery for the supplied original film packaging artwork.

The gallery is a native scrollable Tk view. Scrolling never rebuilds the
thumbnails, changes the JPEG bytes, or crosses the network — all originals
are decoded once when the dialog opens, and the grid is only rebuilt when the
search query actually changes which items match.
"""
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from processor.pack_library import film_packs, pack_image


def pack_matches(item, query: str) -> bool:
    terms = query.casefold().split()
    haystack = " ".join((item["brand"], item["model"], item.get("aliases", ""))).casefold()
    return all(term in haystack for term in terms)


def pack_label(item) -> str:
    return f"{item['brand']} {item['model']}"


class PackLibraryDialog:
    """Native scrollable picker; click a card to select, apply to confirm."""
    COLS = 4
    CARD_W = 162
    CARD_H = 226
    GAP = 8
    THUMB = 146
    RESPONSIVE_MIN = 535
    # Height of the list area at the default (760x770) dialog size.
    VIEWPORT_H = 493

    def __init__(self, parent, submit, selected_id=None, colors=None):
        # The app passes its active theme palette (App.colors); a bare Tk root
        # (tests) or an older caller gets the light defaults below.
        colors = dict(colors or getattr(parent, "colors", None) or {})
        self._colors = {
            "surface": colors.get("surface", "#FFFFFF"),
            "card": colors.get("card", colors.get("surface", "#FFFFFF")),
            "fg": colors.get("fg", "#1D1D1F"),
            "fg_muted": colors.get("fg_muted", "#68686D"),
            "accent": colors.get("accent", "#0071E3"),
            "border": colors.get("border", "#D8D8DE"),
        }
        # The dialog is a separate Toplevel, so it does not inherit the main
        # window's theme by itself.  Define dialog-local ttk styles (prefix
        # Gallery) from the caller's colors and use them on every widget;
        # configure() on the shared TEntry.TButton.TFrame classes would bleed
        # into the main window and ignore its own theme.
        style = ttk.Style(parent)
        style.configure("Gallery.TEntry", fieldbackground=self._colors["surface"],
                        foreground=self._colors["fg"], bordercolor=self._colors["border"],
                        lightcolor=self._colors["border"], darkcolor=self._colors["border"],
                        insertcolor=self._colors["fg"])
        style.map("Gallery.TEntry", fieldbackground=[("readonly", self._colors["surface"])],
                  background=[("active", self._colors["card"])])
        style.configure("GalleryCard.TFrame", background=self._colors["surface"])
        style.configure("GalleryMuted.TLabel", background=self._colors["surface"],
                        foreground=self._colors["fg_muted"])
        style.configure("GalleryTitle.TLabel", background=self._colors["surface"],
                        foreground=self._colors["fg"])
        style.configure("Gallery.TButton", background=self._colors["card"],
                        foreground=self._colors["fg"], bordercolor=self._colors["border"])
        style.map("Gallery.TButton",
                  background=[("active", self._colors["border"]), ("pressed", self._colors["border"])],
                  foreground=[("disabled", self._colors["fg_muted"])])
        self._submit = submit
        self.selected = selected_id if pack_image(selected_id) else None
        self._items = list(film_packs())
        self._matches = self._items[:]
        self._thumbnails = self._load_thumbnails()
        self._closed = False
        self._closing = False
        self._tiles = {}
        self._photos = {}
        self._all_images = []
        self._canvas_tiles = {}
        self._wrappers = {}
        self._updating = False
        self._cols = self.COLS
        self._grid_height = 0

        self.window = tk.Toplevel(parent)
        self.window.withdraw()
        self.window.title("胶卷包装图库 · 菲页")
        self._surface = self._colors["surface"]
        self._accent = self._colors["accent"]
        self._selected_surface = "#E9F2FF" if self._surface.upper() in ("#FFFFFF", "#FFF", "WHITE") else "#33485F"
        self.window.configure(bg=self._surface)
        self.window.geometry("760x770")
        self.window.minsize(600, 515)
        self.window.transient(parent)
        self.window.protocol("WM_DELETE_WINDOW", self.close)

        card = ttk.Frame(self.window, padding=(20, 16), style="GalleryCard.TFrame")
        card.pack(fill=tk.BOTH, expand=True)
        card.columnconfigure(0, weight=1)
        card.rowconfigure(2, weight=1)
        self.top = card
        ttk.Label(card, text="胶卷包装图库", style="GalleryTitle.TLabel").grid(row=0, column=0, sticky=tk.W)
        ttk.Button(card, text="关闭", command=self.close, style="Gallery.TButton").grid(row=0, column=1, sticky=tk.E)
        intro = ttk.Label(card, text="搜索品牌或型号；在列表里上下滚动查看全部包装图，点选后再使用所选包装图。也可上传自己的图片。",
                          style="GalleryMuted.TLabel", wraplength=690)
        intro.grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(6, 10))
        body = ttk.Frame(card, style="GalleryCard.TFrame")
        body.grid(row=2, column=0, columnspan=2, sticky=tk.NSEW)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(3, weight=1)
        self.body = body
        self.query = tk.StringVar()
        self.query.trace_add("write", self._on_query_changed)
        self.entry = ttk.Entry(body, textvariable=self.query, style="Gallery.TEntry")
        self.entry.grid(row=0, column=0, sticky=tk.EW, pady=(0, 6))
        self.count = ttk.Label(body, style="GalleryMuted.TLabel")
        self.count.grid(row=1, column=0, sticky=tk.W, pady=(0, 7))
        self.details = ttk.Label(body, style="GalleryMuted.TLabel", wraplength=620)
        self.details.grid(row=2, column=0, sticky=tk.W, pady=(2, 8))

        # One canvas owns the grid. Cards are native child widgets placed with
        # canvas.create_window, so the canvas class's wheel binding matches
        # with the pointer anywhere over a card (Tk routes wheel events to the
        # widget under the pointer, which then walks up to the canvas).
        self._viewport = tk.Canvas(body, bg=self._surface, height=self.VIEWPORT_H,
                                   highlightthickness=0, takefocus=1, yscrollincrement=28,
                                   borderwidth=0)
        self._viewport.grid(row=3, column=0, sticky=tk.NSEW)
        self._scroll = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self._viewport.yview)
        self._scroll.grid(row=3, column=1, sticky=(tk.N, tk.S))
        self._viewport.configure(yscrollcommand=self._scroll.set)
        self.grid = self._viewport
        self._canvas = self._viewport
        self.apply_btn = ttk.Button(body, text="使用所选包装图", command=self.apply, style="Gallery.TButton")
        self.apply_btn.grid(row=4, column=1, sticky=tk.E, pady=(10, 0))

        self._viewport.bind('<Configure>', self._on_configure)
        self._viewport.bind('<Enter>', lambda _e: self._viewport.focus_set())
        self._viewport.bind('<Prior>', lambda _e: self._page(-1))
        self._viewport.bind('<Next>', lambda _e: self._page(1))
        self._viewport.bind('<Home>', lambda _e: self._go_start())
        self._viewport.bind('<End>', lambda _e: self._go_end())
        self._viewport.bind('<Up>', lambda _e: self._move(-self._cols))
        self._viewport.bind('<Down>', lambda _e: self._move(self._cols))
        self._viewport.bind('<Left>', lambda _e: self._move(-1))
        self._viewport.bind('<Right>', lambda _e: self._move(1))
        # Wheel scrolling is driven by a private bind tag rather than a
        # binding on the Canvas widget or the Canvas class: Tk sends a wheel
        # event to the widget under the pointer, and over the grid that
        # widget is a card Label or its PhotoImage area, whose bindtags walk
        # up to the Toplevel instead of the Canvas.  The tag sits right after
        # each widget's own name (cards are added when they are built), so a
        # single wheel gesture scrolls the list once wherever the pointer is.
        # Binding the Canvas class instead would hijack unrelated canvases.
        self._wheel_tag = f"PackLibraryWheel{id(self)}"
        for sequence in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            self.window.bind_class(self._wheel_tag, sequence, self._on_wheel_in_this_dialog)
        for widget in (self.entry, self.count, self.details, self._scroll, self._viewport):
            self._add_wheel_tag(widget)
        self.window.bind('<Escape>', lambda _e: self.close())
        self.window.bind('<Return>', self._on_return)
        for sequence in ('<Up>', '<Down>', '<Left>', '<Right>'):
            self.window.bind(sequence, self._on_key)

        width = max(620, self._viewport_width()) + 68
        height = min(770, max(535, parent.winfo_height() + 200))
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
        y = parent.winfo_rooty() + max(32, (parent.winfo_height() - height) // 2)
        self.window.geometry(f"{width}x{height}+{x}+{y}")
        self.window.update_idletasks()
        self._fit_columns()
        self.window.deiconify()
        # Build the grid now, not in after_idle: callers get a ready dialog,
        # and the widget tree is laid out before the first paint (no flash).
        self._show_grid()
        self.window.update_idletasks()
        self._layout_tiles()
        self.window.after_idle(self._shown)

    # ------------------------------------------------------------------ setup
    @staticmethod
    def _load_thumbnails():
        """Decode and scale every artwork once; sizes never change afterwards."""
        raw = {}
        for item in film_packs():
            pid = item['id']
            try:
                source_path = pack_image(pid)
                if source_path is None:
                    raise OSError('Pack artwork missing')
                with Image.open(source_path) as img:
                    thumbnail = img.convert('RGB')
                    thumbnail.thumbnail((PackLibraryDialog.THUMB, PackLibraryDialog.THUMB),
                                        Image.Resampling.LANCZOS)
                raw[pid] = thumbnail
            except (OSError, ValueError, TypeError, AttributeError):
                raw[pid] = None
        return raw

    def _shown(self):
        if self._closed or not self.window.winfo_exists():
            return
        try:
            self.window.grab_set()
            self._viewport.focus_set()
        except tk.TclError:
            pass
        if self._fit_columns():
            self._layout_tiles()

    def _viewport_width(self):
        columns = max(1, min(self.COLS, (min(760, max(620, self.window.winfo_width())) - 68 + self.GAP)
                            // (self.CARD_W + self.GAP)))
        return columns * self.CARD_W + (columns - 1) * self.GAP

    # ---------------------------------------------------------------- scrolling
    def _add_wheel_tag(self, widget):
        """Insert the private wheel tag right after the widget's own name."""
        tags = widget.bindtags()
        if self._wheel_tag not in tags:
            widget.bindtags((tags[0], self._wheel_tag, *tags[1:]))
        return widget

    def _on_wheel_in_this_dialog(self, event):
        """Wheel handler on the private bind tag shared by this dialog's widgets.

        Tk picks the widget under the pointer (often a card Label or its
        PhotoImage area), so a binding on the Canvas widget alone never fired
        over the cards.  The tag is inserted into every widget's bindtags
        right after its own name; the Toplevel check keeps the shared class
        binding from ever acting on another window.
        """
        try:
            if event.widget.winfo_toplevel() is not self.window:
                return
            return self._mousewheel(event)
        except (tk.TclError, AttributeError):
            pass

    def _mousewheel(self, event):
        """Wheel/trackpad scroll for every platform Tk supports.

        - X11: Button-4/5 arrive in event.num instead of MouseWheel.
        - Windows: delta is a multiple of 120 per notch.
        - macOS: delta is a small count (often 1–5) per notch; scrolling down
          is negative.  Dividing by 120 there gives zero and the list appears
          frozen, which was the bug.
        """
        if getattr(event, 'num', 0) in (4, 5):
            # X11 sends Button-4/5 instead of MouseWheel.
            self._scroll_units(-1 if event.num == 4 else 1)
            return 'break'
        delta = getattr(event, 'delta', 0)
        if not delta:
            return 'break'
        if _is_aqua(self.window):
            # macOS: event.delta is a small integer, typically ±1..±5 per
            # wheel notch (inverted: positive scrolls up).  The old code
            # divided by 120, int() made every notch zero and the list never
            # moved; use the sign for one unit per event instead.
            self._scroll_units(-1 if delta > 0 else 1)
        else:
            # Windows/X11: 120 units per notch; keep proportional for
            # fine-grained trackpads.
            units = int(-delta / 120)
            if units == 0:
                units = -1 if delta > 0 else 1
            self._scroll_units(units)
        return 'break'

    def _scroll_units(self, units):
        if not self._scrollable():
            return 'break'
        self._viewport.yview_scroll(units, 'units')
        return 'break'

    def _scrollable(self):
        """True when the grid is taller than the visible list area."""
        return self._grid_height > max(1, self._viewport.winfo_height())

    def _page(self, direction):
        """PageUp/PageDown by one viewport minus one row of overlap."""
        self._scroll_by_pixels(direction * max(1, self._viewport.winfo_height() - 40))
        return 'break'

    def _go_start(self):
        self._viewport.yview_moveto(0.0)
        return 'break'

    def _go_end(self):
        if self._scrollable():
            self._viewport.yview_moveto(1.0)
        return 'break'

    def _scroll_by_pixels(self, dy):
        """Move the view by a pixel offset, independent of scrollregion units."""
        if self._grid_height <= self._viewport.winfo_height():
            return
        top = self._viewport.canvasy(0)
        target = max(0.0, min(self._grid_height - self._viewport.winfo_height(), top + dy))
        self._viewport.yview_moveto(target / self._grid_height)

    # ------------------------------------------------------------------ layout
    def _on_configure(self, _event=None):
        if self._closed or self._updating or not self.window.winfo_exists():
            return
        width = self._viewport.winfo_width()
        if width < 10:
            return
        changed = self._fit_columns()
        if changed or getattr(self, '_shown_once', False):
            self._layout_tiles()

    def _fit_columns(self):
        """Recalculate the column count from the canvas's own width (not the
        dialog width, and not from a sibling frame); returns True on change."""
        if self._closed or self._updating or not self.window.winfo_exists():
            return False
        width = self._viewport.winfo_width()
        if width < 10:
            return False
        columns = min(self.COLS, max(3, (width + self.GAP) // (self.CARD_W + self.GAP)))
        if columns == self._cols:
            return False
        self._cols = columns
        return True

    def _show_grid(self):
        """Initial/filter rebuild: recreate the tiles for the current matches."""
        if self._closed or not self.window.winfo_exists():
            return
        self._updating = True
        try:
            for tile in self._tiles.values():
                wrapper = getattr(tile, '_wrapper', None)
                (wrapper or tile).destroy()
            self._tiles = {}
            self._photos = {}
            self._all_images = []
            self._canvas_tiles = {}
            self._wrappers = {}
            self._viewport.delete("pack-tile")
            ids = [item['id'] for item in self._matches]
            if self.selected not in ids:
                self.selected = ids[0] if ids else None
            self.count.configure(text=f"{len(self._matches)} 款包装" if self._matches else "没有匹配的包装，试试品牌、型号或其他关键词")
            columns = self._cols
            # All thumbnails are already decoded once in __init__; only their
            # Tk photo objects are created here.
            for item in self._matches:
                pid = item['id']
                photo = None
                thumb = self._thumbnails.get(pid)
                if thumb is not None:
                    try:
                        photo = ImageTk.PhotoImage(thumb, master=self.window)
                        self._photos[pid] = photo
                        self._all_images.append(photo)
                    except (tk.TclError, RuntimeError):
                        photo = None
                # A 2px wrapper frame around the card is the selection border.
                # Changing only plain background colours on selection avoids the
                # macOS Tk Label highlight-ring remnants that used to leave an
                # L-shaped blue mark across the artwork.
                wrapper = tk.Frame(self._viewport, bg=self._surface, bd=0,
                                   highlightthickness=0, padx=2, pady=2)
                label_opts = dict(
                    image=photo, compound='top',
                    text=pack_label(item) if photo else '图片不可用\n' + item['source_file'],
                    wraplength=self.CARD_W - 20, justify='center', anchor='center',
                    bd=1, relief='solid', highlightthickness=0, cursor='hand2',
                    fg=self._text, bg=self._surface, pady=3,
                )
                if photo is not None:
                    # Label 带图片时 width/height 才是像素；没有图片时是字符/行数，
                    # 148×218 个字符会把卡片撑成几千像素、内容被挤出可视区。
                    label_opts.update(width=self.CARD_W - 14, height=self.CARD_H - 8)
                else:
                    wrapper.configure(width=self.CARD_W, height=self.CARD_H)
                    wrapper.pack_propagate(False)
                tile = tk.Label(wrapper, **label_opts)
                tile.pack(fill=tk.BOTH, expand=True)
                tile._pack_id = pid
                tile._wrapper = wrapper
                tile.bind('<Button-1>', lambda _e, key=pid: self._pick(key))
                tile.bind('<Double-Button-1>', lambda _e, key=pid: self._pick(key, True))
                self._add_wheel_tag(tile)
                self._add_wheel_tag(wrapper)
                self._tiles[pid] = tile
                self._wrappers[pid] = wrapper
            self._layout_tiles()
            self._style_cards()
            self._details()
            # Size the dialog once from the measured chrome height.
            if not getattr(self, '_sized', False):
                self.window.update_idletasks()
                extra = self.window.winfo_height() - self._viewport.winfo_height()
                if extra > 0:
                    wanted = max(self.RESPONSIVE_MIN, min(770, extra + self.VIEWPORT_H))
                    self.window.geometry(f'{self.window.winfo_width()}x{wanted}')
                    self._sized = True
            self._viewport.yview_moveto(0.0)
            self._shown_once = True
        finally:
            self._updating = False

    def _layout_tiles(self):
        """Arrange the current tiles in the canvas and publish scrollregion."""
        if self._closed or not self.window.winfo_exists():
            return
        if not self._matches:
            self._grid_height = 0
            self._viewport.configure(scrollregion=(0, 0, 1, 1))
            return
        columns = self._cols
        gap_inner = self.GAP // 2
        row_h = self.CARD_H + 10
        grid_w = columns * self.CARD_W + (columns - 1) * self.GAP
        rows = (len(self._matches) + columns - 1) // columns
        content_h = rows * row_h + 10
        for i, item in enumerate(self._matches):
            pid = item['id']
            tile = self._tiles.get(pid)
            if tile is None:
                continue
            x = gap_inner + (i % columns) * (self.CARD_W + self.GAP)
            y = gap_inner + (i // columns) * row_h
            host = getattr(tile, '_wrapper', None) or tile
            if pid in self._canvas_tiles:
                self._viewport.coords(self._canvas_tiles[pid], x, y)
            else:
                self._canvas_tiles[pid] = self._viewport.create_window(
                    x, y, window=host, anchor='nw', tags="pack-tile")
        self._grid_height = max(self.VIEWPORT_H, content_h)
        # Keep the scrollregion's x extent at least the canvas width: a
        # narrower region makes yview fractions inconsistent with pixels.
        canvas_w = max(grid_w + self.GAP, self._viewport.winfo_width() or 0)
        self._viewport.configure(scrollregion=(0, 0, canvas_w, self._grid_height))
        # Never leave the view past the end after a filter, resize, or when
        # the new content became shorter than what was scrolled.
        try:
            first, last = self._viewport.yview()
        except tk.TclError:
            return
        if first < 0.0 or last > 1.0001:
            self._viewport.yview_moveto(0.0)

    @property
    def _text(self):
        if self._surface.upper() in ('#FFFFFF', '#FFF', 'WHITE'):
            return '#1D1D1F'
        return '#E6E9ED'

    def _style_cards(self):
        """Apply selection chrome.

        Each card is a wrapper Frame whose padding shows as the selection
        border; the selected wrapper turns accent colour and its card gets
        the selected surface.  Only plain colour fills are reconfigured — a
        Label highlight ring recoloured in place leaves L-shaped remnants on
        top of the photo with macOS Tk.
        """
        for pid, tile in self._tiles.items():
            wrapper = getattr(tile, '_wrapper', None)
            selected = pid == self.selected
            tile.configure(bg=self._selected_surface if selected else self._surface)
            if wrapper is not None:
                wrapper.configure(bg=self._accent if selected else self._surface)

    def _details(self):
        selected = next((i for i in self._items if i['id'] == self.selected), None)
        self.apply_btn.state(['!disabled' if selected and self.selected in self._tiles else 'disabled'])
        if selected:
            self.details.configure(text=f"{pack_label(selected)}  ·  {selected['width']} × {selected['height']} px · "
                f"原始文件：{selected['source_file']}（第 {selected['source_row']} / {len(self._items)} 张）")
        else:
            self.details.configure(text='')

    # ---------------------------------------------------------------- selection
    def select(self, pack_id):
        if pack_id not in self._tiles:
            return
        self.selected = pack_id
        self._style_cards()
        self._details()

    def _pick(self, pack_id, apply=False):
        self.select(pack_id)
        if apply:
            self.apply()

    def _on_key(self, event):
        """Arrow keys move the selection, except while editing the search box
        (there arrows move the text cursor)."""
        if self.window.focus_get() is self.entry:
            return
        step = {'Up': -self._cols, 'Down': self._cols, 'Left': -1, 'Right': 1}[event.keysym]
        return self._move(step)

    def _move(self, step):
        ids = [item['id'] for item in self._matches]
        if not ids:
            return 'break'
        current = ids.index(self.selected) if self.selected in ids else 0
        if step in (-self._cols, self._cols):
            # Up/down stay in the same column and clamp at the ends rather than
            # wrapping sideways into the adjacent column.
            col = current % self._cols
            row = current // self._cols
            last_row = (len(ids) - 1) // self._cols
            row = max(0, min(last_row, row + (1 if step > 0 else -1)))
            n = min(len(ids) - 1, row * self._cols + col)
        else:
            n = max(0, min(len(ids) - 1, current + step))
        pid = ids[n]
        self.select(pid)
        self._ensure_visible(n)
        return 'break'

    def _ensure_visible(self, index):
        row = index // self._cols
        row_h = self.CARD_H + 10
        top = self._viewport.canvasy(0)
        viewport_h = max(1, self._viewport.winfo_height())
        row_top = row * row_h
        row_bottom = row_top + row_h
        if row_top < top:
            self._scroll_by_pixels(row_top - top)
        elif row_bottom > top + viewport_h:
            self._scroll_by_pixels(row_bottom - (top + viewport_h))

    def _on_query_changed(self, *_args):
        if self._closed:
            return
        matches = [item for item in self._items if pack_matches(item, self.query.get())]
        if [item['id'] for item in matches] == [item['id'] for item in self._matches]:
            return
        self._matches = matches
        self._show_grid()

    def _on_return(self, _event=None):
        if self.window.focus_get() is not self.entry and self.selected:
            self.apply()

    def apply(self):
        if self.selected in self._tiles and self._submit(self.selected):
            self.close()

    def close(self):
        if self._closing:
            return
        self._closing = True
        self._closed = True
        try:
            self.window.grab_release()
        except tk.TclError:
            pass
        if self.window.winfo_exists():
            self.window.destroy()


def _is_aqua(window):
    """True on macOS's Aqua Tk, whose wheel delta is a small notch count."""
    try:
        return window.tk.call('tk', 'windowingsystem') == 'aqua'
    except tk.TclError:
        return False
