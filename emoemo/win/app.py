"""絵文字推薦の常駐アプリ（Windows 専用の試作）。

    python -m emoemo.win.app                 # すべてのアプリで動く
    python -m emoemo.win.app --apps ms-teams.exe,notepad.exe   # 指定アプリだけ

動き:
  1. 0.15秒ごとに、フォーカス中の入力欄の「カーソルより前の文字」を UI Automation で読む
  2. 「。」「！」などを打った直後か、1秒手が止まったら、最後の1文から絵文字を推薦
  3. カーソルの近くに候補を表示。Tab で1番目、1〜3 で番号の絵文字を挿入、Esc で閉じる
     （それ以外のキーを押すか、数秒たつと自動で閉じます）

推薦はすべてこのPCの中で計算し、入力した文字をどこにも送りません。
パスワード欄は読みません。終了は、このウィンドウで Ctrl+C。
"""
from __future__ import annotations

import argparse
import ctypes
import os
import queue
import threading
import time
import tkinter as tk

import keyboard
import uiautomation as auto

from ..suggester import DEFAULT_MODEL, DEFAULT_THRESHOLD, EmojiSuggester, Suggestion
from ..text import TriggerState, last_sentence
from .uia import read_focused_field

PICK_KEYS = ["1", "2", "3"]

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000


class Popup:
    """フォーカスを奪わない小さな候補ウィンドウ。

    表示・非表示のたびにウィンドウを出し入れするとフォーカスが移ることがあるので、
    常に表示したまま、非表示のときは画面外に置いておく。
    """

    OFFSCREEN = "+-10000+-10000"

    def __init__(self, root: tk.Tk):
        self.top = tk.Toplevel(root)
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.top.configure(bg="#444")
        self.frame = tk.Frame(self.top, bg="#ffffff", padx=6, pady=4)
        self.frame.pack(padx=1, pady=1)
        self.items = tk.Label(self.frame, bg="#ffffff", font=("Segoe UI Emoji", 14))
        self.items.pack(side="left")
        self.hint = tk.Label(self.frame, bg="#ffffff", fg="#888", font=("Yu Gothic UI", 9),
                             text="  Tab/1-3:挿入  Esc:閉じる")
        self.hint.pack(side="left")
        self.top.geometry(self.OFFSCREEN)
        self.top.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(self.top.winfo_id()) or self.top.winfo_id()
        style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ctypes.windll.user32.SetWindowLongW(
            hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST
        )
        self.visible = False

    def show(self, suggestions: list[Suggestion], anchor: tuple[int, int, int, int]):
        self.items.configure(text="  ".join(f"{i + 1}{s.emoji}" for i, s in enumerate(suggestions)))
        self.top.update_idletasks()
        left, _top, _right, bottom = anchor
        w, h = self.top.winfo_reqwidth(), self.top.winfo_reqheight()
        sw, sh = self.top.winfo_screenwidth(), self.top.winfo_screenheight()
        x = min(max(left, 0), sw - w)
        y = bottom + 4
        if y + h > sh:  # 画面の下にはみ出すならカーソルの上に出す
            y = max(anchor[1] - h - 4, 0)
        self.top.geometry(f"+{x}+{y}")
        self.visible = True

    def hide(self):
        if self.visible:
            self.top.geometry(self.OFFSCREEN)
            self.visible = False


class App:
    def __init__(self, args):
        self.args = args
        self.apps = {a.strip().lower() for a in args.apps.split(",")} if args.apps else None
        self.events: queue.Queue = queue.Queue()
        self.root = tk.Tk()
        self.root.withdraw()
        self.popup = Popup(self.root)
        self.suggester: EmojiSuggester | None = None
        self.current: list[Suggestion] = []
        self.shown_text: str | None = None
        self.hotkeys: list = []
        self.hook = None
        self.hide_at = 0.0
        self.running = True

    # ---- 監視スレッド（UI Automation で入力欄を読む） ----
    def watch(self):
        print("モデルを読み込み中...（初回はダウンロードのため数分かかります）")
        self.suggester = EmojiSuggester(
            model_name=self.args.model, threshold=self.args.threshold, top_k=3
        )
        print("準備完了。入力欄で文を書くと、絵文字の候補が出ます。")
        trigger = TriggerState(pause=self.args.pause)
        my_pid = os.getpid()
        last_sentence_shown = None
        with auto.UIAutomationInitializerInThread():
            while self.running:
                time.sleep(0.15)
                info = read_focused_field()
                text = info.text_before_caret
                if info.pid == my_pid:
                    continue
                if self.popup.visible and text != self.shown_text:
                    self.events.put(("hide",))
                if text is None or info.is_password:
                    continue
                if self.apps is not None and info.process.lower() not in self.apps:
                    continue
                if not trigger.update(text, time.monotonic()) or info.composing:
                    continue
                sentence = last_sentence(text)
                if sentence == last_sentence_shown:
                    continue  # 同じ文に二度出さない（挿入後・Esc後の再表示を防ぐ）
                found = self.suggester.suggest(text)
                if self.args.debug:
                    top = self.suggester.scores(sentence)[:3]
                    print(f"[debug] {sentence!r} → " + ", ".join(f"{s.emoji}{s.score:.3f}" for s in top))
                if not found:
                    continue
                anchor = info.caret_rect or info.element_rect
                if anchor is None:
                    continue
                last_sentence_shown = sentence
                self.events.put(("show", found, anchor, text))

    # ---- キー操作（候補表示中だけ Tab / 1-3 / Esc を横取りする） ----
    def _grab_keys(self):
        self._release_keys()
        self.hotkeys.append(keyboard.add_hotkey("tab", lambda: self.events.put(("pick", 0)), suppress=True))
        for i, k in enumerate(PICK_KEYS[: len(self.current)]):
            self.hotkeys.append(keyboard.add_hotkey(k, lambda i=i: self.events.put(("pick", i)), suppress=True))
        self.hotkeys.append(keyboard.add_hotkey("esc", lambda: self.events.put(("close",)), suppress=True))

        watched = {"tab", "esc", *PICK_KEYS[: len(self.current)]}

        def other_key(e):
            if e.event_type == "down" and e.name not in watched:
                self.events.put(("close",))

        self.hook = keyboard.hook(other_key)

    def _release_keys(self):
        for h in self.hotkeys:
            try:
                keyboard.remove_hotkey(h)
            except (KeyError, ValueError):
                pass
        self.hotkeys.clear()
        if self.hook is not None:
            keyboard.unhook(self.hook)
            self.hook = None

    def _close(self):
        self.popup.hide()
        self._release_keys()
        self.current = []

    # ---- メインスレッド（画面） ----
    def pump(self):
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "show":
                    _, self.current, anchor, self.shown_text = ev
                    self.popup.show(self.current, anchor)
                    self._grab_keys()
                    self.hide_at = time.monotonic() + self.args.timeout
                elif kind == "pick" and self.current:
                    i = ev[1]
                    if i < len(self.current):
                        emoji = self.current[i].emoji
                        self._close()
                        keyboard.write(emoji)  # Unicode 入力としてカーソル位置に打ち込む
                    else:
                        self._close()
                elif kind in ("close", "hide"):
                    self._close()
        except queue.Empty:
            pass
        if self.popup.visible and time.monotonic() > self.hide_at:
            self._close()
        if self.running:
            self.root.after(30, self.pump)

    def run(self):
        threading.Thread(target=self.watch, daemon=True).start()
        self.root.after(30, self.pump)
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            pass
        finally:
            self.running = False
            self._release_keys()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="emoemo.win.app", description="絵文字推薦の常駐アプリ（試作）")
    ap.add_argument("--apps", help="対象アプリの実行ファイル名（カンマ区切り）。例: ms-teams.exe,notepad.exe")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    ap.add_argument("--pause", type=float, default=1.0, help="手が止まってから推薦するまでの秒数")
    ap.add_argument("--timeout", type=float, default=5.0, help="候補を自動で閉じるまでの秒数")
    ap.add_argument("--debug", action="store_true", help="推薦のたびにスコアを表示")
    args = ap.parse_args(argv)
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # 座標を実ピクセルでそろえる
    except Exception:  # noqa: BLE001
        pass
    app = App(args)

    def tick():  # 定期的に Python に制御を戻し、Ctrl+C を効かせる
        app.root.after(200, tick)

    tick()
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
