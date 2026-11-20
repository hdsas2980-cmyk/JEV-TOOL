"""Shared, bounded image enhancement for every OCR template.

Never replace the source unconditionally: consumers retain original results and
use enhanced candidates only when recognition needs another attempt.
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

try:
    import cv2
except ImportError:
    cv2 = None


@dataclass(frozen=True)
class ImageVariant:
    name: str
    image: Image.Image


def image_variants(image: Image.Image) -> Iterator[ImageVariant]:
    original = image.convert("RGB")
    yield ImageVariant("original", original)
    gray = np.asarray(ImageOps.grayscale(original))
    yield ImageVariant("levels", ImageOps.autocontrast(Image.fromarray(gray), cutoff=1))
    if cv2 is not None:
        yield ImageVariant("clahe", Image.fromarray(cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)))
        yield ImageVariant("adaptive-threshold", Image.fromarray(cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 8
        )))
    sharpened = ImageEnhance.Contrast(Image.fromarray(gray)).enhance(1.8)
    yield ImageVariant("contrast-sharpen", sharpened.filter(ImageFilter.UnsharpMask(radius=1.2, percent=140, threshold=3)))


def print_image(image: Image.Image) -> Image.Image:
    """Optional gentle grayscale print copy; no thresholding of faces or marks."""
    gray = ImageOps.autocontrast(ImageOps.grayscale(image), cutoff=0.5)
    return gray.point([round(255 * (v / 255) ** 0.85) for v in range(256)]).convert("RGB")
