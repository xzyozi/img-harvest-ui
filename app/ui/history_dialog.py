"""検索履歴の一覧(絞り込み、再検索、削除、すべて削除)。"""

from collections.abc import Callable
import logging
import sqlite3
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Literal

from app.storage.history import HistoryEntry, HistoryStore
from app.ui.theme import Theme

logger = logging.getLogger(__name__)

LIST_LIMIT = 500


class HistoryDialog:
    """履歴を表示する別ウィンドウ。選んだ URL は on_open へ渡す(再検索は呼び出し側が行う)。"""

    def __init__(
        self,
        parent: tk.Misc,
        store: HistoryStore,
        on_open: Callable[[str], None],
        theme: Theme,
        confirm: Callable[[str, str], bool] = messagebox.askyesno,
    ) -> None:
        self._store = store
        self._on_open = on_open
        self._confirm = confirm
        self.window = tk.Toplevel(parent)
        self.window.title("検索履歴")
        self.window.geometry("780x420")
        self.window.minsize(520, 240)
        self.window.transient(parent.winfo_toplevel())
        self._build()
        self.restyle(theme)
        self.refresh()
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.filter_entry.focus_set()

    # --- 構築 ---

    def _build(self) -> None:
        top = ttk.Frame(self.window, padding=8)
        top.pack(side=tk.TOP, fill=tk.X)
        ttk.Label(top, text="絞り込み").pack(side=tk.LEFT)
        self.filter_var = tk.StringVar()
        self.filter_entry = ttk.Entry(top, textvariable=self.filter_var)
        self.filter_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        self.filter_var.trace_add("write", lambda *_args: self.refresh())

        bottom = ttk.Frame(self.window, padding=8)
        bottom.pack(side=tk.BOTTOM, fill=tk.X)
        self.status_var = tk.StringVar()
        ttk.Label(bottom, textvariable=self.status_var).pack(side=tk.LEFT)
        ttk.Button(bottom, text="閉じる", command=self.close, takefocus=False).pack(side=tk.RIGHT)
        self.clear_button = ttk.Button(bottom, text="すべて削除", command=self.clear_all, takefocus=False)
        self.clear_button.pack(side=tk.RIGHT, padx=4)
        self.delete_button = ttk.Button(bottom, text="削除", command=self.delete_selected, takefocus=False)
        self.delete_button.pack(side=tk.RIGHT)
        self.open_button = ttk.Button(bottom, text="この履歴で検索", command=self.open_selected, takefocus=False)
        self.open_button.pack(side=tk.RIGHT, padx=4)

        body = ttk.Frame(self.window, padding=(8, 0))
        body.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        columns = ("last", "count", "results", "url")
        self.tree = ttk.Treeview(body, columns=columns, show="headings", selectmode="browse")
        # 最後の2つは、列の幅と配置。tkinter の型が、anchor に定数(str)を受け付けないため、Literal で渡す
        columns_spec: tuple[tuple[str, str, int, Literal["w", "e"]], ...] = (
            ("last", "最終検索", 130, "w"),
            ("count", "回数", 50, "e"),
            ("results", "件数", 60, "e"),
            ("url", "URL", 480, "w"),
        )
        for name, title, width, anchor in columns_spec:
            self.tree.heading(name, text=title)
            self.tree.column(name, width=width, anchor=anchor, stretch=name == "url")
        scrollbar = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.tree.bind("<Double-1>", lambda _event: self.open_selected())
        self.tree.bind("<Return>", lambda _event: self.open_selected())
        self.tree.bind("<Delete>", lambda _event: self.delete_selected())
        self.filter_entry.bind("<Return>", lambda _event: self.open_selected())
        self.filter_entry.bind("<Down>", lambda _event: self._focus_list())
        self.window.bind("<Escape>", lambda _event: self.close())

    def restyle(self, theme: Theme) -> None:
        self.window.configure(background=theme.bg)

    # --- 表示 ---

    @staticmethod
    def _row(entry: HistoryEntry) -> tuple[str, int, int, str]:
        local = entry.last_searched_at.astimezone()  # 保存は協定世界時。表示は、この PC の時刻
        return (local.strftime("%Y-%m-%d %H:%M"), entry.search_count, entry.last_result_count, entry.url)

    def refresh(self) -> None:
        """絞り込みの文字列に合わせて、一覧を作り直す。選択は、同じ項目が残っていれば保つ。"""
        selected = self.tree.selection()
        try:
            entries = self._store.entries(self.filter_var.get(), limit=LIST_LIMIT)
            total = self._store.count()
        except sqlite3.Error as exc:
            logger.warning("履歴を読めない: %s", type(exc).__name__)
            self.status_var.set("履歴を読み込めませんでした")
            return
        self.tree.delete(*self.tree.get_children())
        for entry in entries:
            self.tree.insert("", tk.END, iid=str(entry.id), values=self._row(entry))
        for iid in selected:
            if self.tree.exists(iid):
                self.tree.selection_set(iid)
                break
        if self.filter_var.get().strip():
            self.status_var.set(f"{len(entries)}件が一致(全{total}件)")
        else:
            self.status_var.set(f"全{total}件")

    def _focus_list(self) -> str:
        children = self.tree.get_children()
        if children:
            self.tree.focus_set()
            if not self.tree.selection():
                self.tree.selection_set(children[0])
                self.tree.focus(children[0])
        return "break"

    # --- 操作 ---

    def selected_url(self) -> str | None:
        selection = self.tree.selection()
        if not selection:
            return None
        return str(self.tree.set(selection[0], "url"))

    def open_selected(self) -> None:
        """選んだ履歴の URL で、再検索する。一覧は閉じる。"""
        url = self.selected_url()
        if url is None:
            children = self.tree.get_children()
            if len(children) != 1:
                self.status_var.set("履歴を選んでください")
                return
            url = str(self.tree.set(children[0], "url"))  # 絞り込みの結果が1件なら、それを開く
        self.close()
        self._on_open(url)

    def delete_selected(self) -> None:
        selection = self.tree.selection()
        if not selection:
            self.status_var.set("削除する履歴を選んでください")
            return
        children = self.tree.get_children()
        position = children.index(selection[0])
        try:
            self._store.delete(int(selection[0]))
        except sqlite3.Error as exc:
            logger.warning("履歴を削除できない: %s", type(exc).__name__)
            self.status_var.set("履歴を削除できませんでした")
            return
        self.refresh()
        remaining = self.tree.get_children()
        if remaining:  # 続けて削除できるように、近くの項目を選ぶ
            self.tree.selection_set(remaining[min(position, len(remaining) - 1)])

    def clear_all(self) -> None:
        if self._store.count() == 0:
            self.status_var.set("履歴はありません")
            return
        if not self._confirm("履歴の削除", "検索履歴をすべて削除します。よろしいですか?"):
            return
        try:
            removed = self._store.clear()
        except sqlite3.Error as exc:
            logger.warning("履歴を削除できない: %s", type(exc).__name__)
            self.status_var.set("履歴を削除できませんでした")
            return
        self.refresh()
        self.status_var.set(f"{removed}件を削除しました")

    def close(self) -> None:
        if self.window.winfo_exists():
            self.window.destroy()

    def exists(self) -> bool:
        return bool(self.window.winfo_exists())
