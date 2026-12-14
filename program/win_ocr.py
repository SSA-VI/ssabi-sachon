"""Windows 기본 OCR(한국어) — 웹(Tesseract)보다 빠르고 영어·기호가 덜 깨짐.
화면 전체 1680x1088 기준 약 0.15~0.25초. 결과: 줄 목록 [{text, x, y, w, h, words:[{text,x,y,w,h}]}]
"""
import asyncio, threading
import numpy as np
from PIL import Image

try:
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode
    from winrt.windows.storage.streams import DataWriter
    _OK = True
except Exception:  # pragma: no cover
    _OK = False


class WinOcr:
    """한 스레드의 이벤트 루프에서만 OCR을 돌림 (WinRT 비동기 호출을 동기 함수처럼 사용)."""

    def __init__(self, lang='ko'):
        if not _OK:
            raise RuntimeError('Windows OCR(winrt)을 불러오지 못했어요 · INSTALL.bat을 실행하세요')
        langs = [l.language_tag for l in OcrEngine.available_recognizer_languages]
        if not any(t.lower().startswith(lang) for t in langs):
            raise RuntimeError('Windows에 한국어 OCR이 없어요 · 설정 > 시간 및 언어 > 언어에서 한국어(광학 문자 인식)를 추가하세요')
        self.engine = OcrEngine.try_create_from_language(Language(lang))
        self.loop = asyncio.new_event_loop()
        self.lock = threading.Lock()

    async def _run(self, bgra, w, h):
        dw = DataWriter(); dw.write_bytes(bgra.tobytes())
        sb = SoftwareBitmap.create_copy_from_buffer(dw.detach_buffer(), BitmapPixelFormat.BGRA8, w, h, BitmapAlphaMode.PREMULTIPLIED)
        return await self.engine.recognize_async(sb)

    def read(self, img, scale=1.0):
        """img: BGR numpy. scale≠1이면 키우거나 줄여 읽고 좌표는 원래 크기로 돌려줌."""
        if scale != 1.0:
            h0, w0 = img.shape[:2]
            img = np.asarray(Image.fromarray(np.ascontiguousarray(img)).resize(
                (max(1, round(w0 * scale)), max(1, round(h0 * scale))), Image.BICUBIC if scale > 1 else Image.BOX))
        h, w = img.shape[:2]
        if w < 40 or h < 40:   # Windows OCR은 너무 작은 이미지를 거부 → 여백을 붙여 키움
            pad = np.full((max(h, 40), max(w, 40), 3), 255, np.uint8); pad[:h, :w] = img; img = pad; h, w = img.shape[:2]
        bgra = np.concatenate([img, np.full((h, w, 1), 255, np.uint8)], axis=2)
        with self.lock:
            r = self.loop.run_until_complete(self._run(bgra, w, h))
        out = []
        k = 1.0 / scale
        for ln in r.lines:
            words = []
            for wd in ln.words:
                b = wd.bounding_rect
                words.append({'text': wd.text, 'x': b.x * k, 'y': b.y * k, 'w': b.width * k, 'h': b.height * k})
            if not words:
                continue
            x0 = min(q['x'] for q in words); y0 = min(q['y'] for q in words)
            x1 = max(q['x'] + q['w'] for q in words); y1 = max(q['y'] + q['h'] for q in words)
            out.append({'text': ln.text, 'x': x0, 'y': y0, 'w': x1 - x0, 'h': y1 - y0, 'words': words})
        return out
