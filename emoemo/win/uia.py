"""UI Automation で「いまフォーカスがある入力欄」の文字とカーソル位置を読む。

uiautomation パッケージ（pip install uiautomation）を使います。Windows 専用です。
呼び出すスレッドで COM の初期化が必要なので、別スレッドから使うときは
`with auto.UIAutomationInitializerInThread():` の中で呼んでください。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
from dataclasses import dataclass, field

import uiautomation as auto

TEXT_EDIT_PATTERN_ID = 10032  # IME の変換中の範囲が取れる（対応アプリのみ）


@dataclass
class FieldInfo:
    """フォーカス中の入力欄から読み取れた情報。読めなかった項目は None。"""

    process: str = ""
    pid: int = 0
    control_type: str = ""
    class_name: str = ""
    name: str = ""
    patterns: list[str] = field(default_factory=list)
    text_before_caret: str | None = None  # カーソルより前の文字列（推薦に使う）
    full_text: str | None = None
    caret_rect: tuple[int, int, int, int] | None = None  # 画面座標 (left, top, right, bottom)
    caret_source: str = ""  # どの方法でカーソル位置が取れたか
    element_rect: tuple[int, int, int, int] | None = None
    composing: bool | None = None  # IME 変換中か（分かる場合のみ）
    is_password: bool = False
    error: str = ""

    @property
    def readable(self) -> bool:
        return self.text_before_caret is not None or self.full_text is not None


def _process_name(pid: int) -> str:
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return str(pid)
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
        return str(pid)
    finally:
        k32.CloseHandle(h)


def _rect(r) -> tuple[int, int, int, int] | None:
    if r is None:
        return None
    t = (int(r.left), int(r.top), int(r.right), int(r.bottom))
    return None if t[2] - t[0] <= 0 and t[3] - t[1] <= 0 and t[0] == 0 else t


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hwndActive", wt.HWND),
        ("hwndFocus", wt.HWND), ("hwndCapture", wt.HWND), ("hwndMenuOwner", wt.HWND),
        ("hwndMoveSize", wt.HWND), ("hwndCaret", wt.HWND), ("rcCaret", wt.RECT),
    ]


def win32_caret_rect() -> tuple[int, int, int, int] | None:
    """Win32 のシステムキャレット位置（古いアプリ向けの予備手段）。"""
    info = _GUITHREADINFO(cbSize=ctypes.sizeof(_GUITHREADINFO))
    if not ctypes.windll.user32.GetGUIThreadInfo(0, ctypes.byref(info)) or not info.hwndCaret:
        return None
    pt = wt.POINT(info.rcCaret.left, info.rcCaret.top)
    ctypes.windll.user32.ClientToScreen(info.hwndCaret, ctypes.byref(pt))
    h = info.rcCaret.bottom - info.rcCaret.top
    return (pt.x, pt.y, pt.x + 1, pt.y + max(h, 1))


def _caret_from_text_pattern(tp) -> tuple[int, int, int, int] | None:
    sel = tp.GetSelection()
    if not sel:
        return None
    rng = sel[0]
    rects = rng.GetBoundingRectangles()
    if rects:
        r = rects[-1]
        return (r.right, r.top, r.right + 1, r.bottom)
    # 選択範囲が空（ただのカーソル）だと矩形が返らないことが多いので、
    # 1文字前まで広げて、その右端をカーソル位置とみなす
    r2 = rng.Clone()
    r2.MoveEndpointByUnit(auto.TextPatternRangeEndpoint.Start, auto.TextUnit.Character, -1)
    rects = r2.GetBoundingRectangles()
    if rects:
        r = rects[-1]
        return (r.right, r.top, r.right + 1, r.bottom)
    return None


def read_focused_field(include_full_text: bool = False) -> FieldInfo:
    info = FieldInfo()
    try:
        c = auto.GetFocusedControl()
        if c is None:
            info.error = "フォーカス中の要素がありません"
            return info
        info.control_type = c.ControlTypeName
        info.class_name = c.ClassName
        info.name = (c.Name or "")[:60]
        info.pid = c.ProcessId
        info.process = _process_name(info.pid)
        info.element_rect = _rect(c.BoundingRectangle)
        info.is_password = bool(getattr(c, "IsPassword", False))
        if info.is_password:
            return info  # パスワード欄は読まない

        tp = c.GetPattern(auto.PatternId.TextPattern)
        vp = c.GetPattern(auto.PatternId.ValuePattern)
        try:  # uiautomation の版によっては未対応
            tep = c.GetPattern(TEXT_EDIT_PATTERN_ID)
        except Exception:  # noqa: BLE001
            tep = None
        info.patterns = [n for n, p in (("Text", tp), ("Value", vp), ("TextEdit", tep)) if p]

        if tp:
            doc = tp.DocumentRange
            sel = tp.GetSelection()
            if sel:
                before = doc.Clone()
                before.MoveEndpointByRange(
                    auto.TextPatternRangeEndpoint.End, sel[0], auto.TextPatternRangeEndpoint.Start
                )
                info.text_before_caret = before.GetText(-1)
            if include_full_text or not sel:
                info.full_text = doc.GetText(-1)
            try:
                info.caret_rect = _caret_from_text_pattern(tp)
                if info.caret_rect:
                    info.caret_source = "TextPattern"
            except Exception as ex:  # noqa: BLE001
                info.error = f"caret: {ex}"
        if info.text_before_caret is None and vp:
            # ValuePattern ではカーソル位置が分からないので、全文の末尾にカーソルがあるとみなす
            info.full_text = vp.Value
            info.text_before_caret = info.full_text
        if tep:
            try:
                comp = tep.GetActiveComposition()
                info.composing = bool(comp and comp.GetText(-1))
            except Exception:  # noqa: BLE001
                pass
        if info.caret_rect is None:
            info.caret_rect = win32_caret_rect()
            if info.caret_rect:
                info.caret_source = "Win32Caret"
    except Exception as ex:  # noqa: BLE001
        info.error = str(ex)
    return info
