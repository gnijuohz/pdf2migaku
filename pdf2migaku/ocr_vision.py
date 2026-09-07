"""OCR backend using the Apple Vision framework (fully local, excellent French)."""

from __future__ import annotations

import Quartz
from Foundation import NSData
from Vision import (
    VNRecognizeTextRequest,
    VNRequestTextRecognitionLevelAccurate,
    VNImageRequestHandler,
)

from .models import OCRBackend, OCRResult, OCRLine


def _load_cgimage(png_bytes: bytes):
    data = NSData.dataWithBytes_length_(png_bytes, len(png_bytes))
    src = Quartz.CGImageSourceCreateWithData(data, None)
    return Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)


class VisionOCRBackend(OCRBackend):
    """Region-based OCR via Apple Vision.

    One OCRLine per detected text observation, bboxes converted from
    Vision's bottom-left origin to top-left page coordinates.
    """

    def __init__(self, languages: tuple[str, ...] = ("fr", "en-US")):
        self.languages = list(languages)

    def recognize_page(
        self, png_bytes: bytes, page_w: float, page_h: float, language: str = "fr"
    ) -> OCRResult:
        if language and language not in self.languages:
            langs = [language] + self.languages
        else:
            langs = self.languages

        image = _load_cgimage(png_bytes)
        req = VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(VNRequestTextRecognitionLevelAccurate)
        req.setRecognitionLanguages_(langs)
        req.setUsesLanguageCorrection_(True)

        handler = VNImageRequestHandler.alloc().initWithCGImage_options_(image, None)
        ok, err = handler.performRequests_error_([req], None)
        if not ok:
            raise RuntimeError(f"Vision OCR failed: {err}")

        lines: list[OCRLine] = []
        for obs in req.results() or []:
            cand = obs.topCandidates_(1)[0]
            text = str(cand.string()).strip()
            if not text:
                continue
            conf = float(cand.confidence())
            bb = obs.boundingBox()  # normalized, origin bottom-left
            x0 = bb.origin.x * page_w
            x1 = (bb.origin.x + bb.size.width) * page_w
            y1 = (1.0 - bb.origin.y) * page_h
            y0 = (1.0 - (bb.origin.y + bb.size.height)) * page_h
            lines.append(OCRLine(text=text, confidence=conf, bbox=(x0, y0, x1, y1)))

        lines.sort(key=lambda l: (l.bbox[1], l.bbox[0]))
        return OCRResult(lines=lines)
