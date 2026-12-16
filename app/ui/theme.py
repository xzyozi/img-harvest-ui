"""画面の配色(ダーク / ライト)。

旧版(SC_Viewer v13)は、PySimpleGUI のテーマ(既定は DarkTeal6)をメニューの「設定」から切り替えていた。
ここでは、ダークとライトの2つを持ち、ttk のスタイルと、キャンバス・メニューの色を切り替える。
"""

from dataclasses import dataclass
from tkinter import ttk


@dataclass(frozen=True)
class Theme:
    name: str  # 設定(INI)と内部で使う識別子
    label: str  # メニューに出す名前
    bg: str  # ウィンドウとフレームの背景
    fg: str  # 文字
    field_bg: str  # 入力欄の背景
    button_bg: str
    button_active: str  # ボタンの上にマウスがあるとき・押したとき
    select_bg: str  # 選択範囲、メニューの選択項目
    select_fg: str
    disabled_fg: str
    canvas_bg: str  # 画像を表示する領域
    canvas_fg: str  # 画像の領域に出すメッセージ


DARK = Theme(
    name="dark",
    label="ダーク",
    bg="#2b2b2b",
    fg="#e6e6e6",
    field_bg="#3c3c3c",
    button_bg="#454545",
    button_active="#5a5a5a",
    select_bg="#2f6f8f",
    select_fg="#ffffff",
    disabled_fg="#9a9a9a",
    canvas_bg="#202020",
    canvas_fg="#d0d0d0",
)

LIGHT = Theme(
    name="light",
    label="ライト",
    bg="#f0f0f0",
    fg="#1f1f1f",
    field_bg="#ffffff",
    button_bg="#e1e1e1",
    button_active="#cfcfcf",
    select_bg="#2a6f97",
    select_fg="#ffffff",
    disabled_fg="#6e6e6e",
    canvas_bg="#fafafa",
    canvas_fg="#303030",
)

THEMES: dict[str, Theme] = {theme.name: theme for theme in (DARK, LIGHT)}


def apply_ttk_theme(style: ttk.Style, theme: Theme) -> None:
    """ttk の各部品の色を theme にする。色を細かく指定できる clam を土台にする。"""
    style.theme_use("clam")
    style.configure(
        ".",
        background=theme.bg,
        foreground=theme.fg,
        fieldbackground=theme.field_bg,
        troughcolor=theme.bg,
        bordercolor=theme.button_active,
        lightcolor=theme.button_bg,
        darkcolor=theme.button_bg,
        selectbackground=theme.select_bg,
        selectforeground=theme.select_fg,
        insertcolor=theme.fg,
        focuscolor=theme.select_bg,
    )
    style.configure("TButton", background=theme.button_bg, foreground=theme.fg, padding=4)
    style.map(
        "TButton",
        background=[("pressed", theme.button_active), ("active", theme.button_active), ("disabled", theme.bg)],
        foreground=[("disabled", theme.disabled_fg)],
    )
    style.configure(
        "Treeview", background=theme.field_bg, fieldbackground=theme.field_bg, foreground=theme.fg, rowheight=24
    )
    style.map(
        "Treeview",
        background=[("selected", theme.select_bg)],
        foreground=[("selected", theme.select_fg)],
    )
    style.configure("Treeview.Heading", background=theme.button_bg, foreground=theme.fg)
    style.map("Treeview.Heading", background=[("active", theme.button_active)])
    for orientation in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
        style.configure(orientation, background=theme.button_bg, troughcolor=theme.bg, arrowcolor=theme.fg)
        style.map(orientation, background=[("active", theme.button_active)])
    for widget in ("TEntry", "TSpinbox"):
        style.configure(widget, fieldbackground=theme.field_bg, foreground=theme.fg, arrowcolor=theme.fg)
        style.map(
            widget,
            fieldbackground=[("readonly", theme.bg), ("disabled", theme.bg)],
            foreground=[("disabled", theme.disabled_fg)],
        )


def menu_options(theme: Theme) -> dict[str, str]:
    """tk.Menu(ポップアップ)に渡す色。"""
    return {
        "background": theme.field_bg,
        "foreground": theme.fg,
        "activebackground": theme.select_bg,
        "activeforeground": theme.select_fg,
        "disabledforeground": theme.disabled_fg,
    }
