"""Camera gate geometry (no Blender import, so it can be tested anywhere)."""
from __future__ import annotations

import math


def gate_fov(lens: float, aspect: float, sensor=36.0):
    """Horizontal/vertical tangents for an aspect ratio, anchored to the 16:9 composition.

    Taller gates keep the 16:9 width and see more height; wider gates keep the 16:9 height and see
    more width. Subject scale and perspective therefore never change between formats.
    """
    tx = sensor / 2 / lens; ty = tx * 9 / 16
    if aspect >= 16 / 9:
        return ty * aspect, ty
    if aspect >= 1.2:
        return tx, tx / aspect
    side = math.sqrt(tx * ty) * 1.12                        # vertical deliverables: re-frame on the subject
    return side * math.sqrt(aspect), side / math.sqrt(aspect)
