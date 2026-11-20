"""Expected, safe-to-expose recognition failures."""


class RecognitionError(Exception):
    code = "recognition_error"
    status_code = 422

    def __init__(self, message: str, *, details: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class UnsupportedImageError(RecognitionError):
    code = "unsupported_image"
    status_code = 415


class ImageLimitError(RecognitionError):
    code = "image_limit_exceeded"
    status_code = 422


class UnreadableImageError(RecognitionError):
    code = "unreadable_image"
    status_code = 422


class OcrUnavailableError(RecognitionError):
    code = "ocr_unavailable"
    status_code = 503


class OcrBusyError(RecognitionError):
    code = "ocr_busy"
    status_code = 429
