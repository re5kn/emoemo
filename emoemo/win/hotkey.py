"""ホットキーで絵文字を足す常駐ツール（Windows 専用の試作）。

    python -m emoemo.win.hotkey                  # Ctrl+Shift+E で候補を出す
    python -m emoemo.win.hotkey --mode auto      # 候補を出さず、1番目の絵文字をすぐ足す
    python -m emoemo.win.hotkey --select-all     # 選択しなくても、入力欄の文全体を対象にする

使い方:
  1. Teams などの入力欄で文を書き、絵文字を足したい文を選択する（Ctrl+A で全選択など）
  2. Ctrl+Shift+E を押す
  3. 候補が出たら Tab で1番目、1〜3 でその番号の絵文字が文の末尾に入る。Esc で閉じる

中の動き: Ctrl+C で選択中の文字をコピー → このPCの中で推薦 → 選択の末尾へ移動して絵文字を入力。
コピーのために使ったクリップボードは、元の中身に戻します。入力した文字をどこにも送りません。
終了は、このウィンドウで Ctrl+C。
"""
from __future__ import annotations

import argparse
import ctypes
import queue
import threading
import time
import tkinter as tk
import winsound

import keyboard
import uiautomation as auto

from ..compose import append_emoji
from ..suggester import DEFAULT_MODEL, DEFAULT_THRESHOLD, EmojiSuggester, Suggestion
from ..text import last_sentence
from . import clipboard
from .app import Popup
from .uia import read_focused_field

PICK_KEYS = ["1", "2", "3"]
MODIFIERS = ["ctrl", "shift", "alt", "windows"]


class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def mouse_rect() -> tuple[int, int, int, int]:
    p = _Point()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
    return (p.x, p.y, p.x, p.y + 16)


def beep() -> None:
    winsound.MessageBeep(winsound.MB_ICONASTERISK)


class HotkeyApp:
    def __init__(self, args):
        self.args = args
        self.root = tk.Tk()
        self.root.withdraw()
        self.popup = Popup(self.root)
        self.popup.hint.configure(text="  Tab/1-3:追加  Esc:閉じる")
        self.ui: queue.Queue = queue.Queue()    # 画面スレッドへの依頼
        self.jobs: queue.Queue = queue.Queue()  # 作業スレッドへの依頼
        self.suggester: EmojiSuggester | None = None
        self.current: list[Suggestion] = []
        self.pending: tuple[str, clipboard.Saved] | None = None  # 候補表示中の (選択文, 元のクリップボード)
        self.hotkeys: list = []
        self.hook = None
        self.hide_at = 0.0
        self.busy = False

    # ---- ホットキー ----
    def on_hotkey(self):
        if self.suggester is None:
            print("まだモデルを読み込み中です。少し待ってからもう一度押してください。")
            return
        if not self.busy:
            self.busy = True
            self.jobs.put(("suggest",))

    def _wait_keys_released(self, timeout: float = 2.0) -> None:
        """ホットキーの Ctrl/Shift が押されたままだと Ctrl+C が別の操作になるので、離すまで待つ。"""
        keys = MODIFIERS + [k.strip() for k in self.args.hotkey.split("+")]
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if not any(keyboard.is_pressed(k) for k in keys):
                return
            time.sleep(0.02)
        print("キーが押されたままのようです。続けます。")

    # ---- 作業スレッド（コピー・推薦・挿入） ----
    def worker(self):
        print("モデルを読み込み中...（初回はダウンロードのため数分かかります）")
        self.suggester = EmojiSuggester(
            model_name=self.args.model, threshold=self.args.threshold, top_k=3
        )
        print(f"準備完了。文を選択して {self.args.hotkey} を押すと、絵文字を足します。")
        with auto.UIAutomationInitializerInThread():
            while True:
                job = self.jobs.get()
                shown = False
                try:
                    if job[0] == "suggest":
                        shown = self._suggest()
                    elif job[0] == "insert":
                        self._insert(*job[1:])
                except Exception as e:  # noqa: BLE001  1回の失敗で常駐を止めない
                    print(f"エラー: {e}")
                finally:
                    if job[0] == "suggest" and not shown:
                        self.busy = False  # 候補を出したときは、閉じた時点で解除する

    def _suggest(self) -> bool:
        """選択中の文を読んで推薦する。候補ウィンドウを出したら True。"""
        self._wait_keys_released()
        saved = clipboard.save()
        try:
            if self.args.select_all:
                keyboard.send("ctrl+a")
                time.sleep(0.05)
            before = clipboard.sequence()
            keyboard.send("ctrl+c")
            text = clipboard.get_text() if clipboard.wait_for_change(before) else None
        finally:
            clipboard.restore(saved)
        if not text or not text.strip():
            print("文字が選択されていません（文を選択してから押してください）")
            beep()
            return False
        found = self.suggester.suggest(text)
        if self.args.debug:
            top = self.suggester.scores(last_sentence(text) or text)[:3]
            print("[debug] " + ", ".join(f"{s.emoji}{s.score:.3f}" for s in top))
        if not found:
            print("合う絵文字が見つかりませんでした")
            beep()
            return False
        if self.args.mode == "auto":
            self._insert(text, found[0].emoji, saved)
            return False
        info = read_focused_field()
        anchor = info.caret_rect or info.element_rect or mouse_rect()
        self.ui.put(("show", found, anchor, text, saved))
        return True

    def _insert(self, text: str, emoji: str, saved: clipboard.Saved):
        if self.args.paste:
            # 選択範囲を「文＋絵文字」で貼り替える（書式やメンションは消えることがあります）
            clipboard.set_text(append_emoji(text, emoji))
            keyboard.send("ctrl+v")
            time.sleep(0.3)  # 貼り付けが終わる前に戻すと元の中身が貼られるため
            clipboard.restore(saved)
        else:
            # 選択を解除して末尾へ移動し、絵文字を打ち込む（書式やメンションはそのまま）
            keyboard.send("right")
            time.sleep(0.03)
            keyboard.write(emoji)

    # ---- 候補表示中だけ Tab / 1-3 / Esc を横取りする ----
    def _grab_keys(self):
        self._release_keys()
        self.hotkeys.append(keyboard.add_hotkey("tab", lambda: self.ui.put(("pick", 0)), suppress=True))
        for i, k in enumerate(PICK_KEYS[: len(self.current)]):
            self.hotkeys.append(keyboard.add_hotkey(k, lambda i=i: self.ui.put(("pick", i)), suppress=True))
        self.hotkeys.append(keyboard.add_hotkey("esc", lambda: self.ui.put(("close",)), suppress=True))
        watched = {"tab", "esc", *PICK_KEYS[: len(self.current)]}

        def other_key(e):
            if e.event_type == "down" and e.name not in watched:
                self.ui.put(("close",))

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
        self.pending = None
        self.busy = False

    # ---- 画面スレッド ----
    def pump(self):
        try:
            while True:
                ev = self.ui.get_nowait()
                kind = ev[0]
                if kind == "show":
                    _, self.current, anchor, text, saved = ev
                    self.pending = (text, saved)
                    self.popup.show(self.current, anchor)
                    self._grab_keys()
                    self.hide_at = time.monotonic() + self.args.timeout
                elif kind == "pick" and self.current and self.pending:
                    i = ev[1]
                    emoji = self.current[i].emoji if i < len(self.current) else None
                    text, saved = self.pending
                    self._close()
                    if emoji:
                        self.jobs.put(("insert", text, emoji, saved))
                elif kind == "close":
                    self._close()
        except queue.Empty:
            pass
        if self.popup.visible and time.monotonic() > self.hide_at:
            self._close()
        self.root.after(30, self.pump)

    def run(self):
        keyboard.add_hotkey(self.args.hotkey, self.on_hotkey, suppress=True)
        threading.Thread(target=self.worker, daemon=True).start()
        self.root.after(30, self.pump)
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            pass
        finally:
            self._release_keys()
            keyboard.unhook_all()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="emoemo.win.hotkey", description="ホットキーで絵文字を足す常駐ツール（試作）")
    ap.add_argument("--hotkey", default="ctrl+shift+e", help="呼び出すキー（既定: ctrl+shift+e）")
    ap.add_argument("--mode", choices=["popup", "auto"], default="popup",
                    help="popup: 候補を最大3つ出して選ぶ（既定） / auto: 1番目をすぐ足す")
    ap.add_argument("--select-all", action="store_true",
                    help="押したときに Ctrl+A で全選択してから読む（選択の手間を省く）")
    ap.add_argument("--paste", action="store_true",
                    help="末尾に打ち込む代わりに、選択範囲を「文＋絵文字」で貼り替える")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    ap.add_argument("--timeout", type=float, default=8.0, help="候補を自動で閉じるまでの秒数")
    ap.add_argument("--debug", action="store_true", help="推薦のたびにスコアを表示")
    args = ap.parse_args(argv)
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # 座標を実ピクセルでそろえる
    except Exception:  # noqa: BLE001
        pass
    app = HotkeyApp(args)

    def tick():  # 定期的に Python に制御を戻し、Ctrl+C を効かせる
        app.root.after(200, tick)

    tick()
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
