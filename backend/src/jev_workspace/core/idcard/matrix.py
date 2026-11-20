"""Versioned, bounded field matrix. Coordinates come from card text, not the photograph."""

from __future__ import annotations

import re
from dataclasses import replace

import numpy as np
from PIL import Image

from jev_workspace.core.domain.models import CardSide, FieldValue, OcrLine
from jev_workspace.core.idcard.address_text import NUMBER_LABEL
from jev_workspace.core.idcard.parser import is_plausible_front_value
from jev_workspace.core.idcard.validators import validate_cn_id_number
from jev_workspace.core.vision.text_layout import bounds, ordered_rows

MATRIX_VERSION = "idcard-matrix-1.0"
# Standard second-generation card: values only. Never crop these from a whole photo.
PROFILE_ZONES = {
    "name": (0.17, 0.065, 0.51, 0.215),
    "gender": (0.17, 0.225, 0.30, 0.345),
    "ethnicity": (0.37, 0.225, 0.56, 0.345),
}


def front_frame(lines: list[OcrLine]) -> tuple[float, float, float, float] | None:
    rows = ordered_rows(lines)
    ids = [line for line in rows if line.box and re.search(r"\d{17}[0-9Xx]", line.text)]
    births = [
        line for line in rows if line.box and re.search(r"\d{4}年\d{1,2}月\d{1,2}日", line.text)
    ]
    names = [line for line in rows if line.box and "姓名" in line.text]
    if len(ids) != 1 or not (births or names):
        return None
    identifier = ids[0]
    ib = bounds(identifier)
    # A full identifier row must include its label, otherwise x cannot anchor the card.
    labels = [
        line
        for line in rows
        if line.box
        and NUMBER_LABEL.search(line.text)
        and abs((bounds(line)[1] + bounds(line)[3] - ib[1] - ib[3]) / 2) < ib[3] - ib[1]
    ]
    if not labels:
        return None
    left = min(bounds(line)[0] for line in labels)
    width = (ib[2] - left) / 0.84
    anchor = births[0] if births else names[0]
    ab = bounds(anchor)
    height = ((ib[1] + ib[3] - ab[1] - ab[3]) / 2) / (0.87 - (0.40 if births else 0.13))
    if width <= 0 or height <= 0 or not 1.1 < width / height < 2.3:
        return None
    return left - width * 0.06, (ib[1] + ib[3]) / 2 - height * 0.87, width, height


def field_crops(image: Image.Image, lines: list[OcrLine], required: set[str]):
    frame = front_frame(lines)
    if frame is None:
        return [], []
    x, y, width, height = frame
    names, images = [], []
    for name, (l, t, r, b) in PROFILE_ZONES.items():
        if name not in required:
            continue
        box = (
            max(0, round(x + l * width)),
            max(0, round(y + t * height)),
            min(image.width, round(x + r * width)),
            min(image.height, round(y + b * height)),
        )
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        crop = image.crop(box)
        # Suppress blue printed labels, retaining black personal text. No binary threshold.
        a = np.asarray(crop.convert("RGB")).copy()
        f = a.astype(np.int16)
        blue = (f[:, :, 2] - f[:, :, 0] > 18) & (f[:, :, 1] - f[:, :, 0] > 8)
        a[blue] = 255
        names.append(name)
        images.append(Image.fromarray(a))
    return names, images


def apply_matrix(image, lines, fields, side, engine):
    """One batched recognition-only retry at most. No speculative spelling substitution."""
    fields = dict(fields)
    diagnostics = {"matrix_version": MATRIX_VERSION, "retry_fields": []}
    if side == CardSide.BACK:
        start = fields.get("valid_from", FieldValue(None))
        end = fields.get("valid_to", FieldValue(None))
        if start.value and end.value and end.value != "长期" and start.value > end.value:
            fields["valid_to"] = replace(
                end, valid=False, warnings=(*end.warnings, "invalid_validity_order")
            )
        return fields, diagnostics
    if side != CardSide.FRONT:
        return fields, diagnostics
    required = {
        name
        for name in PROFILE_ZONES
        if not fields.get(name)
        or not fields[name].value
        or not is_plausible_front_value(name, fields[name].value)
    }
    # A damaged label must not become part of a plausible-looking personal name.
    if not any("姓名" in line.text for line in lines):
        required.add("name")
    # Damaged gender labels may still preserve an unambiguous marker on the ethnicity row.
    if "gender" in required:
        markers = {
            m
            for line in ordered_rows(lines)
            if "民族" in line.text
            for m in re.findall(r"男|女", line.text)
        }
        if len(markers) == 1:
            fields["gender"] = FieldValue({"男": "male", "女": "female"}[markers.pop()])
            required.remove("gender")
    recognize_regions = getattr(engine, "recognize_regions", None)
    if required and recognize_regions:
        names, crops = field_crops(image, lines, required)
        if crops:
            diagnostics["retry_fields"] = names
            results = recognize_regions(crops)
            for name, result in zip(names, results, strict=True):
                value = re.sub(r"\s+", "", result.text)
                value = (
                    {"男": "male", "女": "female"}.get(value, value) if name == "gender" else value
                )
                if result.confidence >= 0.65 and is_plausible_front_value(name, value):
                    fields[name] = FieldValue(value, result.confidence)
                else:
                    current = fields.get(name, FieldValue(None))
                    fields[name] = replace(
                        current,
                        value=None,
                        valid=False,
                        warnings=(*current.warnings, "matrix_unresolved:" + name),
                    )
    for name in PROFILE_ZONES:
        field = fields.get(name, FieldValue(None))
        if field.value and not is_plausible_front_value(name, field.value):
            fields[name] = replace(
                field,
                value=None,
                valid=False,
                warnings=(*field.warnings, "invalid_field_structure:" + name),
            )
    if "name" in required and "name" not in diagnostics["retry_fields"]:
        current = fields.get("name", FieldValue(None))
        fields["name"] = replace(
            current, value=None, valid=False, warnings=(*current.warnings, "name_anchor_unresolved")
        )
    identifier = fields.get("id_number", FieldValue(None))
    validation = validate_cn_id_number(identifier.value)
    if validation.valid:
        for name, expected in (
            ("gender", validation.gender),
            ("birth_date", validation.birth_date.isoformat()),
        ):
            current = fields.get(name, FieldValue(None))
            if not current.value:
                fields[name] = FieldValue(
                    expected, identifier.confidence, warnings=(name + "_derived_from_valid_id",)
                )
            elif current.value != expected:
                # A valid ID checksum makes the encoded birth date and gender
                # authoritative.  Correct the OCR value while retaining an
                # explicit conflict warning for review; returning the wrong
                # token would make a deterministic validation rule useless.
                fields[name] = replace(
                    current,
                    value=expected,
                    confidence=identifier.confidence,
                    valid=True,
                    warnings=(*current.warnings, name + "_id_conflict", name + "_derived_from_valid_id"),
                )
    # Conflicting documents must not silently select the first checksum-valid number.
    numbers = {
        match.group() for line in lines for match in re.finditer(r"\d{17}[0-9Xx]", line.text)
    }
    if len(numbers) > 1:
        fields["id_number"] = replace(
            identifier, valid=False, warnings=(*identifier.warnings, "multiple_id_candidates")
        )
    return fields, diagnostics
