"""Windows のクリップボードを ctypes で読み書きする（ホットキーツール用）。

ホットキーツールは選択中の文字を Ctrl+C で読むので、そのあいだクリップボードの中身が
入れ替わります。save() と restore() で元の中身（文字・画像・ファイルなど）を戻します。
"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
user32.EnumClipboardFormats.restype = wintypes.UINT
user32.GetClipboardSequenceNumber.restype = wintypes.DWORD

kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HANDLE
kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalSize.argtypes = [wintypes.HANDLE]
kernel32.GlobalSize.restype = ctypes.c_size_t
kernel32.GlobalFree.argtypes = [wintypes.HANDLE]
kernel32.GlobalFree.restype = wintypes.HANDLE

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
# メモリブロックではなく GDI などのハンドルで持つ形式。保存できないので飛ばす
# （画像は CF_DIB の形でも入っているので、そちらで戻ります）
_SKIP = {2, 3, 9, 14, 0x80, 0x81, 0x82, 0x83, 0x8E}

Saved = list[tuple[int, bytes]]


class _Open:
    """クリップボードを開く。ほかのアプリが使用中なら少し待ってやり直す。"""

    def __enter__(self):
        for _ in range(50):
            if user32.OpenClipboard(None):
                return self
            time.sleep(0.01)
        raise OSError("クリップボードを開けませんでした（ほかのアプリが使用中）")

    def __exit__(self, *exc):
        user32.CloseClipboard()


def sequence() -> int:
    """クリップボードが書き換わるたびに増える番号。"""
    return user32.GetClipboardSequenceNumber()


def _read(h) -> bytes | None:
    size = kernel32.GlobalSize(h)
    if not size:
        return None
    p = kernel32.GlobalLock(h)
    if not p:
        return None
    try:
        return ctypes.string_at(p, size)
    finally:
        kernel32.GlobalUnlock(h)


def _put(fmt: int, data: bytes) -> None:
    h = kernel32.GlobalAlloc(GMEM_MOVEABLE, max(len(data), 1))
    if not h:
        return
    p = kernel32.GlobalLock(h)
    if not p:
        kernel32.GlobalFree(h)
        return
    ctypes.memmove(p, data, len(data))
    kernel32.GlobalUnlock(h)
    if not user32.SetClipboardData(fmt, h):
        kernel32.GlobalFree(h)  # 成功したときは OS が持つので解放しない


def save() -> Saved:
    """今のクリップボードの中身を、保存できる形式すべてについて取っておく。"""
    saved: Saved = []
    try:
        with _Open():
            fmt = 0
            while True:
                fmt = user32.EnumClipboardFormats(fmt)
                if not fmt:
                    break
                if fmt in _SKIP or 0x200 <= fmt <= 0x3FF:
                    continue
                h = user32.GetClipboardData(fmt)
                data = _read(h) if h else None
                if data is not None:
                    saved.append((fmt, data))
    except OSError:
        pass
    return saved


def restore(saved: Saved) -> None:
    """save() で取っておいた中身に戻す。"""
    with _Open():
        user32.EmptyClipboard()
        for fmt, data in saved:
            _put(fmt, data)


def get_text() -> str | None:
    with _Open():
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        data = _read(h)
    if data is None:
        return None
    return data.decode("utf-16-le", errors="replace").split("\0", 1)[0]


def set_text(text: str) -> None:
    with _Open():
        user32.EmptyClipboard()
        _put(CF_UNICODETEXT, text.encode("utf-16-le") + b"\0\0")


def wait_for_change(before: int, timeout: float = 0.8) -> bool:
    """sequence() が before から変わるまで待つ。変わらなければ False。"""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if sequence() != before:
            time.sleep(0.03)  # 書き込みが続いていることがあるので少し待つ
            return True
        time.sleep(0.01)
    return False
