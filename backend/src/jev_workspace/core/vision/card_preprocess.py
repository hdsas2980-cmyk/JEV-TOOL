"""Backward-compatible imports; image enhancement is shared by all templates."""
from jev_workspace.core.vision.image_preprocess import ImageVariant as CardImageVariant
from jev_workspace.core.vision.image_preprocess import image_variants


def card_image_variants(image) -> list[CardImageVariant]:
    return list(image_variants(image))
