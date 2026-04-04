"""Geometry helpers: IoU and point-in-polygon for association and tripwire."""

from __future__ import annotations

from typing import Iterable, Sequence, Tuple

import cv2
import numpy as np

BBox = Tuple[float, float, float, float]


def iou_xyxy(a: BBox, b: BBox) -> float:
    """Intersection-over-union for axis-aligned boxes ``(x1,y1,x2,y2)``."""
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    inter_x1 = max(ax1, bx1)
    inter_y1 = max(ay1, by1)
    inter_x2 = min(ax2, bx2)
    inter_y2 = min(ay2, by2)
    iw = max(0.0, inter_x2 - inter_x1)
    ih = max(0.0, inter_y2 - inter_y1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return float(inter / union) if union > 0 else 0.0


def bbox_center(box: BBox) -> Tuple[float, float]:
    x1, y1, x2, y2 = box
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0


def point_inside_polygon(
    point: Tuple[float, float],
    polygon_xy: Sequence[Sequence[float]],
) -> bool:
    """
    Return True if ``point`` is inside or on the edge of ``polygon_xy``.

    Uses ``cv2.pointPolygonTest`` (positive = inside, zero = on edge).
    """
    if len(polygon_xy) < 3:
        return False
    cnt = np.array(polygon_xy, dtype=np.float32).reshape(-1, 1, 2)
    res = cv2.pointPolygonTest(cnt, (float(point[0]), float(point[1])), False)
    return res >= 0
