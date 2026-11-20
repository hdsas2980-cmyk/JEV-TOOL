"""Deterministic text-coordinate ordering; never use OCR list order as a field link."""

from __future__ import annotations

import math
import re
from statistics import median

from PIL import Image

from jev_workspace.core.domain.models import OcrLine


def text_angle(lines: list[OcrLine]) -> float:
    slopes = []
    for line in lines:
        if not line.box or len(line.box) != 4:
            continue
        dx = line.box[1][0] - line.box[0][0]
        dy = line.box[1][1] - line.box[0][1]
        if dx > 0 and abs(dy / dx) < 0.35:
            slopes.append(math.atan2(dy, dx))
    return median(slopes) if slopes else 0.0


def bounds(line: OcrLine, angle: float = 0.0) -> tuple[float, float, float, float]:
    c, s = math.cos(angle), math.sin(angle)
    points = [(x * c + y * s, -x * s + y * c) for x, y in line.box or ()]
    return (
        min(x for x, _ in points),
        min(y for _, y in points),
        max(x for x, _ in points),
        max(y for _, y in points),
    )


def upright(image: Image.Image, lines: list[OcrLine]) -> tuple[Image.Image, list[OcrLine]]:
    """Correct 180-degree card order using two semantic anchors, reusing OCR text."""
    positioned = [line for line in lines if line.box]
    lower = [line for line in positioned if re.search(r"\d{17}[0-9Xx]", line.text)]
    upper = [line for line in positioned if any(t in line.text for t in ("姓名", "出生"))]
    if not lower or not upper:
        lower = [line for line in positioned if "有效期限" in line.text]
        upper = [line for line in positioned if "中华人民共和国" in line.text]
    if not lower or not upper:
        return image, lines
    if median(bounds(line)[1] for line in lower) > median(bounds(line)[1] for line in upper):
        return image, lines
    rotated = []
    for line in lines:
        box = None
        if line.box:
            box = tuple(
                (image.width - 1 - x, image.height - 1 - y)
                for x, y in (*line.box[2:], *line.box[:2])
            )
        rotated.append(OcrLine(line.text, line.confidence, box))
    return image.transpose(Image.Transpose.ROTATE_180), rotated


def ordered_rows(lines: list[OcrLine]) -> list[OcrLine]:
    """Join only spatially adjacent text on the same row (including label/value pairs)."""
    if not lines or not all(line.box and len(line.box) == 4 for line in lines):
        return lines
    angle = text_angle(lines)
    positioned = [(line, bounds(line, angle)) for line in lines]
    positioned.sort(key=lambda item: (item[1][1] + item[1][3]) / 2)
    groups: list[list[tuple[OcrLine, tuple]]] = []
    for item in positioned:
        _, b = item
        center = (b[1] + b[3]) / 2
        if groups:
            previous = groups[-1]
            center0 = median((r[1][1] + r[1][3]) / 2 for r in previous)
            height = min(b[3] - b[1], median(r[1][3] - r[1][1] for r in previous))
            if abs(center - center0) <= height * 0.60:
                previous.append(item)
                continue
        groups.append([item])
    result = []
    for group in groups:
        group.sort(key=lambda item: item[1][0])
        # The card portrait/security mark on the same y is not part of its text row.
        runs: list[list[tuple[OcrLine, tuple]]] = [[]]
        for item in group:
            if runs[-1]:
                prev = runs[-1][-1][1]
                if item[1][0] - prev[2] > 6 * max(prev[3] - prev[1], item[1][3] - item[1][1]):
                    runs.append([])
            runs[-1].append(item)
        for run in runs:
            points = [point for line, _ in run for point in line.box]
            left, top = min(x for x, _ in points), min(y for _, y in points)
            right, bottom = max(x for x, _ in points), max(y for _, y in points)
            text = "".join(re.sub(r"\s+", "", line.text) for line, _ in run)
            score = sum(line.confidence * len(line.text) for line, _ in run)
            score /= sum(len(line.text) for line, _ in run)
            result.append(
                OcrLine(text, score, ((left, top), (right, top), (right, bottom), (left, bottom)))
            )
    return result
