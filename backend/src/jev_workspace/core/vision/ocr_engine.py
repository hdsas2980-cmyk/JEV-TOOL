"""OCR adapter. The concrete engine is imported lazily so domain tests stay lightweight."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from PIL import Image

from jev_workspace.core.domain.errors import OcrUnavailableError
from jev_workspace.core.domain.models import OcrLine


class OcrEngine(Protocol):
    def recognize(self, image: Image.Image) -> list[OcrLine]: ...


class _CharacterConfidenceDecoder:
    """CTC confidence is the mean of emitted characters, not characters plus a zero.

    rapidocr 1.2.3 adds a sentinel zero to every mean, giving a perfect single
    character 0.5 and filtering it out. Decode explicitly to avoid that length bias.
    """

    def __init__(self, characters):
        self.character = ["blank", *characters, " "]

    def __call__(self, predictions):
        indices = predictions.argmax(axis=2)
        probabilities = predictions.max(axis=2)
        results = []
        for ids, scores in zip(indices, probabilities, strict=True):
            keep = np.ones(len(ids), dtype=bool)
            keep[1:] = ids[1:] != ids[:-1]
            keep &= ids != 0
            text = "".join(self.character[int(index)] for index in ids[keep])
            results.append((text, float(scores[keep].mean()) if keep.any() else 0.0))
        return results


class RapidOcrEngine:
    def __init__(self) -> None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as error:
            raise OcrUnavailableError(
                "本机未安装 OCR 运行依赖。请先按 README 安装项目依赖。"
            ) from error
        self._engine: Any = RapidOCR()
        # Fixed v3 detector + v4 recognizer. No runtime downloads or model fallback.
        # The dependency is pinned: do not silently apply this layout to a new version.
        import onnxruntime as ort
        import rapidocr_onnxruntime

        threads = int(os.getenv("JEV_OCR_THREADS", "2"))
        if not 1 <= threads <= 16:
            raise OcrUnavailableError("JEV_OCR_THREADS 必须为 1–16。")
        models = Path(rapidocr_onnxruntime.__file__).parent / "models"
        recognizer = Path(__file__).parent / "models" / "ch_PP-OCRv4_rec_infer.onnx"
        digest = "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b"
        if (
            not recognizer.is_file()
            or hashlib.sha256(recognizer.read_bytes()).hexdigest() != digest
        ):
            raise OcrUnavailableError("OCR 识别模型缺失或校验失败，请使用完整发布包。")
        for holder, filename in (
            (self._engine.text_detector.infer, "ch_PP-OCRv3_det_infer.onnx"),
            (self._engine.text_cls.infer, "ch_ppocr_mobile_v2.0_cls_infer.onnx"),
            (self._engine.text_recognizer.session, recognizer),
        ):
            options = holder.session.get_session_options()
            options.intra_op_num_threads = threads
            options.inter_op_num_threads = 1
            holder.session = ort.InferenceSession(
                str(models / filename), sess_options=options, providers=["CPUExecutionProvider"]
            )
        self._engine.text_recognizer.postprocess_op = _CharacterConfidenceDecoder(
            self._engine.text_recognizer.session.get_character_list()
        )
        # Short and long rows otherwise pad to the longest line in a six-row batch.
        self._engine.text_recognizer.rec_batch_num = 2

    def recognize_regions(self, images: list[Image.Image]) -> list[OcrLine]:
        """Read an already located batch of text rows, without another text detector."""
        if not images:
            return []
        arrays = [np.asarray(image.convert("RGB"))[:, :, ::-1] for image in images]
        results, _ = self._engine.text_recognizer(arrays)
        return [OcrLine(str(text).strip(), float(score)) for text, score in results]

    def recognize(self, image: Image.Image) -> list[OcrLine]:
        # RapidOCR accepts an OpenCV-style BGR ndarray.
        rgb = np.asarray(image.convert("RGB"))
        bgr = rgb[:, :, ::-1]
        output = self._engine(bgr)
        rows = output[0] if isinstance(output, tuple) else output
        if not rows:
            return []
        lines: list[OcrLine] = []
        for row in rows:
            try:
                box, text, confidence = row[0], str(row[1]), float(row[2])
            except (IndexError, TypeError, ValueError):
                continue
            if text.strip():
                normalized_box = tuple((float(point[0]), float(point[1])) for point in box)
                lines.append(OcrLine(text=text.strip(), confidence=confidence, box=normalized_box))
        return lines


class StaticOcrEngine:
    """Test double that returns supplied lines without observing the image."""

    def __init__(self, lines: list[OcrLine]) -> None:
        self.lines = lines

    def recognize(self, image: Image.Image) -> list[OcrLine]:
        return self.lines
