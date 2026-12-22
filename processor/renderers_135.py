# -*- coding: utf-8 -*-
"""135 film strip renderer — supports perforations, sub-formats, edge text."""

import math
import random
import time
from PIL import Image, ImageDraw

from .renderer import BaseRenderer


class Renderer135(BaseRenderer):
    """Render a 135 film strip layout with physical perforations and edge text."""

    FORMAT_NAME = "135"

    def __init__(self, config, processor, images, status_callback=None,
                 progress_callback=None, is_preview=False):
        super().__init__(config, processor, images, status_callback,
                         progress_callback, is_preview)
        # Sub-format configs: (width_mm, height_mm, perforations_per_frame)
        self.sub_format_configs = {
            "标准 36×24": (36, 24, 8),
            "半格 18×24": (18, 24, 4),
            "方形 24×24": (24, 24, 5),
            "XPan 65×24": (65, 24, 14),
        }

    def compute_layout(self):
        thumb_w = self.config['thumb_width']
        spacing = int(self.config['spacing'] * thumb_w / 400)
        cols = self.config['columns']
        if self.config.get('single_photo_mode', False):
            cols = 1
            # In single-photo mode, set spacing to 0 to avoid gaps between perforations
            # and the image edge horizontally.
            spacing = 0
        # The first multi-photo row reserves two frame positions as film lead.
        # Account for those slots so a full 72-image input does not silently
        # drop its final two frames.
        rows = (1 if cols == 1 else math.ceil((len(self.images) + 2) / cols))

        sub_format = self.config.get('sub_format', '标准 36×24')
        frame_w_mm, frame_h_mm, perfs_per_frame = self.sub_format_configs.get(
            sub_format, (36, 24, 8))

        scale_factor = thumb_w / frame_w_mm

        # Use standard strip height for multi-photo and single-photo modes
        # (compact vertical layout can be a separate feature option)
        strip_h = int(35.0 * scale_factor)
        bag_gap = int(50 * thumb_w / 400)

        base_scale = thumb_w / 400.0
        common = self._calc_common_layout(
            thumb_w, spacing, cols, rows, strip_h, bag_gap, base_scale)

        frame_w_px = int(frame_w_mm * scale_factor)

        # Perforation type (needed for layout and _draw_performations fallback)
        perf_type = self.engine.determine_perf_type(
            self.config.get('info_film', ''),
            self.config.get('perf_mode', 'Auto'))

        # Single-column mode or single_photo_mode: adjust perforation count
        # based on sub-format, and adjust layout for single-photo mode.
        if cols == 1 or self.config.get('single_photo_mode', False):
            frame_w_mm, frame_h_mm, num_perfs = self.sub_format_configs.get(
                sub_format, (36, 24, 8))
            # XPan needs more perforations due to wider format
            if sub_format == "XPan 65×24":
                num_perfs = 14
            common['_single_photo'] = True
            common['_num_perfs'] = num_perfs  # Store for perforation drawing

            # In single-photo mode, adjust layout for symmetric, compact film strip
            if self.config.get('single_photo_mode', False):
                show_extra = self.config.get('single_photo_show_extra', False)
                margin_per_side = 10  # pixels of black film base on each side

                if show_extra:
                    # When showing extra elements, keep normal layout
                    # but if there's no info, apply symmetric top/bottom margins for balance
                    if common.get('info_height', 0) == 0:
                        sym_margin = int(25 * common['base_scale'])  # symmetric margin top and bottom
                        common['top_margin'] = sym_margin
                        common['bottom_margin'] = sym_margin
                        common['top_area_height'] = sym_margin + int(65 * common['base_scale'])
                    # Do NOT override total_w/content_w/side_margin to allow room for info block
                else:
                    # Remove top/bottom margins to show only the film strip (no extra whitespace)
                    common['total_w'] = frame_w_px + 2 * margin_per_side
                    common['content_w'] = frame_w_px
                    common['side_margin'] = margin_per_side
                    common['top_area_height'] = 0
                    common['bottom_margin'] = 0
                    common['top_margin'] = 0
                    # Recalculate total height: should be just the strip height for single row
                    common['total_h'] = common['strip_h']

        # Calculate frame_top_offset to center image vertically in the film strip
        # This uses the standard offset based on 35mm film width and 24mm image height.
        frame_h_px = int(frame_h_mm * scale_factor)
        frame_top_offset_px = int((35.0 - frame_h_mm) / 2.0 * scale_factor)

        # 135-specific layout values
        common.update({
            'frame_w_mm': frame_w_mm, 'frame_h_mm': frame_h_mm,
            'perfs_per_frame': perfs_per_frame,
            'scale_factor': scale_factor,
            'strip_h': strip_h, 'bag_gap': bag_gap,
            'base_scale': base_scale,
            # Perforation dimensions
            'perf_center_offset_px': int((2.01 + 2.794 / 2.0) * scale_factor),
            'frame_top_offset_px': frame_top_offset_px,
            'frame_h_px': frame_h_px,
            'frame_w_px': frame_w_px,
            'perf_h_px': int(2.794 * scale_factor),
            'perf_w_ks_px': int(1.981 * scale_factor),
            'perf_w_bh_px': int(1.854 * scale_factor),
            'perf_r_px': int(0.508 * scale_factor),
            'bh_cd_px': int(0.35 * scale_factor),
            'perf_type': perf_type,
            'pitch_px': int(self.engine.get_perf_pitch(perf_type) * scale_factor),
        })
        return common

    def render(self):
        """Override to skip pack image, info block, and watermark in single-photo mode
        unless single_photo_show_extra is enabled.
        """
        layout = self.compute_layout()
        canvas, draw, layout = self._build_canvas(layout)

        single_photo = layout.get('_single_photo', False)
        show_extra = self.config.get('single_photo_show_extra', False)

        # Only draw pack/image/info/watermark in single-photo mode if show_extra is True
        # Ordinary one-column sheets (API and multi-frame film strips) still
        # take packaging, labels and signatures. Only the compact single-photo
        # layout suppresses them unless explicitly requested.
        compact_single = self.config.get('single_photo_mode', False)
        api_compact = single_photo and self.config.get("output_path") is None
        if not api_compact and (not compact_single or show_extra):
            self._draw_pack_image(canvas, layout)
            self._draw_info_block(canvas, layout)

        result = self._draw_strips(canvas, layout)
        if result == "已取消":
            return "已取消"

        if not compact_single or show_extra:
            self._draw_watermark(canvas, layout)
        if api_compact:
            # One web photo fills the compact frame, hiding the header where
            # packaging normally lives. Place the original as a small print in
            # the upper-right blank area, leaving the scanned photo untouched.
            pack = layout.get("pack_img")
            if pack is not None:
                w, h = pack.size
                max_side = max(1, min(canvas.width // 4, int(layout["strip_h"] * .45)))
                factor = min(1.0, max_side / max(w, h))
                tile = pack.resize((max(1, round(w * factor)), max(1, round(h * factor))), Image.LANCZOS)
                offset = max(2, min(canvas.size) // 64)
                px = max(offset, canvas.width - tile.width - offset)
                py = offset
                # Keep the picture's ratio and preserve the user's original.
                frame_color = self.colors.get("pack_border", "#989898")
                canvas.paste(tile, (px, py))
                ImageDraw.Draw(canvas).rectangle((px - 1, py - 1, px + tile.width, py + tile.height), outline=frame_color, width=1)

        canvas = self._downscale_if_aa(canvas, layout)

        if self.is_preview or not self.config.get("output_path"):
            return canvas

        self._save_output(canvas)
        return "success"

    def draw_strip_decoration(self, draw, layout, row, y1, y2, img_idx, aa_scale=1):
        """Draw perforations and centered edge text for 135 strip rows.

        In single-photo mode the edge text is rendered once, centered above
        the image instead of scattered along the top edge.
        """
        is_single = layout.get('_single_photo', False)
        if is_single:
            self._draw_single_photo_decor(draw, layout, row, y1, y2, img_idx, aa_scale)
        else:
            self._draw_multi_photo_decor(draw, layout, row, y1, y2, img_idx, aa_scale)

    def _draw_multi_photo_decor(self, draw, layout, row, y1, y2, img_idx, scale):
        """Original decoration logic: perforations + scattered edge text."""
        # Draw perforations
        self._draw_perforations(draw, layout, y1, y2, scale)

        edge_info = self.processor._generate_edge_text()
        font_size = int(16 * layout['thumb_w'] / 400 * 0.85) * scale
        font = self._load_font(font_size)
        if not font:
            return

        color = self.colors["text_color"]
        margin = int(40 * layout['base_scale']) * scale
        total_w = layout['big_total_w']
        offset_range = int(0.08 * total_w)

        # --- Top edge: random positions, brand + film type ---
        render_seed = int(time.time()) ^ (row * 7919 + img_idx)
        rng = random.Random(render_seed)
        num_occurrences = rng.choice([2, 3, 4])

        if num_occurrences == 2:
            base_ratios = [0.25, 0.75]
        elif num_occurrences == 3:
            base_ratios = [0.18, 0.50, 0.82]
        else:
            base_ratios = [0.12, 0.38, 0.62, 0.88]

        selected_x = []
        for ratio in base_ratios:
            base_x = margin + int(ratio * (total_w - 2 * margin))
            offset = rng.randint(-offset_range, offset_range)
            x = max(margin, min(total_w - margin, base_x + offset))
            selected_x.append(x)
        selected_x.sort()

        edge_y_offset = int(0.9 * layout['scale_factor']) * scale
        edge_y_top = y1 + edge_y_offset

        # Pre-compose top-line once per row (same for all occurrences in this row)
        top_parts = [edge_info["brand"]]
        if edge_info["film_type"]:
            top_parts.append(edge_info["film_type"])
        top_line = "  ".join(top_parts)

        for x_pos in selected_x:
            draw.text((x_pos, edge_y_top), top_line, fill=color, font=font, anchor="mm")

        # --- Bottom edge: fixed at image centers + separator triangles ---
        edge_y_bottom = y2 - edge_y_offset

        side_margin = layout['side_margin'] * scale
        spacing = layout['spacing'] * scale
        frame_w = layout['frame_w_px'] * scale
        # Head margin: skip ~2 frames on the first row (film lead-head simulation).
        # Single-column layout must not skip — otherwise range(2, 1) is empty.
        start_col = 2 if row == 0 and layout['cols'] > 1 else 0
        cols = layout['cols']

        # Collect image center X positions for this row
        image_centers = []
        col_idx = start_col
        cur_img = img_idx
        for c in range(start_col, cols):
            if cur_img >= len(self.images):
                break
            cx = side_margin + spacing + c * (frame_w + spacing) + frame_w // 2
            image_centers.append((cx, cur_img + 1))
            cur_img += 1
            col_idx += 1

        # Cache number widths to avoid repeated textbbox calls
        number_widths = {}
        def _num_w(n_str):
            if n_str not in number_widths:
                bbox = draw.textbbox((0, 0), n_str, font=font)
                number_widths[n_str] = bbox[2] - bbox[0]
            return number_widths[n_str]

        # Draw numbered text at each image center
        for cx, num in image_centers:
            num_str = str(num)
            nw = _num_w(num_str)
            # Place number centered at cx
            draw.text((cx - nw // 2, edge_y_bottom), num_str, fill=color, font=font, anchor="mm")
            # Triangle right after the number, proportional to number width
            gap = 25
            self.processor._draw_triangle(
                draw, cx - nw // 2 + nw + gap, edge_y_bottom, font_size * 0.7, color
            )

        # Draw separator triangles between adjacent images
        for i in range(len(image_centers) - 1):
            cx1, _ = image_centers[i]
            cx2, _ = image_centers[i + 1]
            sep_x = (cx1 + cx2) // 2
            self.processor._draw_triangle(
                draw, sep_x, edge_y_bottom, font_size * 0.6, color
            )

    def _draw_single_photo_decor(self, draw, layout, row, y1, y2, img_idx, scale):
        """Single-photo decoration: perforations + centered top/bottom edge text.

        Bottom edge: a random number (1-40) centered above the image, plus a small
        triangle to its right — mirroring the multi-photo style.
        """
        # Draw perforations (full width)
        self._draw_perforations(draw, layout, y1, y2, scale)

        edge_info = self.processor._generate_edge_text()
        font_size = int(16 * layout['thumb_w'] / 400 * 0.85) * scale
        font = self._load_font(font_size)
        if not font:
            return

        color = self.colors["text_color"]
        edge_y_offset = int(0.9 * layout['scale_factor']) * scale

        # --- Top edge: centered brand + film type ---
        top_parts = [edge_info["brand"]]
        if edge_info["film_type"]:
            top_parts.append(edge_info["film_type"])
        top_line = "  ".join(top_parts)

        if top_line:
            font_top = self._load_font(int(font_size * 0.9))
            edge_y_top = y1 + edge_y_offset

            total_w = layout['big_total_w']
            x_center = total_w // 2

            draw.text((x_center, edge_y_top), top_line, fill=color, font=font_top, anchor="mm")

        # --- Bottom edge: random number (1-40) + triangle, centered under image ---
        edge_y_bottom = y2 - edge_y_offset

        side_margin = layout['side_margin'] * scale
        spacing = layout['spacing'] * scale
        frame_w = layout['frame_w_px'] * scale
        # In single-photo mode, image is centered in the film strip; use that same center
        cols = layout.get('cols', 1)
        if cols == 1:
            # Use total width for centering to align with perforations
            total_width = layout['big_total_w']
            cx = int(total_width / 2)
        else:
            cx = side_margin + spacing + frame_w // 2

        # Random number between 1 and 40
        render_seed = int(time.time()) ^ (row * 7919 + img_idx)
        rng = random.Random(render_seed)
        number = rng.randint(1, 40)
        num_str = str(number)

        bbox = draw.textbbox((0, 0), num_str, font=font)
        nw = bbox[2] - bbox[0]
        draw.text((cx - nw // 2, edge_y_bottom), num_str, fill=color, font=font, anchor="mm")
        # Triangle right after the number
        gap = 25
        self.processor._draw_triangle(
            draw, cx - nw // 2 + nw + gap, edge_y_bottom, font_size * 0.7, color
        )

    def _draw_perforations(self, draw, layout, y1, y2, scale):
        """Draw perforations along top and bottom of a strip."""
        perf_fill = self.colors["perf_fill"]
        perf_type = self.engine.determine_perf_type(
            self.config.get('info_film', ''),
            self.config.get('perf_mode', 'Auto'))

        pitch_px = layout['pitch_px'] * scale
        perf_center_offset = layout['perf_center_offset_px'] * scale
        perf_h = layout['perf_h_px'] * scale

        # Use custom side gap for multi-photo mode; single-photo uses center-aligned.
        is_single = layout.get('_single_photo', False)
        big_total_w = layout['big_total_w']

        if is_single:
            # For single-photo mode, place perforations evenly within the film strip area
            # (from side_margin to side_margin + content_width), with equal margins on both sides.
            pitch_px_aa = int(pitch_px)
            num_perfs = layout.get('_num_perfs', 10)
            content_width = layout['content_w'] * scale
            side_margin_val = layout['side_margin'] * scale
            # Calculate symmetric spacing within content area
            total_span = (num_perfs - 1) * pitch_px_aa
            gap_exact = (content_width - total_span) / 2.0
            gap_left = int(round(gap_exact))
            # Perforation centers start from side_margin + gap_left
            perf_cx_positions = [side_margin_val + gap_left + i * pitch_px_aa for i in range(num_perfs)]
        else:
            gap = int(25 * scale)
            perf_cx_positions = list(range(gap, big_total_w - gap, int(pitch_px)))

        if perf_type == "KS":
            perf_w = layout['perf_w_ks_px'] * scale
            perf_r = layout['perf_r_px'] * scale
            for x in perf_cx_positions:
                for cy in (y1 + perf_center_offset, y2 - perf_center_offset):
                    draw.rounded_rectangle(
                        [x - perf_w // 2, cy - perf_h // 2,
                         x + perf_w // 2, cy + perf_h // 2],
                        radius=perf_r, fill=perf_fill)
        else:
            perf_w = layout['perf_w_bh_px'] * scale
            cd = layout['bh_cd_px'] * scale
            for x in perf_cx_positions:
                for cy in (y1 + perf_center_offset, y2 - perf_center_offset):
                    draw.rectangle(
                        [x - perf_w // 2, cy - perf_h // 2 + cd,
                         x + perf_w // 2, cy + perf_h // 2 - cd],
                        fill=perf_fill)
                    draw.ellipse(
                        [x - perf_w // 2, cy - perf_h // 2,
                         x + perf_w // 2, cy - perf_h // 2 + 2 * cd],
                        fill=perf_fill)
                    draw.ellipse(
                        [x - perf_w // 2, cy + perf_h // 2 - 2 * cd,
                         x + perf_w // 2, cy + perf_h // 2],
                        fill=perf_fill)

    def _place_images_in_row(self, canvas, layout, row, y1, y2, img_idx, scale):
        """Place images for a 135 strip row."""
        side_margin = layout['side_margin'] * scale
        spacing = layout['spacing'] * scale
        frame_w = layout['frame_w_px'] * scale
        frame_h = layout['frame_h_px'] * scale
        frame_top_offset = layout['frame_top_offset_px'] * scale

        # In single-photo mode, center the image on the film strip so that the gap
        # from each outermost perforation to the image edge is equal (symmetric).
        cols = layout['cols']
        if cols == 1:
            # Center image on the film strip using total canvas width
            total_width = layout['big_total_w']
            frame_w = layout['frame_w_px'] * scale
            x_pos = int((total_width - frame_w) / 2)
            y_img_top = y1 + frame_top_offset
            placed_img = self.processor.cover_resize_crop(
                self.images[img_idx], frame_w, frame_h)
            canvas.paste(placed_img, (x_pos, int(y_img_top)))
            img_idx += 1
        else:
            start_col = 2 if row == 0 else 0
            for col in range(start_col, cols):
                if img_idx >= len(self.images):
                    break
                x_pos = side_margin + spacing + col * (frame_w + spacing)
                y_img_top = y1 + frame_top_offset
                placed_img = self.processor.cover_resize_crop(
                    self.images[img_idx], frame_w, frame_h)
                canvas.paste(placed_img, (int(x_pos), int(y_img_top)))
                img_idx += 1

    @property
    def engine(self):
        return self.processor.engine
