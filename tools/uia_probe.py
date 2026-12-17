"""Teams などの入力欄が UI Automation で読めるかを確かめる小さなツール（Windows 専用）。

使い方:
    python tools/uia_probe.py            # 0.5秒ごとにフォーカス中の入力欄を調べて表示
    python tools/uia_probe.py --marker   # 読み取ったカーソル位置に赤い印を出す
    python tools/uia_probe.py --log probe.txt  # 結果をファイルにも保存

起動したら Teams のチャット入力欄をクリックして文字を打ってみてください。
「カーソルより前の文字」と「カーソル位置」が表示されれば、常駐アプリが使えます。
Ctrl+C で終了すると、アプリごとの読み取り結果のまとめを表示します。

※ 表示・保存はこのPCの中だけで行い、どこにも送信しません。
   ログをだれかに見せるときは、入力した文字が含まれる点に注意してください（--no-text で文字を伏せられます）。
"""
from __future__ import annotations

import argparse
import ctypes
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from emoemo.win.uia import FieldInfo, read_focused_field  # noqa: E402


def fmt(info: FieldInfo, show_text: bool) -> str:
    def t(s):
        if s is None:
            return "（読めない）"
        if not show_text:
            return f"<{len(s)}文字>"
        s = s.replace("\n", "⏎")
        return ("…" + s[-40:]) if len(s) > 40 else s

    lines = [
        f"[{time.strftime('%H:%M:%S')}] {info.process}  種類={info.control_type}  class={info.class_name}",
        f"    対応パターン: {', '.join(info.patterns) or 'なし'}",
        f"    カーソルより前の文字: {t(info.text_before_caret)}",
        f"    カーソル位置: {info.caret_rect or '（取れない）'}  取得方法={info.caret_source or '-'}"
        f"   入力欄の位置: {info.element_rect}",
    ]
    if info.is_password:
        lines.append("    パスワード欄のため読み取りません")
    if info.composing is not None:
        lines.append(f"    IME変換中: {info.composing}")
    if info.error:
        lines.append(f"    エラー: {info.error}")
    return "\n".join(lines)


class Marker:
    """読み取ったカーソル位置に小さな赤い四角を表示する。"""

    def __init__(self):
        import tkinter as tk

        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg="red")
        self.root.geometry("6x6+-100+-100")
        self.root.update()

    def move(self, rect):
        if rect:
            l, t, r, b = rect
            self.root.geometry(f"4x{max(b - t, 6)}+{l}+{t}")
        else:
            self.root.geometry("6x6+-100+-100")
        self.root.update()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("--marker", action="store_true", help="カーソル位置に赤い印を表示")
    ap.add_argument("--log", help="結果を追記するファイル")
    ap.add_argument("--no-text", action="store_true", help="入力した文字を表示せず文字数だけ出す")
    args = ap.parse_args()

    try:  # 高DPI画面で座標がずれないようにする
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001
        pass

    marker = Marker() if args.marker else None
    log = open(args.log, "a", encoding="utf-8") if args.log else None
    summary: dict[str, dict] = {}
    last = None
    print("入力欄をクリックして文字を打ってみてください。Ctrl+C で終了します。\n")
    try:
        while True:
            info = read_focused_field()
            key = (info.process, info.control_type, info.class_name, info.text_before_caret,
                   info.caret_rect, info.error)
            if key != last:
                last = key
                out = fmt(info, not args.no_text)
                print(out + "\n")
                if log:
                    log.write(out + "\n\n")
                    log.flush()
                s = summary.setdefault(info.process or "?", {"text": False, "caret": False, "n": 0})
                s["n"] += 1
                s["text"] |= bool(info.text_before_caret)
                s["caret"] |= info.caret_rect is not None
            if marker:
                marker.move(info.caret_rect)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    print("\n==== まとめ ====")
    for proc, s in summary.items():
        verdict = "OK" if s["text"] and s["caret"] else ("文字だけOK" if s["text"] else "NG")
        line = f"{proc:30s} 文字: {'○' if s['text'] else '×'}  カーソル位置: {'○' if s['caret'] else '×'}  → {verdict}"
        print(line)
        if log:
            log.write(line + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
