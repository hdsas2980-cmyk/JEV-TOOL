"""Recognition orchestration with fixed privacy/authenticity boundaries."""

from __future__ import annotations

import threading
import time
from uuid import uuid4

from PIL import Image, ImageOps

from jev_workspace.core.domain.errors import OcrBusyError
from jev_workspace.core.domain.models import (
    REQUIRED_FIELDS_BY_SIDE,
    CardSide,
    RecognitionResult,
    RecognitionStatus,
)
from jev_workspace.core.idcard.back_layout import find_issuing_authority
from jev_workspace.core.idcard.confidence import aggregate_confidence
from jev_workspace.core.idcard.enrichment import enrich_fields
from jev_workspace.core.idcard.front_layout import (
    recognize_front_layout,
    reuse_front_lines,
)
from jev_workspace.core.idcard.matrix import apply_matrix
from jev_workspace.core.idcard.parser import (
    classify_side,
    is_plausible_front_value,
    merge_back_fallback,
    merge_front_fallback,
    parse_fields,
)
from jev_workspace.core.vision.card_numbers import numbers_in_text, valid_card_number
from jev_workspace.core.vision.geometry import correct_card_perspective
from jev_workspace.core.vision.image_io import decode_image
from jev_workspace.core.vision.image_preprocess import image_variants
from jev_workspace.core.vision.ocr_engine import OcrEngine, RapidOcrEngine
from jev_workspace.core.vision.quality import assess_image_quality
from jev_workspace.core.vision.text_layout import ordered_rows, upright


class _MeasuredOcr:
    """Per-request counters; no image/text retention and no cross-request state."""

    def __init__(self, engine: OcrEngine):
        self.engine = engine
        self.calls = 0
        self.elapsed_ms = 0.0
        self.region_batches = 0

    def recognize(self, image: Image.Image):
        started = time.perf_counter()
        self.calls += 1
        try:
            return self.engine.recognize(image)
        finally:
            self.elapsed_ms += (time.perf_counter() - started) * 1000

    def recognize_regions(self, images):
        method = getattr(self.engine, "recognize_regions", None)
        if method is None:
            from jev_workspace.core.domain.models import OcrLine

            return [OcrLine("", 0.0) for _ in images]
        started = time.perf_counter()
        self.region_batches += 1
        try:
            return method(images)
        finally:
            self.elapsed_ms += (time.perf_counter() - started) * 1000


class RecognitionService:
    def __init__(self, ocr_engine: OcrEngine | None = None) -> None:
        self._ocr_engine = ocr_engine
        self._recognize_lock = threading.Lock()
        self._warmed_up = False
        self._request_slots = threading.BoundedSemaphore(4)

    @property
    def ocr_engine(self) -> OcrEngine:
        if self._ocr_engine is None:
            self._ocr_engine = RapidOcrEngine()
        return self._ocr_engine

    def warm_up(self) -> None:
        """Load and prime the local OCR model before the first user request."""
        if self._warmed_up:
            return
        with self._recognize_lock:
            if self._warmed_up:
                return
            self.ocr_engine.recognize(Image.new("RGB", (64, 64), "white"))
            self._warmed_up = True

    def recognize(
        self,
        payload: bytes,
        *,
        requested_side: CardSide = CardSide.UNKNOWN,
        recognition_kind: str | None = None,
    ) -> RecognitionResult:
        if not self._request_slots.acquire(blocking=False):
            raise OcrBusyError("识别服务繁忙，请稍后重试。")
        try:
            return self._recognize_serial(payload, requested_side=requested_side, recognition_kind=recognition_kind)
        finally:
            self._request_slots.release()

    @staticmethod
    def _looks_like_complete_card_number(lines) -> bool:
        return any(line.confidence >= 0.93 and len(value) >= 19 and valid_card_number(value)
                   for line in lines for value in numbers_in_text(line.text))

    @staticmethod
    def _card_consensus(lines) -> bool:
        counts = {}
        for line in lines:
            for value in numbers_in_text(line.text):
                # Agreement is only a retry budget rule, never a confidence
                # boost: checksum/threshold failures remain needs_review.
                if len(value) == 19 and (line.confidence >= .93 or (line.confidence >= .80 and valid_card_number(value))):
                    counts[value] = counts.get(value, 0) + 1
        return any(count >= 2 for count in counts.values())

    def _card_region_candidates(self, image, lines, measured):
        """Read padded detected number rows, without a second full-image detector.

        Horizontal padding retains trailing handwritten digits the detector may
        exclude. Regions are located by OCR, not by sample-specific coordinates.
        """
        regions = []
        ranked = sorted((line for line in lines if line.box and sum(c.isdigit() for c in line.text) >= 9),
                        key=lambda line: sum(c.isdigit() for c in line.text), reverse=True)
        for line in ranked[:1]:
            xs, ys = zip(*line.box)
            h = max(ys) - min(ys)
            for expand in (0.06, 0.15):
                box = (max(0, int(min(xs) - image.width * expand)), max(0, int(min(ys) - h * .2)),
                       min(image.width, int(max(xs) + image.width * expand)), min(image.height, int(max(ys) + h * .2)))
                region = image.crop(box)
                regions.extend([region, ImageOps.autocontrast(ImageOps.grayscale(region), cutoff=1),
                                ImageOps.invert(ImageOps.grayscale(region))])
        return measured.recognize_regions(regions) if regions else []

    def _recognize_card_variants(
        self,
        image: Image.Image,
        *,
        quality,
        geometry_note: str,
        started: float,
        queue_ms: int,
        preprocess_ms: float,
    ) -> RecognitionResult:
        """Run a bounded preprocessing ensemble for dark/ornamental cards.

        The response remains the established RecognitionResponse shape. Raw OCR rows
        from all candidates are retained in memory only for this request so the
        template layer can compare card-number candidates; no image is stored.
        """
        measured = _MeasuredOcr(self.ocr_engine)
        lines = []
        variant_names = []
        image = image.copy()
        image.thumbnail((1400, 1400), Image.Resampling.BICUBIC)
        for variant in image_variants(image):
            variant_names.append(variant.name)
            variant_lines = measured.recognize(variant.image)
            lines.extend(variant_lines)
            if variant.name == "original" and not self._looks_like_complete_card_number(variant_lines):
                region_lines = self._card_region_candidates(variant.image, variant_lines, measured)
                lines.extend(region_lines)
                variant_lines = [*variant_lines, *region_lines]
            # Accuracy remains first: stop only after a high-confidence,
            # checksum-valid 16-19 digit candidate. Dark cards such as C-09
            # continue through the enhancement chain until the complete 19
            # digit value is found.
            if self._looks_like_complete_card_number(variant_lines) or self._card_consensus(lines):
                break
        # Keep the best unique text rows, preferring the highest confidence.  A
        # candidate from a thresholded image may be more complete than the
        # original dark-background pass, while duplicate rows add no value.
        unique = {}
        for line in lines:
            key = line.text.strip()
            if not key:
                continue
            if key not in unique or line.confidence > unique[key].confidence:
                unique[key] = line
        retained = sorted(unique.values(), key=lambda line: line.confidence, reverse=True)
        confidence = round(
            sum(line.confidence for line in retained) / len(retained), 4
        ) if retained else 0.0
        return RecognitionResult(
            request_id=str(uuid4()),
            status=RecognitionStatus.NEEDS_REVIEW,
            side=CardSide.UNKNOWN,
            fields={},
            image_quality=quality,
            raw_ocr_lines=retained,
            warnings=list(quality.warnings),
            processing={
                "geometry": geometry_note,
                "confidence": confidence,
                "elapsed_ms": round((time.perf_counter() - started) * 1000),
                "queue_ms": queue_ms,
                "preprocess_ms": preprocess_ms,
                "ocr_ms": round(measured.elapsed_ms, 2),
                "ocr_calls": measured.calls,
                "enrichment_ms": 0.0,
                "card_preprocess_variants": variant_names,
                "image_preprocess_variants": variant_names,
                "region_batches": measured.region_batches,
            },
        )

    def _recognize_serial(
        self,
        payload: bytes,
        *,
        requested_side: CardSide,
        recognition_kind: str | None = None,
    ) -> RecognitionResult:
        started = time.perf_counter()
        with self._recognize_lock:
            queue_ms = round((time.perf_counter() - started) * 1000)
            preprocessing_started = time.perf_counter()
            image = decode_image(payload)
            quality = assess_image_quality(image)
            geometry = correct_card_perspective(image)
            preprocess_ms = round((time.perf_counter() - preprocessing_started) * 1000, 2)
            if recognition_kind == "card":
                return self._recognize_card_variants(
                    image,
                    quality=quality,
                    geometry_note="original_retained_for_card_ocr",
                    started=started,
                    queue_ms=queue_ms,
                    preprocess_ms=preprocess_ms,
                )
            measured = _MeasuredOcr(self.ocr_engine)
            lines = measured.recognize(geometry.image)
            initial_enhancements = ["original"]
            if not lines:
                for variant in image_variants(geometry.image):
                    if variant.name not in {"levels", "clahe"}:
                        continue
                    lines = measured.recognize(variant.image)
                    initial_enhancements.append(variant.name)
                    if lines:
                        break
            working_image, lines = upright(geometry.image, lines)
            request_id = str(uuid4())
            elapsed_ms = lambda: round((time.perf_counter() - started) * 1000)
            if not lines:
                return RecognitionResult(
                    request_id=request_id,
                    status=RecognitionStatus.UNREADABLE,
                    side=CardSide.UNKNOWN,
                    fields={},
                    image_quality=quality,
                    warnings=[*quality.warnings, "no_readable_text"],
                    processing={
                        "geometry": geometry.note,
                        "image_preprocess_variants": initial_enhancements,
                        "confidence": 0.0,
                        "elapsed_ms": elapsed_ms(),
                        "queue_ms": queue_ms,
                        "preprocess_ms": preprocess_ms,
                        "ocr_ms": round(measured.elapsed_ms, 2),
                        "ocr_calls": measured.calls,
                        "enrichment_ms": 0.0,
                    },
                )

            side, fields = parse_fields(lines, requested_side)
            if side == CardSide.FRONT:
                reused = reuse_front_lines(ordered_rows(lines))
                fields = merge_front_fallback(fields, reused.values, reused.confidences)
                missing_fallback_fields = {
                    name
                    for name in ("name", "gender", "ethnicity", "address")
                    if not fields.get(name)
                    or not fields[name].value
                    or not is_plausible_front_value(name, fields[name].value)
                }
                # Legacy engines without recognition-only batches may use a confirmed card
                # frame, never fixed photo fractions on an unlocated card.
                if geometry.corrected and not hasattr(self.ocr_engine, "recognize_regions"):
                    layout_fallback = recognize_front_layout(
                        working_image,
                        measured,
                        required_fields=missing_fallback_fields,
                    )
                    fields = merge_front_fallback(
                        fields, layout_fallback.values, layout_fallback.confidences
                    )
            elif side == CardSide.BACK:
                authority, authority_confidence = find_issuing_authority(lines)
                fields = merge_back_fallback(fields, authority, authority_confidence)
            fields, matrix_processing = apply_matrix(working_image, lines, fields, side, measured)
            enhancement_names = list(initial_enhancements)
            required = REQUIRED_FIELDS_BY_SIDE.get(side, ())
            deficient = {name for name in required if not fields.get(name) or not fields[name].value
                         or (fields[name].valid is False and (fields[name].confidence or 0) < .9)}
            # Enhancement is shared with card OCR, but healthy ID images retain
            # their fast single-image path. Never weaken a validated original field.
            if deficient or not lines or side == CardSide.UNKNOWN:
                for variant in image_variants(working_image):
                    if variant.name not in {"levels", "clahe"} or variant.name in enhancement_names:
                        continue
                    extra = measured.recognize(variant.image)
                    extra_side, extra_fields = parse_fields(extra, requested_side)
                    if side != CardSide.UNKNOWN and extra_side != side:
                        continue
                    old_id, new_id = fields.get("id_number"), extra_fields.get("id_number")
                    if old_id and old_id.valid and new_id and new_id.valid and old_id.value != new_id.value:
                        continue
                    enhancement_names.append(variant.name)
                    if side == CardSide.UNKNOWN:
                        side = extra_side
                        deficient = set(REQUIRED_FIELDS_BY_SIDE.get(side, ()))
                    extra_fields, _ = apply_matrix(variant.image, extra, extra_fields, side, measured)
                    for name in deficient:
                        candidate = extra_fields.get(name)
                        if candidate and candidate.value and candidate.valid is not False and (candidate.confidence or 0) >= .9:
                            fields[name] = candidate
                    lines = [*lines, *extra]
                    deficient = {name for name in REQUIRED_FIELDS_BY_SIDE.get(side, ())
                                 if not fields.get(name) or not fields[name].value or (fields[name].valid is False and (fields[name].confidence or 0) < .9)}
                    if not deficient and side != CardSide.UNKNOWN:
                        break
            warnings = list(quality.warnings)
            detected_side = classify_side(lines)
            if requested_side != CardSide.UNKNOWN and detected_side not in (
                CardSide.UNKNOWN,
                requested_side,
            ):
                warnings.append("requested_side_conflicts_with_image")
            missing_fields: list[str] = []
            if side == CardSide.UNKNOWN:
                warnings.append("side_unclassified")
            else:
                missing_fields = [
                    name
                    for name in REQUIRED_FIELDS_BY_SIDE[side]
                    if not fields.get(name) or not fields[name].value
                ]
                if missing_fields:
                    warnings.append("missing_required_fields:" + ",".join(missing_fields))
            for field in fields.values():
                warnings.extend(field.warnings)

            confidence = aggregate_confidence(fields, quality)
            status = RecognitionStatus.READY_FOR_REVIEW
            if warnings or confidence < 0.62:
                status = RecognitionStatus.NEEDS_REVIEW
            # Optional derived fields must not change the original required-field gate or score.
            enrichment_started = time.perf_counter()
            fields = enrich_fields(side, fields)
            enrichment_ms = round((time.perf_counter() - enrichment_started) * 1000, 2)
            return RecognitionResult(
                request_id=request_id,
                status=status,
                side=side,
                fields=fields,
                image_quality=quality,
                raw_ocr_lines=lines,
                warnings=list(dict.fromkeys(warnings)),
                processing={
                    "geometry": geometry.note,
                    "confidence": confidence,
                    "missing_fields": missing_fields,
                    "fields_complete": not missing_fields and side != CardSide.UNKNOWN,
                    "elapsed_ms": elapsed_ms(),
                    "queue_ms": queue_ms,
                    "preprocess_ms": preprocess_ms,
                    "ocr_ms": round(measured.elapsed_ms, 2),
                    "ocr_calls": measured.calls,
                    "region_batches": measured.region_batches,
                    **matrix_processing,
                    "image_preprocess_variants": enhancement_names,
                    "enrichment_ms": enrichment_ms,
                },
            )
