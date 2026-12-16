"""맥(macOS) 전용: 글자 인식(Vision) · 게임 창 캡처(Quartz) · F7 감시 · 소리.
윈도우판의 win_ocr.WinOcr / capture.grab 과 같은 모양으로 결과를 돌려줌.
필요한 권한: 화면 기록(창 캡처·창 이름), 입력 모니터링(F7).
"""
import subprocess, threading
import numpy as np
from PIL import Image

import Quartz
import Vision
from Foundation import NSData, NSMakeRange

PERM_SCREEN = 'x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture'
PERM_INPUT = 'x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent'
KC_F7 = 98   # kVK_F7


def open_settings(url):
    subprocess.Popen(['open', url])


# ---------------- 글자 인식 ----------------
class MacOcr:
    """Apple Vision 글자 인식. read(BGR numpy, scale) → [{text,x,y,w,h,words:[...]}] (윈도우판과 같은 모양)"""

    def __init__(self, lang='ko-KR'):
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        try:
            langs, _ = req.supportedRecognitionLanguagesAndReturnError_(None)
            langs = [str(x) for x in (langs or [])]
        except Exception:
            langs = []
        if not any(l.lower().startswith('ko') for l in langs):
            raise RuntimeError('이 맥은 한국어 글자 인식을 지원하지 않아요 · macOS 13(벤투라) 이상으로 업데이트하세요')
        self.lang = lang
        self.lock = threading.Lock()

    def _request(self):
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        req.setRecognitionLanguages_([self.lang, 'en-US'])
        req.setUsesLanguageCorrection_(False)   # 이름·숫자를 멋대로 고치지 않게
        return req

    def read(self, img, scale=1.0):
        h0, w0 = img.shape[:2]
        pil = Image.fromarray(np.ascontiguousarray(img[:, :, ::-1]))
        if scale != 1.0:
            pil = pil.resize((max(1, round(w0 * scale)), max(1, round(h0 * scale))), Image.BICUBIC if scale > 1 else Image.BOX)
        W, H = pil.size
        if W < 40 or H < 40:
            pad = Image.new('RGB', (max(W, 40), max(H, 40)), 'white'); pad.paste(pil, (0, 0)); pil = pad; W, H = pil.size
        import io
        buf = io.BytesIO(); pil.save(buf, 'BMP')
        data = NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue()))
        req = self._request()
        with self.lock:
            handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
            ok, err = handler.performRequests_error_([req], None)
        if not ok:
            raise RuntimeError('글자 인식 실패: %s' % err)
        k = 1.0 / scale
        out = []
        for ob in req.results() or []:
            cands = ob.topCandidates_(1)
            if not cands: continue
            rt = cands[0]; text = str(rt.string())
            if not text.strip(): continue
            words = []
            pos = 0
            for part in text.split(' '):
                if part:
                    box = None
                    try:
                        r, _ = rt.boundingBoxForRange_error_(NSMakeRange(pos, len(part)), None)
                        if r is not None: box = r.boundingBox()
                    except Exception:
                        box = None
                    if box is None: box = ob.boundingBox()
                    x = box.origin.x * W; y = (1 - box.origin.y - box.size.height) * H
                    words.append({'text': part, 'x': x * k, 'y': y * k, 'w': box.size.width * W * k, 'h': box.size.height * H * k})
                pos += len(part) + 1
            if not words: continue
            x0 = min(q['x'] for q in words); y0 = min(q['y'] for q in words)
            x1 = max(q['x'] + q['w'] for q in words); y1 = max(q['y'] + q['h'] for q in words)
            out.append({'text': text, 'x': x0, 'y': y0, 'w': x1 - x0, 'h': y1 - y0, 'words': words})
        return out


# ---------------- 창 목록 · 캡처 ----------------
def _windows():
    opts = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    out = []
    for w in Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or []:
        if w.get('kCGWindowLayer', 0) != 0: continue
        owner = str(w.get('kCGWindowOwnerName') or '')
        name = str(w.get('kCGWindowName') or '')
        b = w.get('kCGWindowBounds') or {}
        if b.get('Width', 0) < 100 or b.get('Height', 0) < 100: continue
        label = (owner + ' - ' + name) if name and name != owner else owner
        out.append({'id': int(w['kCGWindowNumber']), 'owner': owner, 'name': name, 'label': label, 'bounds': b})
    return out


def list_windows():
    out = []
    for w in _windows():
        if w['owner'] in ('싸비사촌', 'Python', 'SSABI_SACHON') and (not w['name'] or w['name'] == '싸비사촌'): continue
        if w['label'] not in out: out.append(w['label'])
    return out


def has_screen_permission():
    try: return bool(Quartz.CGPreflightScreenCaptureAccess())
    except Exception: return True


def request_screen_permission():
    try: Quartz.CGRequestScreenCaptureAccess()
    except Exception: pass


def find(title):
    ws = _windows()
    for test in (lambda w: w['label'] == title, lambda w: w['name'] == title,
                 lambda w: title and title in w['label'], lambda w: w['owner'] == title):
        m = [w for w in ws if test(w)]
        if m: return max(m, key=lambda w: w['bounds'].get('Width', 0) * w['bounds'].get('Height', 0))
    return None


def _cgimage_to_bgr(cg):
    if cg is None: return None
    w, h = Quartz.CGImageGetWidth(cg), Quartz.CGImageGetHeight(cg)
    if w < 50 or h < 50: return None
    bpr = Quartz.CGImageGetBytesPerRow(cg)
    raw = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(cg))
    a = np.frombuffer(bytes(raw), np.uint8)
    if a.size < bpr * h: return None
    a = a[:bpr * h].reshape(h, bpr // 4, 4)[:, :w, :3]   # BGRA → BGR
    return np.ascontiguousarray(a)


def grab(title, method='auto'):
    """반환: (BGR 이미지, [x, y, w, h], 방법) 또는 (None, None, 이유)"""
    w = find(title)
    if not w:
        if not has_screen_permission():
            return None, None, '맥 「화면 기록」 권한이 필요해요 (시스템 설정 → 개인정보 보호 및 보안 → 화면 및 시스템 오디오 기록 → 싸비사촌 켜기 → 앱 다시 열기)'
        return None, None, '게임 창을 찾지 못함 (창이 최소화됐거나 이름이 바뀜)'
    b = w['bounds']; rect = [b.get('X', 0), b.get('Y', 0), b.get('Width', 0), b.get('Height', 0)]
    img = None
    try:
        cg = Quartz.CGWindowListCreateImage(Quartz.CGRectNull, Quartz.kCGWindowListOptionIncludingWindow, w['id'],
                                            Quartz.kCGWindowImageBoundsIgnoreFraming)
        img = _cgimage_to_bgr(cg)
        if img is not None and img.max() < 8: img = None
    except Exception:
        img = None
    if img is None:
        if not has_screen_permission():
            return None, None, '맥 「화면 기록」 권한이 필요해요 (시스템 설정 → 개인정보 보호 및 보안 → 화면 및 시스템 오디오 기록)'
        return None, None, '캡처 실패'
    return img, rect, 'window'


# ---------------- F7 · 소리 ----------------
def f7_down():
    return bool(Quartz.CGEventSourceKeyState(Quartz.kCGEventSourceStateHIDSystemState, KC_F7))


def sound(kind):
    f = {'start': 'Tink', 'stop': 'Bottle', 'answer': 'Pop'}.get(kind, 'Pop')
    try: subprocess.Popen(['afplay', '/System/Library/Sounds/%s.aiff' % f])
    except Exception: pass
