# -*- coding: utf-8 -*-
"""Configuration schema for FilmSheet.

Centralizes all configuration field definitions, types, defaults and validation.
This enables future porting to Web/API by providing a single source of truth
for the configuration contract.
"""

from typing import Any

SCHEMA_VERSION = 1

# All valid sub-format values per film format
SUB_FORMATS_135 = ["标准 36×24", "半格 18×24", "方形 24×24", "XPan 65×24"]
SUB_FORMATS_120 = ["645", "66", "67", "68", "69", "612", "617", "624"]

# All valid render styles
RENDER_STYLES = ["lightbox", "contact_sheet"]

# All valid film formats
FILM_FORMATS = ["135", "120"]

# All valid processing modes
PROCESSING_MODES = ["positive", "negative"]

# All valid output formats
OUTPUT_FORMATS = ["PNG", "JPG"]

# All valid perf modes
PERF_MODES = ["Auto", "KS (民用)", "BH (电影)"]

# Thumbnail width bounds -- the single source of truth for every frontend.
#
# The ceiling is a *resource* limit, not an arbitrary number. Rendering happens
# on a 4x supersampled RGBA canvas, so memory scales with the square of the
# width: measured peak RSS for a 6-frame 135 sheet at columns=6 was
# 400px -> 241MB, 800px -> 887MB, 1200px -> 2.9GB, 1600px -> 5.4GB.
# 1200 is the highest value that stays under ~3GB for a typical roll while
# still producing a print-resolution sheet.
#
# Previously three places disagreed (desktop Spinbox 300-1600, API 300-1200,
# FIELD_DEFS with no range at all), so a config file could hold a value the UI
# could not even represent, and validate_config accepted anything including
# negative widths. Both frontends now import these bounds.
THUMB_WIDTH_MIN = 300
THUMB_WIDTH_MAX = 1200

# All valid pack positions
PACK_POSITIONS = ["left", "right"]

# All valid info languages
INFO_LANGS = ["zh", "en"]

# Sub-format is a *cross-field* constraint: its legal values depend on film_format.
# It therefore cannot use the plain "valid" list mechanism in FIELD_DEFS.
SUB_FORMATS_BY_FORMAT: dict[str, list[str]] = {
    "135": SUB_FORMATS_135,
    "120": SUB_FORMATS_120,
}

# Default sub-format per film format, used when a caller omits or blanks it.
DEFAULT_SUB_FORMAT_BY_FORMAT: dict[str, str] = {
    "135": SUB_FORMATS_135[0],
    "120": "66",
}


def default_sub_format(film_format: str) -> str:
    """Return the default sub-format for *film_format* (falls back to 135's)."""
    return DEFAULT_SUB_FORMAT_BY_FORMAT.get(film_format, SUB_FORMATS_135[0])


# Field definitions: {key: {"type": ..., "default": ..., "range": ...}}
FIELD_DEFS: dict[str, dict[str, Any]] = {
    # Basic
    'input_folder':    {"type": "string", "default": ""},
    'output_file':     {"type": "string", "default": "filmsheet_output.jpg"},

    # Parameters
    'thumb_width':     {"type": "int",    "default": 400, "range": (THUMB_WIDTH_MIN, THUMB_WIDTH_MAX)},
    'spacing':         {"type": "int",    "default": 20},
    'columns':         {"type": "int",    "default": 6,    "range": (1, 99)},
    'force_landscape': {"type": "bool",   "default": True},
    'edge_text':       {"type": "string", "default": ""},

    # Output
    'output_format':   {"type": "string", "default": "JPG", "valid": OUTPUT_FORMATS},
    'quality':         {"type": "int",    "default": 95,    "range": (1, 100)},

    # Film format
    'film_format':     {"type": "string", "default": "135", "valid": FILM_FORMATS},
    'sub_format':      {"type": "string", "default": "标准 36×24"},
    'info_lang':       {"type": "string", "default": "en",  "valid": INFO_LANGS},

    # Pack image
    'pack_image':      {"type": "string", "default": ""},
    # Optional installed catalogue ID; takes precedence when explicitly set.
    'pack_preset':     {"type": "string", "default": "", "valid": ["", "01-agfa",
        "02-fomapan", "03-fomapan", "04-fomapan", "05-ilford", "06-ilford",
        "07-ilford", "08-ilford", "09-ilford", "10-ilford", "11-kodak",
        "12-kodak", "13-kodak", "14-kodak", "15-kodak", "16-kodak", "17-kodak",
        "18-kodak", "19-kodak", "20-kodak", "21-kodak", "22-kodak", "23-kodak",
        "24-kodak", "25-kodak", "26-kodak", "27-kodak", "28-kodak", "29-kodak",
        "30-kodak", "31-kodak", "32-kodak", "33-kodak", "34-kodak", "35-kodak",
        "36-kodak", "37-harman", "38-harman", "39-shanghai", "40-lucky",
        "41-lucky", "42-lucky", "43-kentmere", "44-kentmere", "45-kentmere",
        "46-fujifilm", "47-fujifilm", "48-fujifilm", "49-fujifilm", "50-fujifilm",
        "51-fujifilm", "52-fujifilm", "53-fujifilm", "54-fujifilm", "55-orwo",
        "56-orwo"]},
    'pack_position':   {"type": "string", "default": "left", "valid": PACK_POSITIONS},
    'pack_border_stroke': {"type": "bool", "default": True},
    'render_style':    {"type": "string", "default": "lightbox", "valid": RENDER_STYLES},
    'pack_size':       {"type": "int",    "default": 80,    "range": (10, 100)},

    # Processing
    'processing_mode': {"type": "string", "default": "positive", "valid": PROCESSING_MODES},
    'perf_mode':       {"type": "string", "default": "Auto", "valid": PERF_MODES},

    # Info fields
    'info_roll':       {"type": "string", "default": ""},
    'info_camera':     {"type": "string", "default": ""},
    'info_film':       {"type": "string", "default": ""},
    'info_shoot_date': {"type": "string", "default": ""},
    'info_dev_date':   {"type": "string", "default": ""},
    'info_proc':       {"type": "string", "default": ""},
    'info_lab':        {"type": "string", "default": ""},
    'info_scanner':    {"type": "string", "default": ""},

    # Batch / watermark
    'batch_export_enabled': {"type": "bool", "default": False},
    'signature':       {"type": "string", "default": ""},

    # Single photo mode enhancements
    'perf_symmetry': {"type": "int", "default": 0, "range": (-10, 10)},
    'edge_text_offset': {"type": "int", "default": 0, "range": (-20, 20)},
    'edge_text_opacity': {"type": "int", "default": 100, "range": (0, 100)},
    'single_photo_show_extra': {"type": "bool", "default": False},
}

# Output path is computed, not stored in config
COMPUTED_FIELDS = {'output_path'}


def validate_config(cfg: dict) -> tuple[bool, list[str]]:
    """Validate a config dict against FIELD_DEFS.

    Returns (is_valid, list_of_error_messages).
    """
    errors: list[str] = []
    for key, defs in FIELD_DEFS.items():
        val = cfg.get(key)
        if val is None:
            continue

        if "valid" in defs and val not in defs["valid"]:
            errors.append(f"'{key}' invalid value '{val}', must be one of {defs['valid']}")

        if defs["type"] == "int" and "range" in defs:
            lo, hi = defs["range"]
            if not (lo <= val <= hi):
                errors.append(f"'{key}' value {val} out of range [{lo}, {hi}]")

        if defs["type"] == "bool" and not isinstance(val, bool):
            errors.append(f"'{key}' must be boolean, got {type(val).__name__}")

        if defs["type"] == "string" and not isinstance(val, str):
            errors.append(f"'{key}' must be string, got {type(val).__name__}")

    errors.extend(_validate_sub_format(cfg))

    return len(errors) == 0, errors


def _validate_sub_format(cfg: dict) -> list[str]:
    """Validate sub_format against the chosen film_format.

    The legal sub-formats differ per format (135 uses 36×24-style names, 120 uses
    frame numbers), so this cannot live in FIELD_DEFS. Without this check an
    unknown value silently falls back to a default ratio inside image_pipeline,
    producing a wrong-aspect sheet with no error.
    """
    film_format = cfg.get("film_format", "135")
    sub_format = cfg.get("sub_format")

    # film_format itself is already checked against FILM_FORMATS; don't pile on.
    if film_format not in SUB_FORMATS_BY_FORMAT:
        return []
    if sub_format is None or sub_format == "":
        return []  # blank means "use the format default"

    allowed = SUB_FORMATS_BY_FORMAT[film_format]
    if sub_format not in allowed:
        return [
            f"'sub_format' invalid value '{sub_format}' for film_format "
            f"'{film_format}', must be one of {allowed}"
        ]
    return []


def sanitize_config(cfg: dict) -> dict:
    """Apply defaults for missing fields and coerce types.

    Returns a new config dict with all known fields populated.
    """
    # sub_format's default is film-format dependent, so it must be resolved
    # *before* the generic FIELD_DEFS pass -- otherwise a missing sub_format
    # picks up 135's default regardless of film_format.
    film_format = cfg.get("film_format") or FIELD_DEFS["film_format"]["default"]
    if not cfg.get("sub_format"):
        cfg = {**cfg, "sub_format": default_sub_format(film_format)}

    result = {}
    for key, defs in FIELD_DEFS.items():
        val = cfg.get(key)
        if val is None:
            result[key] = defs["default"]
        else:
            result[key] = val

    return result
