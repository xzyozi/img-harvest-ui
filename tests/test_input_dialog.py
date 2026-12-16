"""テーマに従う入力ダイアログ(ジャンプの番号入力などに使う)。

ルートは非表示でフォーカスがないため、キーのイベントは送れない。ダイアログの操作は、ask_text が待っている間に、
作られたダイアログを直接呼んで行う。キーの割り当ては、バインドの有無で確認する。
"""

from collections.abc import Callable, Iterator
import tkinter as tk
from tkinter import ttk

import pytest

from app.ui import input_dialog
from app.ui.input_dialog import TextInputDialog, ask_text
from app.ui.theme import DARK, LIGHT, Theme, apply_ttk_theme


@pytest.fixture
def root(session_tk_root: tk.Tk) -> Iterator[tk.Tk]:
    yield session_tk_root  # セッション全体で共有するルート(conftest.py)
    for child in session_tk_root.winfo_children():
        child.destroy()


@pytest.fixture
def created(monkeypatch: pytest.MonkeyPatch) -> list[TextInputDialog]:
    """ask_text が作ったダイアログを記録する。"""
    dialogs: list[TextInputDialog] = []

    class Recording(TextInputDialog):
        def __init__(self, *args: object, **kwargs: object) -> None:
            super().__init__(*args, **kwargs)  # type: ignore[arg-type]
            dialogs.append(self)

    monkeypatch.setattr(input_dialog, "TextInputDialog", Recording)
    return dialogs


def _find(widget: tk.Misc) -> list[tk.Misc]:
    found: list[tk.Misc] = []
    for child in widget.winfo_children():
        found.append(child)
        found.extend(_find(child))
    return found


def _later(root: tk.Tk, created: list[TextInputDialog], action: Callable[[TextInputDialog], None]) -> None:
    """ask_text が待っている間に、ダイアログを操作する。固まらないよう、必ず閉じる安全装置も付ける。"""

    def run() -> None:
        try:
            assert created, "ダイアログが開いていない"
            action(created[0])
        finally:
            if created and created[0].window.winfo_exists():
                created[0].cancel()

    root.after(30, run)


def test_ok_returns_the_typed_text(root: tk.Tk, created: list[TextInputDialog]) -> None:
    def type_and_ok(dialog: TextInputDialog) -> None:
        dialog.var.set("3")
        dialog.ok()

    _later(root, created, type_and_ok)

    assert ask_text(root, "ジャンプ", "番号を入力してください", DARK) == "3"


def test_cancel_returns_none(root: tk.Tk, created: list[TextInputDialog]) -> None:
    def type_and_cancel(dialog: TextInputDialog) -> None:
        dialog.var.set("3")
        dialog.cancel()

    _later(root, created, type_and_cancel)

    assert ask_text(root, "ジャンプ", "番号を入力してください", DARK) is None


def test_the_ok_and_cancel_buttons_work(root: tk.Tk, created: list[TextInputDialog]) -> None:
    def press_ok(dialog: TextInputDialog) -> None:
        dialog.var.set("7")
        dialog.ok_button.invoke()

    _later(root, created, press_ok)
    assert ask_text(root, "t", "p", DARK) == "7"

    created.clear()
    _later(root, created, lambda dialog: dialog.cancel_button.invoke())
    assert ask_text(root, "t", "p", DARK) is None


def test_the_safety_net_closes_a_dialog_the_test_forgot_to_close(root: tk.Tk, created: list[TextInputDialog]) -> None:
    _later(root, created, lambda dialog: None)  # 何も操作しなくても、安全装置で閉じる(キャンセル扱い)

    assert ask_text(root, "t", "p", DARK) is None


def test_empty_input_is_an_empty_string_not_none(root: tk.Tk, created: list[TextInputDialog]) -> None:
    _later(root, created, lambda dialog: dialog.ok())

    assert ask_text(root, "t", "p", DARK) == ""  # キャンセル(None)と区別できる


def test_return_escape_and_close_are_bound(root: tk.Tk) -> None:
    dialog = TextInputDialog(root, "t", "p", DARK)
    try:
        assert dialog.window.bind("<Return>")
        assert dialog.window.bind("<Escape>")
        assert dialog.window.protocol("WM_DELETE_WINDOW")
    finally:
        dialog.cancel()


def test_initial_text_is_preselected_for_overtyping(root: tk.Tk) -> None:
    dialog = TextInputDialog(root, "t", "p", DARK, initial="12")
    try:
        assert dialog.var.get() == "12"
        assert dialog.entry.selection_present()
    finally:
        dialog.cancel()


def test_dialog_closes_after_ok_and_cancel(root: tk.Tk) -> None:
    dialog = TextInputDialog(root, "t", "p", DARK)
    dialog.ok()
    assert not dialog.window.winfo_exists()
    assert dialog.result == ""

    dialog = TextInputDialog(root, "t", "p", DARK)
    dialog.cancel()
    assert not dialog.window.winfo_exists()
    assert dialog.result is None
    dialog.cancel()  # 閉じた後に呼んでも、エラーにならない


@pytest.mark.parametrize("theme", [DARK, LIGHT], ids=lambda theme: theme.name)
def test_dialog_uses_the_theme_colors(root: tk.Tk, theme: Theme) -> None:
    apply_ttk_theme(ttk.Style(root), theme)
    dialog = TextInputDialog(root, "t", "p", theme)
    try:
        style = ttk.Style(root)
        assert str(dialog.window.cget("background")) == theme.bg  # 窓の地の色
        assert style.lookup("TFrame", "background") == theme.bg
        assert style.lookup("TLabel", "foreground") == theme.fg
        assert style.lookup("TEntry", "fieldbackground") == theme.field_bg
    finally:
        dialog.cancel()


def test_dialog_has_only_themed_widgets(root: tk.Tk) -> None:
    # 従来の Tk 部品(tk.Label など)は、ttk のテーマが効かない。標準の simpledialog が、そうだった
    dialog = TextInputDialog(root, "t", "prompt text", DARK)
    try:
        widgets = _find(dialog.window)
        assert widgets
        assert all(type(w).__module__ == "tkinter.ttk" for w in widgets)
    finally:
        dialog.cancel()
