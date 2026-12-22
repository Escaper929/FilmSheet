# -*- coding: utf-8 -*-
"""Thin wrappers for API/headless rendering using the shared renderer classes.

These functions accept pre-processed PIL Images + a config dict,
and return a rendered PIL Image — no file I/O.
Used by api/main.py to replace inline renderers.
"""

from .renderers_135 import Renderer135
from .renderers_120 import Renderer120
from .renderer_stub import FilmProcessorStub
from .pack_library import selected_pack_image


def _api_config(config):
    # Match the desktop's resolved path without altering the caller's config.
    if config.get("pack_preset"):
        prepared = config.copy()
        selected = selected_pack_image(config)
        if selected is None:
            return None
        prepared["pack_image"] = str(selected)
        return prepared
    return config.copy()


def render_135(images, config, is_preview=False):
    """Render a 135 film sheet and return a PIL Image."""
    config = _api_config(config)
    if config is None:
        return None
    stub = FilmProcessorStub(config)
    renderer = Renderer135(
        config, stub, images,
        status_callback=lambda _: None,
        progress_callback=lambda *_: None,
        is_preview=is_preview,
    )
    return renderer.render()


def render_120(images, config, is_preview=False):
    """Render a 120 film sheet and return a PIL Image."""
    config = _api_config(config)
    if config is None:
        return None
    stub = FilmProcessorStub(config)
    renderer = Renderer120(
        config, stub, images,
        status_callback=lambda _: None,
        progress_callback=lambda *_: None,
        is_preview=is_preview,
    )
    return renderer.render()
