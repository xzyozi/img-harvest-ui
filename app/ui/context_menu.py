"""テキスト入力欄の右クリックメニュー(コピー / 貼り付け)。

旧版(SC_Viewer v13)は、URL の入力欄に「コピー」「貼り付け」、画像 URL の表示欄に「コピー」を出していた。
同じ内容を、tkinter の Entry に付ける。
"""

import sys
import tkinter as tk
from tkinter import ttk

EntryWidget = tk.Entry | ttk.Entry


class EditMenu:
    """Entry に右クリックメニューを付ける。

    paste=False なら「コピー」だけを出す(読み取り専用の表示欄用)。
    copy_all_when_no_selection=True なら、選択がないときに全文をコピーする(URL の表示欄用)。
    """

    def __init__(self, widget: EntryWidget, *, paste: bool, copy_all_when_no_selection: bool = False) -> None:
        self.widget = widget
        self._paste_enabled = paste
        self._copy_all = copy_all_when_no_selection
        self.menu = tk.Menu(widget, tearoff=False)
        self.menu.add_command(label="コピー", command=self.copy)
        if paste:
            self.menu.add_command(label="貼り付け", command=self.paste)
        # macOS の右ボタンは Button-2(Control+クリックも右クリック扱い)。それ以外は Button-3
        if sys.platform == "darwin":
            widget.bind("<Button-2>", self._popup, add="+")
            widget.bind("<Control-Button-1>", self._popup, add="+")
        else:
            widget.bind("<Button-3>", self._popup, add="+")

    # --- 操作 ---

    def _selection(self) -> str:
        try:
            first, last = self.widget.index("sel.first"), self.widget.index("sel.last")
        except tk.TclError:
            return ""  # 選択なし
        return str(self.widget.get())[first:last]

    def copy(self) -> None:
        """選択中の文字列をクリップボードへ入れる。選択がなければ、設定に応じて全文を入れる。"""
        text = self._selection()
        if not text and self._copy_all:
            text = str(self.widget.get())
        if not text:
            return
        self.widget.clipboard_clear()
        self.widget.clipboard_append(text)

    def _editable(self) -> bool:
        return str(self.widget.cget("state")) == "normal"

    def paste(self) -> None:
        """クリップボードの文字列を、カーソル位置へ入れる。選択中なら置き換える。"""
        if not self._paste_enabled or not self._editable():
            return
        try:
            text = self.widget.clipboard_get()
        except tk.TclError:
            return  # クリップボードが空、または文字列でない
        text = "".join(text.splitlines()).strip()  # 1行の入力欄なので、改行と前後の空白は除く
        if not text:
            return
        try:
            self.widget.delete("sel.first", "sel.last")
        except tk.TclError:
            pass  # 選択なし
        self.widget.insert(self.widget.index(tk.INSERT), text)

    # --- 表示 ---

    def _clipboard_has_text(self) -> bool:
        try:
            return bool(self.widget.clipboard_get())
        except tk.TclError:
            return False

    def restyle(self, **options: str) -> None:
        """メニューの色を変える(テーマの切り替え用)。"""
        self.menu.configure(**options)

    def refresh(self) -> None:
        """メニューを開く直前に、項目の有効・無効を現在の状態に合わせる。"""
        can_copy = bool(self._selection()) or (self._copy_all and bool(str(self.widget.get())))
        self.menu.entryconfigure(0, state=tk.NORMAL if can_copy else tk.DISABLED)
        if self._paste_enabled:
            can_paste = self._editable() and self._clipboard_has_text()
            self.menu.entryconfigure(1, state=tk.NORMAL if can_paste else tk.DISABLED)

    def _popup(self, event: tk.Event) -> str:
        self.widget.focus_set()
        self.refresh()
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()
        return "break"
