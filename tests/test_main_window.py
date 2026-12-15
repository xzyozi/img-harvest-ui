"""メイン画面のスモークテスト。tkinter を初期化できない環境(CI など)ではスキップする。

Tk() の生成と破棄を同じプロセスで繰り返すと、Windows で
"Can't find a usable tk.tcl" や "invalid command name tcl_findLibrary" で間欠的に失敗する。
そのため Tk のルートはモジュール内で1つだけ作って共有し、テストごとにウィジェットだけ片付ける。
"""

from collections.abc import Callable, Iterator
import time
import tkinter as tk
from tkinter import messagebox

from PIL import Image
import pytest

from app.storage.settings import Settings
from app.ui.main_window import MainWindow

URLS = ["https://example.com/1.png", "https://example.com/2.png", "https://example.com/3.png"]

WindowFactory = Callable[..., MainWindow]


@pytest.fixture(scope="module")
def shared_root() -> Iterator[tk.Tk]:
    try:
        tk_root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"tkinter を初期化できない: {exc}")
    tk_root.withdraw()
    yield tk_root
    tk_root.destroy()


@pytest.fixture
def make_window(shared_root: tk.Tk) -> Iterator[WindowFactory]:
    windows: list[MainWindow] = []

    def factory(**kwargs: object) -> MainWindow:
        window = MainWindow(shared_root, Settings(), **kwargs)  # type: ignore[arg-type]
        windows.append(window)
        return window

    yield factory
    for window in windows:
        window.shutdown()
    for child in shared_root.winfo_children():
        child.destroy()


def _wait_until(window: MainWindow, condition: Callable[[], bool], timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        window.root.update()
        time.sleep(0.01)
    assert condition()


def _window_with(make_window: WindowFactory, urls: list[str]) -> tuple[MainWindow, list[str]]:
    loaded: list[str] = []

    def fake_load(url: str) -> Image.Image:
        loaded.append(url)
        return Image.new("RGB", (40, 30), "blue")

    return make_window(collect=lambda url: urls, image_loader=fake_load), loaded


def test_search_collects_urls_and_shows_first_image(make_window: WindowFactory) -> None:
    window, loaded = _window_with(make_window, URLS)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: window._image is not None)

    assert window.position_var.get() == "1 / 3"
    assert loaded == [URLS[0]]
    assert str(window.search_button.cget("state")) == "normal"


def test_next_and_back_move_and_wrap(make_window: WindowFactory) -> None:
    window, loaded = _window_with(make_window, URLS)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: len(loaded) == 1)

    window.on_prev()
    assert window.position_var.get() == "3 / 3"
    _wait_until(window, lambda: loaded[-1] == URLS[2])
    window.on_next()
    assert window.position_var.get() == "1 / 3"


def test_invalid_url_shows_warning_and_does_not_search(
    make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(messagebox, "showwarning", lambda title, message: warnings.append((title, message)))
    window, _ = _window_with(make_window, URLS)
    window.url_var.set("not a url")
    window.on_search()

    assert len(warnings) == 1
    assert window.state.count == 0


def test_collect_error_shows_dialog_and_reenables_button(
    make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    errors: list[tuple[str, str]] = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, message: errors.append((title, message)))

    def failing_collect(url: str) -> list[str]:
        raise ValueError("boom")

    window = make_window(collect=failing_collect)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: len(errors) == 1)

    assert "boom" in errors[0][1]
    assert str(window.search_button.cget("state")) == "normal"


def test_zero_results_shows_message_without_dialog(make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(messagebox, "showerror", lambda *a: pytest.fail("エラーダイアログは出さない"))
    window, _ = _window_with(make_window, [])
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: "0件" in window.status_var.get())

    assert window.position_var.get() == "0 / 0"


def test_stale_search_result_is_ignored(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)
    window._search_token = 5
    window._on_collected(4, ["https://example.com/old.png"])  # 古い検索の結果

    assert window.state.count == 0


def test_image_error_shows_status_and_keeps_navigation(make_window: WindowFactory) -> None:
    def failing_loader(url: str) -> Image.Image:
        raise OSError("decode failed")

    window = make_window(collect=lambda url: URLS, image_loader=failing_loader)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: "読み込み失敗" in window.status_var.get())

    assert window._image is None
    assert window.position_var.get() == "1 / 3"


def test_on_close_stops_polling_and_destroys_root(make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    window, _ = _window_with(make_window, URLS)
    destroyed: list[bool] = []
    monkeypatch.setattr(window.root, "destroy", lambda: destroyed.append(True))
    window.on_close()

    assert destroyed == [True]
    assert window._poll_job is None
