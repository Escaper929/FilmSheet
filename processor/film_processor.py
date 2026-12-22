# -*- coding: utf-8 -*-

import logging

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from PIL import Image

from engine.film_engine import Strict135FilmEngine
from utils.helpers import (
    STYLE_COLORS, LABEL_MAP, INFO_LAYOUT, NO_COLON_FIELDS, is_image_file
)
from .renderers_135 import Renderer135
from .renderers_120 import Renderer120
from .pack_library import selected_pack_image
from .config_schema import validate_config, sanitize_config
from .filename_utils import generate_output_filename
from .edge_text import generate_edge_text as _generate_edge_text_pure
from .image_pipeline import (
    process_135_image as _process_135_image,
    process_120_image as _process_120_image,
    cover_resize_crop as _cover_resize_crop,
)

class FilmProcessor:
    def __init__(self, config, on_done=None):
        self.config = config
        # Keep both batch style passes and archive callbacks bound to the same
        # built-in resource. Do not edit the caller's config/custom path.
        bundled_pack = selected_pack_image(config)
        if isinstance(config.get("pack_preset"), str) and config["pack_preset"] and bundled_pack:
            self.config = {**config, "pack_image": str(bundled_pack), "pack_preset": ""}
        # 可选回调 (config, outputs) -> None，渲染成功后触发。
        # 银盐册靠它记录「这卷拍了多少张、产物在哪」；不传就完全不触发，
        # 现有调用方（api/main.py、测试、脚本）行为不变。
        self.on_done = on_done
        self._max_workers = min(4, os.cpu_count() or 1)
        self.is_cancelled = False
        self.engine = Strict135FilmEngine(dpi=300)
    # ------------------------------------------------------------------
    # Shared rendering helpers
    # ------------------------------------------------------------------

    def _compute_info_height(self, thumb_w, base_scale, pack_img):
        """Compute total height needed for the info area."""
        has_info = any(
            v for row in INFO_LAYOUT
            for k in row if k and (v := self.config.get(f'info_{k}', ''))
        )
        lang = self.config.get('info_lang', 'en')
        label_idx = 0 if lang == 'zh' else 1
        info_data = {key: self.config.get(f'info_{key}', '') for key in LABEL_MAP}
        active_rows = sum(1 for row in INFO_LAYOUT if any(info_data.get(k, '') for k in row if k))
        info_font_size = int(34 * thumb_w / 400) if thumb_w > 200 else int(34 * base_scale)
        info_line_height = int(52 * thumb_w / 400) if thumb_w > 200 else int(52 * base_scale)
        info_top_padding = int(20 * thumb_w / 400) if thumb_w > 200 else int(20 * base_scale)
        info_bottom_padding = int(15 * thumb_w / 400) if thumb_w > 200 else int(15 * base_scale)

        ih = 0
        if has_info and active_rows > 0:
            ih = info_top_padding + active_rows * info_line_height + info_bottom_padding
        if pack_img and ih == 0:
            ih = int(140 * thumb_w / 400) if thumb_w > 200 else int(140 * base_scale)
        return ih, info_font_size, info_line_height, info_top_padding, info_bottom_padding, info_data, label_idx, has_info

    def _draw_info_block(self, draw, font_main, colors, text_area_left, text_area_right,
                         top_margin, info_top_padding, info_line_height, base_scale, thumb_w):
        """Render the info labels + values on the canvas. Returns (label_idx, slot_widths)."""
        lang = self.config.get('info_lang', 'en')
        label_idx = 0 if lang == 'zh' else 1
        info_data = {key: self.config.get(f'info_{key}', '') for key in LABEL_MAP}

        col_gap = int(40 * thumb_w / 400) if thumb_w > 200 else int(40 * base_scale)
        num_cols = max(len(row) for row in INFO_LAYOUT)
        slot_widths = [0] * num_cols

        # --- Phase 1: Measure all text widths once via textbbox -------------------
        measured_texts = {}  # text -> width (cached to avoid repeated textbbox calls)
        def _text_w(text):
            if text not in measured_texts:
                bbox = draw.textbbox((0, 0), text, font=font_main)
                measured_texts[text] = bbox[2] - bbox[0]
            return measured_texts[text]

        for row_keys in INFO_LAYOUT:
            for col_idx, key in enumerate(row_keys):
                if key is None:
                    continue
                lbl = LABEL_MAP[key][label_idx]
                val = info_data.get(key, '')
                if key in NO_COLON_FIELDS:
                    full_text = f"{lbl} {val}" if val else lbl
                else:
                    full_text = f"{lbl}: {val}" if val else f"{lbl}: "
                text_w = _text_w(full_text)
                slot_widths[col_idx] = max(slot_widths[col_idx], text_w + col_gap)

        total_slot_w = sum(slot_widths)
        available_w = text_area_right - text_area_left
        if total_slot_w > available_w and total_slot_w > 0:
            scale_factor = available_w / total_slot_w
            slot_widths = [int(sw * scale_factor) for sw in slot_widths]

        # --- Phase 2: Render (reuse cached widths where possible) -----------------
        rendered_row = 0
        for r_idx, row_keys in enumerate(INFO_LAYOUT):
            if not any(info_data.get(k, '') for k in row_keys if k):
                continue
            abs_y = top_margin + info_top_padding + rendered_row * info_line_height
            abs_x = text_area_left
            for col_idx, key in enumerate(row_keys):
                if key is None:
                    abs_x += slot_widths[col_idx]
                    continue
                lbl = LABEL_MAP[key][label_idx]
                val = info_data.get(key, '')
                if key in NO_COLON_FIELDS:
                    draw.text((abs_x, abs_y), lbl, fill=colors["info_label_color"], font=font_main)
                    if val:
                        lbl_bbox = draw.textbbox((0, 0), lbl, font=font_main)
                        val_x = abs_x + (lbl_bbox[2] - lbl_bbox[0]) + int(8 * thumb_w / 400) if thumb_w > 200 else int(8 * base_scale)
                        draw.text((val_x, abs_y), val, fill=colors["info_text_color"], font=font_main)
                else:
                    label_str = f"{lbl}: "
                    draw.text((abs_x, abs_y), label_str, fill=colors["info_label_color"], font=font_main)
                    if val:
                        lbl_bbox = draw.textbbox((0, 0), label_str, font=font_main)
                        val_x = abs_x + (lbl_bbox[2] - lbl_bbox[0])
                        draw.text((val_x, abs_y), val, fill=colors["info_text_color"], font=font_main)
                abs_x += slot_widths[col_idx]
            rendered_row += 1
        return label_idx, slot_widths

    def _generate_edge_text(self):
        """Build edge text from info_film field or use custom text.

        Delegates to the pure function for brand/type mapping.
        """
        custom = self.config.get('edge_text', '').strip()
        info_film = self.config.get('info_film', '').strip()
        return _generate_edge_text_pure(info_film, custom)

    # _draw_edge_text_on_strip removed: dead code (never called, referenced undefined `font_size`).
    # Edge text is drawn directly in renderers_135.py / renderers_120.py draw_strip_decoration().

    def _draw_triangle(self, draw, cx, cy, size, color):
        """Draw a left-pointing isosceles triangle with 30° apex angle.

        Apex at left (cx, cy), pointing left. Base angles are 75°.
        """
        import math
        # 30° apex → half-angle = 15°
        half_angle_rad = math.radians(15)
        # Triangle width (from tip to base center)
        tri_w = size * math.cos(half_angle_rad)
        # Half height of base
        tri_h = size * math.sin(half_angle_rad)

        # Points: tip (left), top-right, bottom-right
        pts = [
            (cx - tri_w, cy),           # tip (left)
            (cx + tri_w * 0.1, cy - tri_h),   # top-right
            (cx + tri_w * 0.1, cy + tri_h),   # bottom-right
        ]
        draw.polygon(pts, fill=color)

    # ------------------------------------------------------------------
    # Image processing
    # ------------------------------------------------------------------

    def cancel(self):
        self.is_cancelled = True

    # ------------------------------------------------------------------
    # 归档回写
    # ------------------------------------------------------------------

    def _notify_done(self, config: dict, frame_count: int, output_specs: list):
        """渲染成功后通知外部（银盐册）。

        这里刻意包了try/except：归档是附加功能，写盘失败、目录无权限、
        数据格式问题都不该让用户已经拿到的图「变成失败」。失败只记日志。
        """
        if self.on_done is None:
            return
        outputs = []
        for path, style in output_specs:
            if not path:
                continue
            w = h = 0
            try:
                with Image.open(path) as im:
                    w, h = im.size
            except Exception:
                pass          # 拿不到尺寸不致命，档案里存0即可
            outputs.append({"path": path, "style": style,
                            "width": w, "height": h})
        payload = dict(config)
        payload["frame_count"] = frame_count
        try:
            self.on_done(payload, outputs)
        except Exception as e:
            logging.getLogger(__name__).warning("归档回写失败（不影响出图）: %s", e)

    def _succeed(self, config: dict, frame_count: int,
                 output_specs: list = None) -> str:
        """所有成功路径的统一出口：先归档，再返回 success。"""
        self._notify_done(config, frame_count, output_specs or [])
        return "success"

    def cover_resize_crop(self, img, target_w, target_h):
        """Delegate to image_pipeline for future portability."""
        return _cover_resize_crop(img, target_w, target_h)

    def process_single_image(self, filepath, thumb_width):
        """Delegate to image_pipeline for future portability."""
        return _process_135_image(
            filepath, thumb_width,
            self.config.get('processing_mode', 'positive'),
            self.config.get('force_landscape', True)
        )

    def _process_120_image(self, filepath, sub_format, thumb_width):
        """Delegate to image_pipeline for future portability."""
        return _process_120_image(
            filepath, sub_format, thumb_width,
            self.config.get('processing_mode', 'positive'),
            self.config.get('force_landscape', True)
        )

    def _resolve_image_list(self):
        """Return (file_list, error_msg) from either single_image_path or input_folder."""
        import json
        # Only use single_image_path if single_photo_mode is explicitly enabled
        if self.config.get('single_photo_mode', False):
            single = self.config.get('single_image_path', '')
            if single:
                # Try to parse as JSON first (for multiple file selection)
                try:
                    files = json.loads(single)
                    if isinstance(files, list):
                        # Filter out only existing files
                        files = [f for f in files if os.path.isfile(f)]
                        if files:
                            return sorted(files), None
                except Exception as e:
                    self._logger.warning("Failed to parse single_image_path: %s", e)
                    pass  # Fall back to treating as single file path
                # Fallback: treat as single file path string
                if isinstance(single, str) and os.path.isfile(single):
                    return [single], None
            # In single-photo mode with no valid single_image_path, return empty error
            return [], "请选择有效的单张照片！"
        # Normal multi-photo mode: use folder
        folder = self.config.get('input_folder', '')
        if not folder or not os.path.isdir(folder):
            return [], "请输入有效的图片来源！"
        files = sorted([
            os.path.join(folder, f)
            for f in os.listdir(folder)
            if is_image_file(f)
        ])
        if not files:
            return [], "文件夹中没有图片。"
        return files, None

    def run(self, status_callback, progress_callback):
        # Validate and sanitize config
        is_valid, errors = validate_config(self.config)
        if not is_valid:
            return f"配置错误: {'; '.join(errors)}"

        sanitized = sanitize_config(self.config)
        config = dict(sanitized)
        config.update(self.config)  # Preserve user-set values

        # Generate output filename
        output_file = config.get('output_file', 'filmsheet_output.jpg')
        default_names = {'filmsheet_output.jpg', 'filmsheet_output.png', 'filmsheet_output.jpeg'}
        if output_file.strip() in default_names:
            new_path = generate_output_filename(
                output_file,
                config.get('info_roll', ''),
                config.get('info_camera', ''),
                config.get('info_film', ''),
                config.get('info_shoot_date', ''),
                os.path.dirname(config.get('output_path', '.')),
            )
            # Only update output_path if the new path actually has a directory
            if '/' in new_path or os.sep in new_path or os.path.dirname(new_path):
                config['output_path'] = new_path

        files, err = self._resolve_image_list()
        if err:
            return f"错误：{err}"

        try:
            is_120 = (config['film_format'] == "120")
            batch_enabled = config.get('batch_export_enabled', False)
            single_photo_mode = config.get('single_photo_mode', False)

            # Single-photo mode: compress layout to one column so canvas
            # is only as wide as the frame itself
            if len(files) == 1 and single_photo_mode:
                config['columns'] = 1

            # ---- 图片预处理（只做一次） ----
            processed_imgs = self._process_images(files, is_120, total_files=len(files),
                                                  config=config,
                                                  status_callback=status_callback,
                                                  progress_callback=progress_callback)
            if processed_imgs is None:
                return "已取消"
            if not processed_imgs:
                return "错误：所有图片处理失败。"

            # ---- 渲染 ----
            # Handle single-photo batch export: render each image as a separate film strip
            if single_photo_mode and len(files) > 1:
                # Single-photo batch: each image gets its own output
                results = []
                specs = []          # 实际产物 (path, style)，供归档回写
                styles = [config.get('render_style', 'lightbox')] if not batch_enabled else list(STYLE_COLORS.keys())

                for img_idx, img in enumerate(processed_imgs):
                    if self.is_cancelled:
                        return "已取消"

                    # Update progress
                    total_steps = len(styles) if batch_enabled else 1
                    base_pct = 50 + (img_idx / len(processed_imgs)) * 40

                    for style_idx, style in enumerate(styles):
                        if self.is_cancelled:
                            return "已取消"

                        batch_config = dict(config)
                        batch_config['render_style'] = style
                        batch_config['single_photo_mode'] = True  # Ensure single-photo mode is set
                        batch_config['output_no_open'] = True  # Skip auto-open folder during batch single-photo export

                        # Generate output filename for this image
                        output_file = config.get('output_file', 'filmsheet_output.jpg')
                        base_name = os.path.splitext(output_file)[0]
                        ext = output_file.lower().split('.')[-1] if '.' in output_file else 'jpg'
                        # Add style suffix when batch exporting multiple styles
                        style_suffix = f"_{'light' if style == 'lightbox' else 'contact'}" if batch_enabled else ""
                        output_name = f"{base_name}_single{style_suffix}_{img_idx + 1}.{ext}"
                        output_path = os.path.join(os.path.dirname(config.get('output_path', '.')), output_name)
                        batch_config['output_path'] = output_path

                        # Create a processor for this single image
                        single_img = [img]
                        batch_proc = FilmProcessor(batch_config)
                        batch_proc.images = single_img
                        batch_proc.is_cancelled = self.is_cancelled

                        # Progress callback for this image
                        def single_status(msg):
                            status_callback(msg)
                        def single_progress(val, msg):
                            progress_callback(min(base_pct + (style_idx / total_steps) * 10, 100), f"单张渲染[{style}]: {msg}")

                        if not is_120:
                            result = batch_proc._render_135(single_img, single_status, single_progress)
                        else:
                            result = batch_proc._render_120(single_img, single_status, single_progress)
                        results.append(result)
                        if result == "success":
                            specs.append((batch_config['output_path'], style))

                if all(r == "success" for r in results):
                    return self._succeed(config, len(files), specs)
                elif "已取消" in results:
                    return "已取消"
                else:
                    return "; ".join(r for r in results if r != "success")

            # Normal multi-photo or single-image rendering
            if batch_enabled:
                styles = list(STYLE_COLORS.keys())
            else:
                styles = [config.get('render_style', 'lightbox')]

            results = []
            specs = []
            for style_idx, style in enumerate(styles):
                if self.is_cancelled:
                    return "已取消"

                batch_config = dict(config)
                batch_config['render_style'] = style

                out_path = batch_config['output_path']
                # Only append style suffix when batch rendering multiple styles
                if batch_enabled and len(styles) > 1:
                    name, ext = os.path.splitext(out_path)
                    batch_config['output_path'] = f"{name}_{style}{ext}"

                batch_proc = FilmProcessor(batch_config)
                batch_proc.images = processed_imgs if hasattr(self, 'images') else []
                batch_proc.is_cancelled = self.is_cancelled

                if batch_enabled and len(styles) > 1:
                    start_pct = 50 + style_idx * (50 // len(styles))
                    end_pct = 50 + (style_idx + 1) * (50 // len(styles))

                    def batch_sc(msg):
                        status_callback(msg)
                    def batch_pc(val, msg):
                        adjusted = start_pct + int((val - 50) * (end_pct - start_pct) / 50) if end_pct > start_pct else val
                        progress_callback(min(adjusted, 100), f"渲染[{style}]: {msg}")

                    result = batch_proc._render_135(processed_imgs, batch_sc, batch_pc) if not is_120 \
                             else batch_proc._render_120(processed_imgs, batch_sc, batch_pc)
                else:
                    result = batch_proc._render_135(processed_imgs, status_callback, progress_callback) if not is_120 \
                             else batch_proc._render_120(processed_imgs, status_callback, progress_callback)

                results.append(result)
                if result == "success":
                    specs.append((batch_config['output_path'], style))

            if all(r == "success" for r in results):
                return self._succeed(config, len(files), specs)
            elif "已取消" in results:
                return "已取消"
            else:
                return "; ".join(r for r in results if r != "success")

        except Exception as e:
            return f"错误: {str(e)}"

    def _process_images(self, files, is_120, total_files, config, status_callback, progress_callback):
        """Process images (crop/resize) and return list of PIL Images."""
        cfg = config
        if is_120:
            thumb_w = cfg['thumb_width']
            processing_mode = cfg.get('processing_mode', 'positive')
            force_landscape = cfg.get('force_landscape', True)
            status_callback("正在处理图片...")
            executor = ThreadPoolExecutor(max_workers=self._max_workers)
            try:
                future_to_index = {}
                for index, f in enumerate(files):
                    future = executor.submit(
                        _process_120_image, f, cfg.get('sub_format', '66'), thumb_w,
                        processing_mode, force_landscape
                    )
                    future_to_index[future] = index
                imgs_by_index = [None] * len(files)
                for i, future in enumerate(as_completed(future_to_index)):
                    if self.is_cancelled:
                        for pending in future_to_index:
                            pending.cancel()
                        return None
                    img = future.result()
                    if img is not None:
                        imgs_by_index[future_to_index[future]] = img
                    progress_callback(int((i + 1) / total_files * 50), f"处理图片: {i+1}/{total_files}")
            finally:
                executor.shutdown(wait=not self.is_cancelled, cancel_futures=self.is_cancelled)
            return [img for img in imgs_by_index if img is not None]
        else:
            thumb_w = cfg['thumb_width']
            processing_mode = cfg.get('processing_mode', 'positive')
            force_landscape = cfg.get('force_landscape', True)
            status_callback("正在处理图片...")
            executor = ThreadPoolExecutor(max_workers=self._max_workers)
            try:
                future_to_index = {
                    executor.submit(_process_135_image, f, thumb_w, processing_mode, force_landscape, cfg.get('sub_format', '标准 36×24')): index
                    for index, f in enumerate(files)
                }
                imgs_by_index = [None] * len(files)
                for i, future in enumerate(as_completed(future_to_index)):
                    if self.is_cancelled:
                        for pending in future_to_index:
                            pending.cancel()
                        return None
                    img = future.result()
                    if img is not None:
                        imgs_by_index[future_to_index[future]] = img
                    progress_callback(int((i + 1) / total_files * 50), f"处理图片: {i+1}/{total_files}")
            finally:
                executor.shutdown(wait=not self.is_cancelled, cancel_futures=self.is_cancelled)
            return [img for img in imgs_by_index if img is not None]

    def _render_135(self, images, status_callback, progress_callback):
        """使用物理级 135 引擎渲染（支持多种子画幅）"""
        renderer = Renderer135(
            self.config, self, images,
            status_callback=status_callback,
            progress_callback=progress_callback,
            is_preview=False)
        return renderer.render()

    def render_preview(self):
        """快速预览渲染，不保存文件，返回 PIL Image 对象。"""
        try:
            files, err = self._resolve_image_list()
            if err:
                return None, err

            # Single-photo mode: compress layout to one column so canvas
            # is only as wide as the frame itself (same as run()).
            if len(files) == 1 and self.config.get('single_photo_mode', False):
                self.config['columns'] = 1

            is_120 = (self.config['film_format'] == "120")

            if is_120:
                executor = ThreadPoolExecutor(max_workers=self._max_workers)
                try:
                    future_to_index = {
                        executor.submit(self._process_120_image, f, self.config['sub_format'], 80): index
                        for index, f in enumerate(files)
                    }
                    imgs_by_index = [None] * len(files)
                    for future in as_completed(future_to_index):
                        if self.is_cancelled:
                            for pending in future_to_index:
                                pending.cancel()
                            return None, "已取消"
                        img = future.result()
                        if img is not None:
                            imgs_by_index[future_to_index[future]] = img
                finally:
                    executor.shutdown(wait=not self.is_cancelled, cancel_futures=self.is_cancelled)
                processed_imgs = [img for img in imgs_by_index if img is not None]
                if not processed_imgs:
                    return None, "所有图片处理失败"
                return self._render_preview_120(processed_imgs), None
            else:
                executor = ThreadPoolExecutor(max_workers=self._max_workers)
                try:
                    future_to_index = {
                        executor.submit(self.process_single_image, f, 80): index
                        for index, f in enumerate(files)
                    }
                    imgs_by_index = [None] * len(files)
                    for future in as_completed(future_to_index):
                        if self.is_cancelled:
                            for pending in future_to_index:
                                pending.cancel()
                            return None, "已取消"
                        img = future.result()
                        if img is not None:
                            imgs_by_index[future_to_index[future]] = img
                finally:
                    executor.shutdown(wait=not self.is_cancelled, cancel_futures=self.is_cancelled)
                processed_imgs = [img for img in imgs_by_index if img is not None]
                if not processed_imgs:
                    return None, "所有图片处理失败"
                return self._render_preview_135(processed_imgs), None
        except Exception as e:
            return None, str(e)

    def _render_preview_135(self, images):
        """Lightweight 135 preview render, no AA, no save, no folder open."""
        renderer = Renderer135(
            self.config, self, images,
            status_callback=lambda _: None,
            progress_callback=lambda *_: None,
            is_preview=True)
        return renderer.render()

    def _render_preview_120(self, images):
        """Lightweight 120 preview render, no AA, no save, no folder open."""
        renderer = Renderer120(
            self.config, self, images,
            status_callback=lambda _: None,
            progress_callback=lambda *_: None,
            is_preview=True)
        return renderer.render()

    def _render_120(self, images, status_callback, progress_callback):
        renderer = Renderer120(
            self.config, self, images,
            status_callback=status_callback,
            progress_callback=progress_callback,
            is_preview=False)
        return renderer.render()
