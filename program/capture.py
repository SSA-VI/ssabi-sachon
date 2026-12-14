"""게임 창 캡처 (읽기 전용). PrintWindow(가려져도 됨) → 실패하면 화면에서 직접(mss).
결과 이미지는 DWM 실제 창 영역(그림자 제외)과 같은 크기 → 이미지 좌표 = 창 좌표."""
import ctypes, sys
from ctypes import wintypes as wt
import numpy as np

u = ctypes.windll.user32; g = ctypes.windll.gdi32
try: u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception: pass
u.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]; u.FindWindowW.restype = wt.HWND
u.GetWindowDC.argtypes = [wt.HWND]; u.GetWindowDC.restype = wt.HDC
u.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
u.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
g.CreateCompatibleDC.argtypes = [wt.HDC]; g.CreateCompatibleDC.restype = wt.HDC
g.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]; g.CreateCompatibleBitmap.restype = wt.HBITMAP
g.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]; g.SelectObject.restype = wt.HGDIOBJ
g.DeleteObject.argtypes = [wt.HGDIOBJ]; g.DeleteDC.argtypes = [wt.HDC]
g.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [('biSize', wt.DWORD), ('biWidth', wt.LONG), ('biHeight', wt.LONG), ('biPlanes', wt.WORD), ('biBitCount', wt.WORD),
                ('biCompression', wt.DWORD), ('biSizeImage', wt.DWORD), ('biXPelsPerMeter', wt.LONG), ('biYPelsPerMeter', wt.LONG),
                ('biClrUsed', wt.DWORD), ('biClrImportant', wt.DWORD)]


def find(title):
    h = u.FindWindowW(None, title)
    return h or None


def rects(h):
    wr = wt.RECT(); u.GetWindowRect(h, ctypes.byref(wr))
    dr = wt.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 9, ctypes.byref(dr), ctypes.sizeof(dr)) != 0:
        dr = wr
    return wr, dr


def _printwindow(h, wr, dr):
    W, H = wr.right - wr.left, wr.bottom - wr.top
    if W < 50 or H < 50: return None
    hdc = u.GetWindowDC(h); mdc = g.CreateCompatibleDC(hdc); bmp = g.CreateCompatibleBitmap(hdc, W, H)
    old = g.SelectObject(mdc, bmp)
    try:
        if not u.PrintWindow(h, mdc, 2):   # PW_RENDERFULLCONTENT: 게임(DirectX) 화면도 가려진 상태로 읽음
            return None
        bi = BITMAPINFOHEADER(); bi.biSize = ctypes.sizeof(bi); bi.biWidth = W; bi.biHeight = -H; bi.biPlanes = 1; bi.biBitCount = 32
        buf = np.empty((H, W, 4), np.uint8)
        if not g.GetDIBits(mdc, bmp, 0, H, buf.ctypes.data, ctypes.byref(bi), 0): return None
    finally:
        g.SelectObject(mdc, old); g.DeleteObject(bmp); g.DeleteDC(mdc); u.ReleaseDC(h, hdc)
    x0, y0 = dr.left - wr.left, dr.top - wr.top
    img = buf[y0:y0 + (dr.bottom - dr.top), x0:x0 + (dr.right - dr.left), :3]
    return np.ascontiguousarray(img)


_mss = None
def _screen(dr):
    global _mss
    import mss
    if _mss is None: _mss = mss.mss()
    s = _mss.grab({'left': dr.left, 'top': dr.top, 'width': dr.right - dr.left, 'height': dr.bottom - dr.top})
    return np.ascontiguousarray(np.asarray(s)[:, :, :3])


def grab(title, method='auto'):
    """반환: (BGR 이미지, [left, top, w, h] 화면 좌표, 사용한 방법) 또는 (None, None, 이유)"""
    h = find(title)
    if not h: return None, None, '게임 창을 찾지 못함 (제목 확인)'
    if u.IsIconic(h): return None, None, '게임 창이 최소화됨'
    wr, dr = rects(h)
    rect = [dr.left, dr.top, dr.right - dr.left, dr.bottom - dr.top]
    img = None; how = ''
    if method in ('auto', 'printwindow'):
        img = _printwindow(h, wr, dr); how = 'printwindow'
        if img is not None and img.size and img.max() < 8: img = None   # 검은 화면 = 실패
    if img is None and method in ('auto', 'screen'):
        img = _screen(dr); how = 'screen'
    if img is None: return None, None, '캡처 실패'
    return img, rect, how
