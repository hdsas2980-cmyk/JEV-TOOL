"""Transparent image quality signals; these are warnings, never authenticity checks."""

from __future__ import annotations

import numpy as np
from PIL import Image

from jev_workspace.core.domain.models import ImageQuality


def assess_image_quality(image: Image.Image) -> ImageQuality:
    gray = np.asarray(image.convert("L"), dtype=np.float32)
    brightness = float(gray.mean())
    contrast = float(gray.std())
    # A lightweight Laplacian variance approximation avoids an OpenCV requirement at this boundary.
    laplacian = (
        -4 * gray
        + np.roll(gray, 1, axis=0)
        + np.roll(gray, -1, axis=0)
        + np.roll(gray, 1, axis=1)
        + np.roll(gray, -1, axis=1)
    )
    sharpness = float(laplacian.var())
    glare_ratio = float((gray >= 245).mean())

    warnings: list[str] = []
    penalties = 0.0
    if brightness < 55:
        warnings.append("image_too_dark")
        penalties += 0.18
    elif brightness > 225:
        warnings.append("image_too_bright")
        penalties += 0.12
    if contrast < 24:
        warnings.append("low_contrast")
        penalties += 0.12
    if sharpness < 75:
        warnings.append("image_may_be_blurry")
        penalties += 0.20
    if glare_ratio > 0.12:
        warnings.append("possible_glare")
        penalties += 0.16

    # The score is a review prioritization hint, not a measured accuracy probability.
    score = round(max(0.0, min(1.0, 1.0 - penalties)), 3)
    return ImageQuality(
        score=score, width=image.width, height=image.height, warnings=tuple(warnings)
    )
