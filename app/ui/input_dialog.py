"""テーマに従う、1行の入力ダイアログ。

標準の `tkinter.simpledialog` は、従来の Tk 部品(tk.Label など)で作られており、ttk のテーマも
背景色も反映されない。ここでは ttk の部品と、テーマの背景色で作る。
"""

import tkinter as tk
from tkinter import ttk

from app.ui.theme import Theme


class TextInputDialog:
    """OK で入力した文字列を、キャンセル(Esc、閉じる)で None を result に入れて閉じる。"""

    def __init__(self, parent: tk.Misc, title: str, prompt: str, theme: Theme, initial: str = "") -> None:
        self.result: str | None = None
        self.window = tk.Toplevel(parent)
        self.window.title(title)
        self.window.configure(background=theme.bg)
        self.window.resizable(False, False)
        self.window.transient(parent.winfo_toplevel())

        body = ttk.Frame(self.window, padding=14)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(body, text=prompt, justify=tk.LEFT).pack(anchor=tk.W)
        self.var = tk.StringVar(value=initial)
        self.entry = ttk.Entry(body, textvariable=self.var, width=34)
        self.entry.pack(fill=tk.X, pady=(8, 12))
        buttons = ttk.Frame(body)
        buttons.pack(fill=tk.X)
        self.cancel_button = ttk.Button(buttons, text="キャンセル", command=self.cancel)
        self.cancel_button.pack(side=tk.RIGHT)
        self.ok_button = ttk.Button(buttons, text="OK", command=self.ok)
        self.ok_button.pack(side=tk.RIGHT, padx=(0, 6))

        self.window.bind("<Return>", lambda _event: self.ok())
        self.window.bind("<Escape>", lambda _event: self.cancel())
        self.window.protocol("WM_DELETE_WINDOW", self.cancel)
        self._center_over(parent)
        self.entry.focus_set()
        self.entry.selection_range(0, tk.END)

    def _center_over(self, parent: tk.Misc) -> None:
        self.window.update_idletasks()
        top = parent.winfo_toplevel()
        width, height = self.window.winfo_reqwidth(), self.window.winfo_reqheight()
        x = top.winfo_rootx() + max(0, (top.winfo_width() - width) // 2)
        y = top.winfo_rooty() + max(0, (top.winfo_height() - height) // 3)
        self.window.geometry(f"+{x}+{y}")

    def ok(self) -> None:
        self.result = self.var.get()
        self._close()

    def cancel(self) -> None:
        self.result = None
        self._close()

    def _close(self) -> None:
        if self.window.winfo_exists():
            self.window.destroy()


def ask_text(parent: tk.Misc, title: str, prompt: str, theme: Theme, initial: str = "") -> str | None:
    """入力ダイアログを開き、閉じるまで待つ。OK なら入力した文字列、キャンセルなら None。"""
    dialog = TextInputDialog(parent, title, prompt, theme, initial)
    try:
        dialog.window.grab_set()  # 親のウィンドウを操作できないようにする
    except tk.TclError:
        pass  # まだ表示されていない場合は、グラブせずに待つ
    parent.wait_window(dialog.window)
    return dialog.result
