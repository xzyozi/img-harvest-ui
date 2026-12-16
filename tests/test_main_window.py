"""メイン画面のスモークテスト。tkinter を初期化できない環境(CI など)ではスキップする。

Tk() の生成と破棄を同じプロセスで繰り返すと、Windows で
"Can't find a usable tk.tcl" や "invalid command name tcl_findLibrary" で間欠的に失敗する。
そのため Tk のルートはモジュール内で1つだけ作って共有し、テストごとにウィジェットだけ片付ける。
"""

from collections.abc import Callable, Iterator
import os
import sqlite3
import time
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image
import pytest

from app.services.autoplay import AutoPlay
from app.storage.database import connect
from app.storage.history import HistoryStore
from app.storage.settings import Settings
from app.ui.main_window import MainWindow
from app.ui.theme import DARK, LIGHT

REQUIRE_UI_TESTS_ENV = "REQUIRE_UI_TESTS"  # "1" のとき、tkinter を初期化できなければスキップせず失敗にする

URLS = ["https://example.com/1.png", "https://example.com/2.png", "https://example.com/3.png"]

WindowFactory = Callable[..., MainWindow]


@pytest.fixture(scope="module")
def shared_root() -> Iterator[tk.Tk]:
    tk_root = _create_root()
    tk_root.withdraw()
    yield tk_root
    tk_root.destroy()


def _create_root() -> tk.Tk:
    """Tk のルートを作る。初期化できない場合は、環境変数 REQUIRE_UI_TESTS=1 なら失敗、それ以外はスキップ。"""
    try:
        return tk.Tk()
    except tk.TclError as exc:
        if os.environ.get(REQUIRE_UI_TESTS_ENV) == "1":
            pytest.fail(f"画面テストが必須の環境で tkinter を初期化できない: {exc}")
        pytest.skip(f"tkinter を初期化できない: {exc}")


def _raise_tcl_error() -> tk.Tk:
    raise tk.TclError("no display")


def test_create_root_skips_when_tk_unavailable_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(REQUIRE_UI_TESTS_ENV, raising=False)
    monkeypatch.setattr(tk, "Tk", _raise_tcl_error)
    with pytest.raises(pytest.skip.Exception):
        _create_root()


def test_create_root_fails_when_ui_tests_are_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(REQUIRE_UI_TESTS_ENV, "1")
    monkeypatch.setattr(tk, "Tk", _raise_tcl_error)
    with pytest.raises(pytest.fail.Exception, match="必須"):
        _create_root()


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

    def fake_load(url: str, referer: str | None) -> Image.Image:
        loaded.append(url)
        return Image.new("RGB", (40, 30), "blue")

    return make_window(collect=lambda url: urls, image_loader=fake_load), loaded


def test_image_is_loaded_with_the_searched_page_as_referer(make_window: WindowFactory) -> None:
    referers: list[str | None] = []

    def fake_load(url: str, referer: str | None) -> Image.Image:
        referers.append(referer)
        return Image.new("RGB", (40, 30), "blue")

    window = make_window(collect=lambda url: URLS, image_loader=fake_load)
    window.url_var.set("  https://example.com/gallery/  ")
    window.on_search()
    _wait_until(window, lambda: len(referers) == 1)
    window.on_next()
    _wait_until(window, lambda: len(referers) == 2)

    assert referers == ["https://example.com/gallery/", "https://example.com/gallery/"]  # 前後の空白は除かれる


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


def test_image_error_skips_to_the_next_image(make_window: WindowFactory) -> None:
    loaded: list[str] = []

    def loader(url: str, referer: str | None) -> Image.Image:
        loaded.append(url)
        if url == URLS[0]:
            raise OSError("decode failed")
        return Image.new("RGB", (40, 30), "blue")

    window = make_window(collect=lambda url: URLS, image_loader=loader)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: window._image is not None)

    assert loaded == [URLS[0], URLS[1]]  # 失敗した先頭の次へ自動で進む
    assert window.position_var.get() == "2 / 3(スキップ 1件)"
    assert window.state.failures()[0][0] == URLS[0]


def test_default_loader_skips_small_images_by_the_settings(
    make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import image_loader  # noqa: PLC0415

    def png(size: tuple[int, int]) -> bytes:
        import io  # noqa: PLC0415

        buffer = io.BytesIO()
        Image.new("RGB", size, "red").save(buffer, format="PNG")
        return buffer.getvalue()

    sizes = {URLS[0]: (50, 50), URLS[1]: (400, 300), URLS[2]: (1000, 100)}  # 小さい / 通常 / 極端な横長
    monkeypatch.setattr(image_loader, "fetch_bytes", lambda url, referer=None: png(sizes[url]))

    window = make_window(collect=lambda url: URLS)  # image_loader を渡さない = 既定の読み込み(設定の条件つき)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: window._image is not None)
    assert window.state.index == 1  # 先頭の小さい画像を飛ばして、2番目が表示される
    assert window._image is not None and window._image.size == (400, 300)

    window.on_next()  # 3番目は極端な横長で除外され、先頭(除外済み)も飛ばして、2番目に戻る
    _wait_until(window, lambda: window.state.failed_count == 2)
    _wait_until(window, lambda: window.state.index == 1 and window._image is not None)
    reasons = [reason for _, reason in window.state.failures()]
    assert any("小さい" in r for r in reasons) and any("横長" in r for r in reasons)
    assert window.position_var.get() == "2 / 3(スキップ 2件)"


def test_image_error_while_going_back_skips_backwards(make_window: WindowFactory) -> None:
    loaded: list[str] = []

    def loader(url: str, referer: str | None) -> Image.Image:
        loaded.append(url)
        if url == URLS[2]:
            raise OSError("decode failed")
        return Image.new("RGB", (40, 30), "blue")

    window = make_window(collect=lambda url: URLS, image_loader=loader)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: len(loaded) == 1)
    window.on_prev()  # 先頭から戻ると 3 枚目(失敗する)
    _wait_until(window, lambda: loaded[-1] == URLS[1] and window._image is not None)

    assert loaded[1:] == [URLS[2], URLS[1]]  # 戻る向きのまま 2 枚目へ
    assert window.position_var.get() == "2 / 3(スキップ 1件)"


def test_navigation_does_not_revisit_a_failed_image(make_window: WindowFactory) -> None:
    loaded: list[str] = []

    def loader(url: str, referer: str | None) -> Image.Image:
        loaded.append(url)
        if url == URLS[1]:
            raise OSError("decode failed")
        return Image.new("RGB", (40, 30), "blue")

    window = make_window(collect=lambda url: URLS, image_loader=loader)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: len(loaded) == 1)
    window.on_next()  # 2 枚目は失敗し、3 枚目へ進む
    _wait_until(window, lambda: loaded[-1] == URLS[2])
    window.on_prev()  # 失敗した 2 枚目を飛ばして 1 枚目へ
    _wait_until(window, lambda: loaded[-1] == URLS[0] and len(loaded) == 4)

    assert loaded == [URLS[0], URLS[1], URLS[2], URLS[0]]


def test_all_images_failing_stops_and_reports(make_window: WindowFactory) -> None:
    loaded: list[str] = []

    def failing_loader(url: str, referer: str | None) -> Image.Image:
        loaded.append(url)
        raise OSError("decode failed")

    window = make_window(collect=lambda url: URLS, image_loader=failing_loader)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: window.state.all_failed)
    _wait_until(window, lambda: "すべての画像" in window.status_var.get())

    assert loaded == URLS  # 1回ずつ試して止まる(無限に繰り返さない)
    assert window._image is None
    assert window.position_var.get().endswith("(スキップ 3件)")


def test_on_close_stops_polling_and_destroys_root(make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    window, _ = _window_with(make_window, URLS)
    destroyed: list[bool] = []
    monkeypatch.setattr(window.root, "destroy", lambda: destroyed.append(True))
    window.on_close()

    assert destroyed == [True]
    assert window._poll_job is None


# --- 自動再生 ---


def _playing_window(make_window: WindowFactory, urls: list[str], failing: set[str] | None = None) -> tuple[MainWindow, list[str]]:
    loaded: list[str] = []

    def loader(url: str, referer: str | None) -> Image.Image:
        loaded.append(url)
        if failing and url in failing:
            raise OSError("decode failed")
        return Image.new("RGB", (40, 30), "blue")

    # 間隔を 20ms にして、テストを速くする(基準 0 + 1段階 20ms)
    window = make_window(collect=lambda url: urls, image_loader=loader, autoplay=AutoPlay(base_ms=0, step_ms=20))
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: window._image is not None)
    return window, loaded


def test_play_forward_advances_and_wraps(make_window: WindowFactory) -> None:
    window, loaded = _playing_window(make_window, URLS)
    window.on_play_forward()
    _wait_until(window, lambda: len(loaded) >= 5)

    assert loaded[:5] == [URLS[0], URLS[1], URLS[2], URLS[0], URLS[1]]
    assert "▶ 再生中" in window.position_var.get()


def test_play_backward_goes_back_and_wraps(make_window: WindowFactory) -> None:
    window, loaded = _playing_window(make_window, URLS)
    window.on_play_backward()
    _wait_until(window, lambda: len(loaded) >= 4)

    assert loaded[:4] == [URLS[0], URLS[2], URLS[1], URLS[0]]
    assert "◀ 再生中" in window.position_var.get()


def test_stop_halts_playback(make_window: WindowFactory) -> None:
    window, loaded = _playing_window(make_window, URLS)
    window.on_play_forward()
    _wait_until(window, lambda: len(loaded) >= 3)
    window.on_stop()
    count = len(loaded)
    deadline = time.monotonic() + 0.3
    while time.monotonic() < deadline:
        window.root.update()
        time.sleep(0.01)

    assert len(loaded) <= count + 1  # 停止の瞬間に読み込み中だった1枚だけは完了しうる
    assert not window.autoplay.playing
    assert "再生中" not in window.position_var.get()


def test_manual_navigation_stops_playback(make_window: WindowFactory) -> None:
    window, loaded = _playing_window(make_window, URLS)
    window.on_play_forward()
    window.on_next()
    assert not window.autoplay.playing

    window.on_play_forward()
    window.on_prev()
    assert not window.autoplay.playing


def test_pressing_play_again_slows_down(make_window: WindowFactory) -> None:
    window, _ = _playing_window(make_window, URLS)
    window.on_play_forward()
    first = window.autoplay.interval_ms
    window.on_play_forward()
    assert (first, window.autoplay.interval_ms) == (20, 40)
    window.on_play_backward()  # 逆方向は、基準から数え直す
    assert (window.autoplay.interval_ms, window.autoplay.direction) == (20, -1)


def test_play_needs_at_least_two_images(make_window: WindowFactory) -> None:
    window, _ = _playing_window(make_window, URLS[:1])
    window.on_play_forward()

    assert not window.autoplay.playing
    assert "2枚以上" in window.status_var.get()


def test_playback_skips_failed_images_without_waiting(make_window: WindowFactory) -> None:
    window, loaded = _playing_window(make_window, URLS, failing={URLS[1]})
    window.on_play_forward()
    _wait_until(window, lambda: len(loaded) >= 5)

    assert loaded[:5] == [URLS[0], URLS[1], URLS[2], URLS[0], URLS[2]]  # 2枚目は1回だけ試し、以降は飛ばす
    assert window.autoplay.playing


def test_playback_stops_when_every_image_fails(make_window: WindowFactory) -> None:
    window, loaded = _playing_window(make_window, URLS[:2])
    window.on_play_forward()
    window.autoplay.stop()  # いったん止めて、全件失敗の状態を作る
    window.state.mark_failed("x")
    window.state.next()
    window.state.mark_failed("y")
    window.autoplay.start(1)
    window._schedule_tick()
    window._on_image_error(window._image_token, window.state.current_url or "", OSError("x"))

    assert not window.autoplay.playing
    assert window._play_job is None


def test_new_search_stops_playback(make_window: WindowFactory) -> None:
    window, _ = _playing_window(make_window, URLS)
    window.on_play_forward()
    window.on_search()
    _wait_until(window, lambda: not window.autoplay.playing)

    assert window._play_job is None


def test_shutdown_cancels_the_scheduled_step(make_window: WindowFactory) -> None:
    window, _ = _playing_window(make_window, URLS)
    window.on_play_forward()
    assert window._play_job is not None
    window.shutdown()

    assert window._play_job is None


# --- 右クリックメニュー(コピー / 貼り付け) ---


def _menu_labels(menu: tk.Menu) -> list[str]:
    last = menu.index(tk.END)
    return [] if last is None else [menu.entrycget(i, "label") for i in range(last + 1)]


def _menu_states(menu: tk.Menu) -> list[str]:
    last = menu.index(tk.END)
    return [] if last is None else [str(menu.entrycget(i, "state")) for i in range(last + 1)]


def test_url_entry_menu_has_copy_and_paste(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)

    assert _menu_labels(window._url_menu.menu) == ["コピー", "貼り付け"]
    assert window.url_entry.bind("<Button-3>")  # 右クリックで開く


def test_right_click_opens_the_menu_at_the_pointer_after_refreshing(
    make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace  # noqa: PLC0415

    window, _ = _window_with(make_window, URLS)
    menu = window._url_menu
    shown: list[tuple[int, int]] = []
    monkeypatch.setattr(menu.menu, "tk_popup", lambda x, y: shown.append((x, y)))  # 実際のポップアップは終了までブロックする
    window.url_var.set("https://example.com")
    window.url_entry.selection_range(0, 5)

    result = menu._popup(SimpleNamespace(x_root=120, y_root=45))  # type: ignore[arg-type]

    assert shown == [(120, 45)]
    assert result == "break"
    assert _menu_states(menu.menu)[0] == "normal"  # 開く直前に、選択ありの状態へ更新される


def test_image_url_menu_has_only_copy(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)

    assert _menu_labels(window._image_url_menu.menu) == ["コピー"]
    assert str(window.image_url_entry.cget("state")) == "readonly"


def test_copy_puts_the_selected_text_on_the_clipboard(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)
    window.url_var.set("https://example.com/page")
    window.url_entry.selection_range(8, 19)  # example.com
    window._url_menu.copy()

    assert window.root.clipboard_get() == "example.com"


def test_copy_without_selection_does_nothing_for_the_input(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)
    window.root.clipboard_clear()
    window.root.clipboard_append("before")
    window.url_var.set("https://example.com/page")
    window.url_entry.selection_clear()
    window._url_menu.copy()

    assert window.root.clipboard_get() == "before"


def test_copy_without_selection_copies_the_whole_image_url(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)
    window.image_url_var.set(URLS[1])
    window.image_url_entry.selection_clear()
    window._image_url_menu.copy()

    assert window.root.clipboard_get() == URLS[1]


def test_paste_inserts_at_the_cursor(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)
    window.url_var.set("https://example.com")
    window.root.clipboard_clear()
    window.root.clipboard_append("/gallery")
    window.url_entry.icursor(tk.END)
    window._url_menu.paste()

    assert window.url_var.get() == "https://example.com/gallery"


def test_paste_replaces_the_selection(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)
    window.url_var.set("https://old.example.com/a")
    window.root.clipboard_clear()
    window.root.clipboard_append("new")
    window.url_entry.selection_range(8, 11)  # old
    window.url_entry.icursor(8)
    window._url_menu.paste()

    assert window.url_var.get() == "https://new.example.com/a"


def test_paste_removes_line_breaks_and_surrounding_spaces(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)
    window.url_var.set("")
    window.root.clipboard_clear()
    window.root.clipboard_append("  https://example.com/a\r\n")
    window._url_menu.paste()

    assert window.url_var.get() == "https://example.com/a"


def test_paste_into_the_readonly_image_url_does_nothing(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)
    window.image_url_var.set(URLS[0])
    window.root.clipboard_clear()
    window.root.clipboard_append("x")
    window._image_url_menu.paste()

    assert window.image_url_var.get() == URLS[0]


def test_menu_items_follow_the_current_state(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)
    menu = window._url_menu
    window.url_var.set("")
    window.root.clipboard_clear()
    menu.refresh()
    assert _menu_states(menu.menu) == ["disabled", "disabled"]  # 選択なし、クリップボードも空

    window.url_var.set("https://example.com")
    window.url_entry.selection_range(0, 5)
    window.root.clipboard_append("x")
    menu.refresh()
    assert _menu_states(menu.menu) == ["normal", "normal"]


def test_image_url_is_shown_for_the_current_image(make_window: WindowFactory) -> None:
    window, loaded = _window_with(make_window, URLS)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: window._image is not None)
    assert window.image_url_var.get() == URLS[0]

    window.on_next()
    _wait_until(window, lambda: loaded[-1] == URLS[1])
    assert window.image_url_var.get() == URLS[1]


def test_image_url_is_cleared_when_there_are_no_results(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, [])
    window.image_url_var.set("stale")
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: "0件" in window.status_var.get())

    assert window.image_url_var.get() == ""


def test_arrow_keys_do_not_navigate_while_the_image_url_is_focused(
    make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, _ = _window_with(make_window, URLS)
    calls: list[str] = []
    monkeypatch.setattr(window.root, "focus_get", lambda: window.image_url_entry)
    window._on_key(lambda: calls.append("moved"))
    assert calls == []

    monkeypatch.setattr(window.root, "focus_get", lambda: None)
    window._on_key(lambda: calls.append("moved"))
    assert calls == ["moved"]


# --- 外部ブラウザで開く ---


def _window_with_opener(
    make_window: WindowFactory, opened: list[str], result: bool = True
) -> MainWindow:
    def opener(url: str) -> bool:
        opened.append(url)
        return result

    window = make_window(
        collect=lambda url: URLS,
        image_loader=lambda url, referer: Image.new("RGB", (40, 30), "blue"),
        autoplay=AutoPlay(base_ms=0, step_ms=20),
        browser_opener=opener,
    )
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: window._image is not None)
    return window


def test_web_button_opens_the_current_image_url(make_window: WindowFactory) -> None:
    opened: list[str] = []
    window = _window_with_opener(make_window, opened)
    window.on_next()
    _wait_until(window, lambda: window._image is not None and window.state.index == 1)
    window.on_open_web()

    assert opened == [URLS[1]]
    assert "ブラウザで開きました" in window.status_var.get()


def test_web_button_reports_a_failure(make_window: WindowFactory) -> None:
    opened: list[str] = []
    window = _window_with_opener(make_window, opened, result=False)
    window.on_open_web()

    assert opened == [URLS[0]]
    assert "開けませんでした" in window.status_var.get()


def test_web_button_without_images_does_nothing(make_window: WindowFactory) -> None:
    opened: list[str] = []

    def opener(url: str) -> bool:
        opened.append(url)
        return True

    window = make_window(collect=lambda url: [], browser_opener=opener)
    window.on_open_web()

    assert opened == []
    assert "開く画像がありません" in window.status_var.get()


def test_opening_the_browser_stops_playback(make_window: WindowFactory) -> None:
    opened: list[str] = []
    window = _window_with_opener(make_window, opened)
    window.on_play_forward()
    assert window.autoplay.playing
    window.on_open_web()

    assert not window.autoplay.playing
    assert window._play_job is None


def test_web_button_exists_next_to_the_image_url(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)

    assert str(window.web_button.cget("text")) == "Webで開く"


# --- 番号指定のジャンプ ---


def _answer(window: MainWindow, monkeypatch: pytest.MonkeyPatch, answer: str | None) -> list[str]:
    prompts: list[str] = []

    def ask(prompt: str) -> str | None:
        prompts.append(prompt)
        return answer

    monkeypatch.setattr(window, "_ask_number", ask)
    return prompts


def test_jump_moves_to_the_number_and_loads_it(make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    window, loaded = _window_with(make_window, URLS)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: len(loaded) == 1)
    prompts = _answer(window, monkeypatch, "3")
    window.on_jump()
    _wait_until(window, lambda: loaded[-1] == URLS[2])

    assert window.position_var.get() == "3 / 3"
    assert "1〜3" in prompts[0]


def test_jump_can_reach_the_last_number(make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    window, loaded = _window_with(make_window, URLS)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: len(loaded) == 1)
    _answer(window, monkeypatch, "３")  # 全角
    window.on_jump()

    assert window.state.index == 2


@pytest.mark.parametrize("answer", ["0", "4", "abc", "1.5"])
def test_invalid_jump_shows_a_warning_and_stays(
    make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(messagebox, "showwarning", lambda title, message: warnings.append((title, message)))
    window, loaded = _window_with(make_window, URLS)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: len(loaded) == 1)
    _answer(window, monkeypatch, answer)
    window.on_jump()

    assert len(warnings) == 1
    assert window.state.index == 0
    assert len(loaded) == 1  # 読み込み直さない


@pytest.mark.parametrize("answer", [None, "", "   "])
def test_cancelled_or_empty_jump_does_nothing(
    make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch, answer: str | None
) -> None:
    monkeypatch.setattr(messagebox, "showwarning", lambda *a: pytest.fail("警告は出さない"))
    window, loaded = _window_with(make_window, URLS)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: len(loaded) == 1)
    _answer(window, monkeypatch, answer)
    window.on_jump()

    assert window.state.index == 0
    assert len(loaded) == 1


def test_jump_without_images_does_not_ask(make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    window, _ = _window_with(make_window, [])
    prompts = _answer(window, monkeypatch, "1")
    window.on_jump()

    assert prompts == []
    assert "移動できる画像がありません" in window.status_var.get()


def test_jump_stops_playback(make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    window, _ = _playing_window(make_window, URLS)
    window.on_play_forward()
    _answer(window, monkeypatch, "2")
    window.on_jump()

    assert not window.autoplay.playing
    assert window._play_job is None


def test_position_display_is_a_button_that_opens_the_jump(
    make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, _ = _window_with(make_window, URLS)
    asked: list[str] = []
    monkeypatch.setattr(window, "on_jump", lambda: asked.append("jump"))
    window.position_button.configure(command=window.on_jump)
    window.position_button.invoke()

    assert asked == ["jump"]
    assert str(window.position_button.cget("textvariable")) == str(window.position_var)


def test_jumping_back_to_a_failed_image_retries_it_and_clears_the_record(make_window: WindowFactory) -> None:
    attempts: list[str] = []
    healthy = [False]

    def loader(url: str, referer: str | None) -> Image.Image:
        attempts.append(url)
        if url == URLS[0] and not healthy[0]:
            raise OSError("temporary")
        return Image.new("RGB", (40, 30), "blue")

    window = make_window(collect=lambda url: URLS, image_loader=loader)
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: window._image is not None)
    assert window.state.failed_count == 1  # 1枚目は失敗し、2枚目が表示されている

    healthy[0] = True
    window.jump_to(1)
    _wait_until(window, lambda: window._image is not None and window.state.index == 0 and window.state.failed_count == 0)

    assert attempts[-1] == URLS[0]


# --- キー操作(Space / Esc) ---


def test_space_toggles_playback(make_window: WindowFactory) -> None:
    window, _ = _playing_window(make_window, URLS)
    window.on_toggle_play()
    assert window.autoplay.playing
    assert window.autoplay.direction == 1

    window.on_toggle_play()
    assert not window.autoplay.playing
    assert window._play_job is None


def test_space_resumes_in_the_last_direction(make_window: WindowFactory) -> None:
    window, _ = _playing_window(make_window, URLS)
    window.on_play_backward()
    window.on_stop()
    window.on_toggle_play()

    assert window.autoplay.playing
    assert window.autoplay.direction == -1


def test_space_with_a_single_image_does_not_start(make_window: WindowFactory) -> None:
    window, _ = _playing_window(make_window, URLS[:1])
    window.on_toggle_play()

    assert not window.autoplay.playing
    assert "2枚以上" in window.status_var.get()


def test_escape_stops_playback_and_returns_to_the_url_field(make_window: WindowFactory) -> None:
    window, _ = _playing_window(make_window, URLS)
    window.url_var.set("https://example.com/page")
    window.on_play_forward()
    window.on_escape()

    assert not window.autoplay.playing
    assert window._play_job is None
    assert window.url_entry.selection_present()  # 続けて、別のURLを入力できる


def test_space_and_escape_are_bound_on_the_window(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)

    assert window.root.bind("<space>")
    assert window.root.bind("<Escape>")


def test_space_is_ignored_while_typing_in_the_url_field(
    make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, _ = _playing_window(make_window, URLS)
    monkeypatch.setattr(window.root, "focus_get", lambda: window.url_entry)
    window._on_key(window.on_toggle_play)

    assert not window.autoplay.playing  # 空白の入力として扱われ、再生は始まらない


def test_buttons_do_not_take_keyboard_focus(make_window: WindowFactory) -> None:
    # フォーカス中のボタンは Space で押されるため、Space(再生/停止)と二重に反応してしまう
    window, _ = _window_with(make_window, URLS)
    buttons = (
        window.search_button,
        window.web_button,
        window.back_button,
        window.position_button,
        window.next_button,
        window.play_button,
        window.play_back_button,
        window.stop_button,
    )

    assert all(str(button.cget("takefocus")) in ("0", "False", "false") for button in buttons)


# --- 再生間隔の直接指定 ---


def test_entering_an_interval_sets_it_for_the_next_playback(make_window: WindowFactory) -> None:
    window, _ = _playing_window(make_window, URLS)
    window.interval_var.set("2")
    window.apply_interval()
    window.on_play_forward()

    assert window.autoplay.fixed_interval_ms == 2000
    assert window.autoplay.interval_ms == 2000
    assert "再生間隔を 2 秒にしました" in window.status_var.get()


def test_entering_an_interval_while_playing_applies_it_and_reschedules(make_window: WindowFactory) -> None:
    window, _ = _playing_window(make_window, URLS)
    window.on_play_forward()
    old_job = window._play_job
    window.interval_var.set("0.5")
    window.apply_interval()

    assert window.autoplay.interval_ms == 500
    assert window._play_job is not None
    assert window._play_job != old_job  # 待ち時間を数え直す
    assert "0.5秒" in window.position_var.get()


def test_applying_the_same_interval_again_does_not_reset_the_wait(make_window: WindowFactory) -> None:
    window, _ = _playing_window(make_window, URLS)
    window.interval_var.set("1")
    window.apply_interval()
    window.on_play_forward()
    job = window._play_job
    window.apply_interval()  # FocusOut などで繰り返し呼ばれても、再生の待ち時間を数え直さない

    assert window._play_job == job


@pytest.mark.parametrize("text", ["abc", "0", "0.05", "61", "nan"])
def test_invalid_interval_warns_and_restores_the_field(
    make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(messagebox, "showwarning", lambda title, message: warnings.append((title, message)))
    window, _ = _playing_window(make_window, URLS)
    window.interval_var.set("1.5")
    window.apply_interval()
    window.interval_var.set(text)
    window.apply_interval()

    assert len(warnings) == 1
    assert window.autoplay.fixed_interval_ms == 1500  # 前の指定のまま
    assert window.interval_var.get() == "1.5"  # 入力欄も元に戻る


def test_empty_interval_clears_the_specification(make_window: WindowFactory) -> None:
    window, _ = _playing_window(make_window, URLS)
    window.interval_var.set("3")
    window.apply_interval()
    window.interval_var.set("")
    window.apply_interval()
    window.on_play_forward()

    assert window.autoplay.fixed_interval_ms is None
    assert window.autoplay.interval_ms == 20  # テストの既定(基準 0 + 1段階 20ms)に戻る
    assert "解除しました" in window.status_var.get()


def test_empty_interval_without_a_specification_does_nothing(
    make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(messagebox, "showwarning", lambda *a: pytest.fail("警告は出さない"))
    window, _ = _playing_window(make_window, URLS)
    before = window.status_var.get()
    window.interval_var.set("")
    window.apply_interval()

    assert window.status_var.get() == before


def test_interval_field_is_applied_on_return_and_focus_out(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)

    assert window.interval_entry.bind("<Return>")
    assert window.interval_entry.bind("<FocusOut>")


def test_keys_are_ignored_while_typing_in_the_interval_field(
    make_window: WindowFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, _ = _playing_window(make_window, URLS)
    monkeypatch.setattr(window.root, "focus_get", lambda: window.interval_entry)
    window._on_key(window.on_toggle_play)

    assert not window.autoplay.playing


# --- テーマ(ダーク / ライト) ---


def _theme_menu(window: MainWindow) -> tk.Menu:
    settings_menu = window.root.nametowidget(window.menubar.entrycget(0, "menu"))
    return window.root.nametowidget(settings_menu.entrycget(0, "menu"))


def test_dark_theme_is_the_default(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)

    assert window.theme.name == "dark"
    assert window.theme_var.get() == "dark"
    assert str(window.canvas.cget("background")) == DARK.canvas_bg


def test_theme_from_the_settings_is_applied_at_start(shared_root: tk.Tk) -> None:
    window = MainWindow(shared_root, Settings(theme="light"), collect=lambda url: [])
    try:
        assert window.theme.name == "light"
        assert str(window.canvas.cget("background")) == LIGHT.canvas_bg
        assert str(shared_root.cget("background")) == LIGHT.bg
    finally:
        window.shutdown()
        for child in shared_root.winfo_children():
            child.destroy()


def test_unknown_theme_in_the_settings_falls_back_to_dark(shared_root: tk.Tk) -> None:
    window = MainWindow(shared_root, Settings(theme="nonexistent"), collect=lambda url: [])
    try:
        assert window.theme.name == "dark"
    finally:
        window.shutdown()
        for child in shared_root.winfo_children():
            child.destroy()


def test_switching_to_light_changes_every_colored_part(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)
    window.set_theme("light")
    style = ttk.Style(window.root)

    assert window.theme.name == "light"
    assert str(window.canvas.cget("background")) == LIGHT.canvas_bg
    assert str(window.root.cget("background")) == LIGHT.bg
    assert style.lookup("TLabel", "background") == LIGHT.bg
    assert style.lookup("TLabel", "foreground") == LIGHT.fg
    assert style.lookup("TEntry", "fieldbackground") == LIGHT.field_bg
    assert str(window._url_menu.menu.cget("background")) == LIGHT.field_bg

    window.set_theme("dark")
    assert str(window.canvas.cget("background")) == DARK.canvas_bg
    assert style.lookup("TLabel", "background") == DARK.bg


def test_switching_theme_recolors_the_message_in_the_image_area(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, [])
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: "0件" in window.status_var.get())
    item = window.canvas.find_withtag("message")[0]
    assert str(window.canvas.itemcget(item, "fill")) == DARK.canvas_fg

    window.set_theme("light")
    assert str(window.canvas.itemcget(item, "fill")) == LIGHT.canvas_fg


def test_new_messages_use_the_current_theme_color(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, [])
    window.set_theme("light")
    window.url_var.set("https://example.com/page")
    window.on_search()
    _wait_until(window, lambda: "0件" in window.status_var.get())
    item = window.canvas.find_withtag("message")[0]

    assert str(window.canvas.itemcget(item, "fill")) == LIGHT.canvas_fg


def test_unknown_theme_name_is_ignored(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)
    window.set_theme("nonexistent")

    assert window.theme.name == "dark"
    assert str(window.canvas.cget("background")) == DARK.canvas_bg


def test_settings_menu_switches_the_theme(make_window: WindowFactory) -> None:
    window, _ = _window_with(make_window, URLS)
    menu = _theme_menu(window)

    assert [menu.entrycget(i, "label") for i in range(2)] == ["ダーク", "ライト"]
    menu.invoke(1)  # ライト
    assert window.theme.name == "light"
    assert window.theme_var.get() == "light"
    menu.invoke(0)  # ダーク
    assert window.theme.name == "dark"


def test_theme_switch_keeps_the_displayed_image_and_playback(make_window: WindowFactory) -> None:
    window, _ = _playing_window(make_window, URLS)
    window.on_play_forward()
    image = window._image
    window.set_theme("light")

    assert window._image is image
    assert window.autoplay.playing


# --- 検索履歴 ---


@pytest.fixture
def history_store() -> Iterator[HistoryStore]:
    connection = connect(":memory:")
    yield HistoryStore(connection, max_entries=50)
    connection.close()


def _search(window: MainWindow, url: str = "https://example.com/gallery") -> None:
    window.url_var.set(url)
    window.on_search()


def test_successful_search_is_recorded_with_the_result_count(
    make_window: WindowFactory, history_store: HistoryStore
) -> None:
    window = make_window(
        collect=lambda url: URLS,
        image_loader=lambda url, referer: Image.new("RGB", (40, 30), "blue"),
        history=history_store,
    )
    _search(window, "  https://example.com/gallery  ")
    _wait_until(window, lambda: history_store.count() == 1)

    (entry,) = history_store.entries()
    assert entry.url == "https://example.com/gallery"  # 前後の空白は除かれる
    assert entry.last_result_count == 3
    assert entry.search_count == 1


def test_zero_results_are_recorded_too(make_window: WindowFactory, history_store: HistoryStore) -> None:
    window = make_window(collect=lambda url: [], history=history_store)
    _search(window)
    _wait_until(window, lambda: history_store.count() == 1)

    assert history_store.entries()[0].last_result_count == 0


def test_searching_the_same_url_again_updates_one_entry(
    make_window: WindowFactory, history_store: HistoryStore
) -> None:
    window = make_window(collect=lambda url: URLS[:2], history=history_store)
    _search(window)
    _wait_until(window, lambda: history_store.count() == 1)
    _search(window)
    _wait_until(window, lambda: history_store.entries()[0].search_count == 2)

    assert history_store.count() == 1


def test_failed_search_is_not_recorded(
    make_window: WindowFactory, history_store: HistoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    errors: list[str] = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, message: errors.append(message))

    def failing(url: str) -> list[str]:
        raise ValueError("boom")

    window = make_window(collect=failing, history=history_store)
    _search(window)
    _wait_until(window, lambda: len(errors) == 1)

    assert history_store.count() == 0


def test_stale_search_result_is_not_recorded(make_window: WindowFactory, history_store: HistoryStore) -> None:
    window = make_window(collect=lambda url: URLS, history=history_store)
    window._search_token = 5
    window._source_url = "https://example.com/new"
    window._on_collected(4, ["https://example.com/old.png"])  # 古い検索の結果

    assert history_store.count() == 0


def test_history_failure_does_not_stop_the_search(make_window: WindowFactory, history_store: HistoryStore) -> None:
    def broken(url: str, count: int) -> None:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch_target = history_store
    monkeypatch_target.record = broken  # type: ignore[method-assign, assignment]
    window = make_window(
        collect=lambda url: URLS,
        image_loader=lambda url, referer: Image.new("RGB", (40, 30), "blue"),
        history=history_store,
    )
    _search(window)
    _wait_until(window, lambda: window._image is not None)

    assert window.state.count == 3  # 履歴を残せなくても、検索結果は表示される


def test_history_button_without_a_store_explains_why(make_window: WindowFactory) -> None:
    window = make_window(collect=lambda url: [])
    window.on_history()

    assert window._history_dialog is None
    assert "無効" in window.status_var.get()
    assert str(window.history_button.cget("takefocus")) in ("0", "False", "false")


def _window_with_history(make_window: WindowFactory, store: HistoryStore, searched: list[str]) -> MainWindow:
    def collect(url: str) -> list[str]:
        searched.append(url)
        return URLS

    return make_window(
        collect=collect,
        image_loader=lambda url, referer: Image.new("RGB", (40, 30), "blue"),
        history=store,
    )


def test_history_dialog_lists_entries_newest_first(make_window: WindowFactory, history_store: HistoryStore) -> None:
    for name in ("a", "b", "c"):
        history_store.record(f"https://example.com/{name}", 4)
    window = _window_with_history(make_window, history_store, [])
    window.on_history()
    dialog = window._history_dialog
    assert dialog is not None

    urls = [dialog.tree.set(iid, "url") for iid in dialog.tree.get_children()]
    assert urls == ["https://example.com/c", "https://example.com/b", "https://example.com/a"]
    assert dialog.status_var.get() == "全3件"
    assert dialog.tree.set(dialog.tree.get_children()[0], "results") == "4"


def test_history_dialog_is_reused_and_refreshed(make_window: WindowFactory, history_store: HistoryStore) -> None:
    window = _window_with_history(make_window, history_store, [])
    window.on_history()
    first = window._history_dialog
    history_store.record("https://example.com/new", 1)
    window.on_history()

    assert window._history_dialog is first  # 2つ目は開かない
    assert first is not None
    assert len(first.tree.get_children()) == 1  # 開いたまま、最新の内容になる


def test_history_dialog_reopens_after_closing(make_window: WindowFactory, history_store: HistoryStore) -> None:
    window = _window_with_history(make_window, history_store, [])
    window.on_history()
    first = window._history_dialog
    assert first is not None
    first.close()
    window.on_history()

    assert window._history_dialog is not first
    assert window._history_dialog is not None and window._history_dialog.exists()


def test_history_dialog_filters_by_text(make_window: WindowFactory, history_store: HistoryStore) -> None:
    history_store.record("https://example.com/cats", 1)
    history_store.record("https://example.com/dogs", 1)
    window = _window_with_history(make_window, history_store, [])
    window.on_history()
    dialog = window._history_dialog
    assert dialog is not None
    dialog.filter_var.set("cats")

    assert [dialog.tree.set(i, "url") for i in dialog.tree.get_children()] == ["https://example.com/cats"]
    assert dialog.status_var.get() == "1件が一致(全2件)"


def test_choosing_a_history_entry_searches_it_again(make_window: WindowFactory, history_store: HistoryStore) -> None:
    history_store.record("https://example.com/old", 9)
    searched: list[str] = []
    window = _window_with_history(make_window, history_store, searched)
    window.on_history()
    dialog = window._history_dialog
    assert dialog is not None
    dialog.tree.selection_set(dialog.tree.get_children()[0])
    dialog.open_selected()
    _wait_until(window, lambda: searched == ["https://example.com/old"])

    assert window.url_var.get() == "https://example.com/old"  # 入力欄にも入る
    assert not dialog.exists()  # 一覧は閉じる
    _wait_until(window, lambda: history_store.entries()[0].search_count == 2)


def test_a_single_filtered_result_can_be_opened_without_selecting(
    make_window: WindowFactory, history_store: HistoryStore
) -> None:
    history_store.record("https://example.com/cats", 1)
    history_store.record("https://example.com/dogs", 1)
    searched: list[str] = []
    window = _window_with_history(make_window, history_store, searched)
    window.on_history()
    dialog = window._history_dialog
    assert dialog is not None
    dialog.filter_var.set("dogs")
    dialog.open_selected()
    _wait_until(window, lambda: searched == ["https://example.com/dogs"])


def test_opening_without_a_selection_asks_to_choose(make_window: WindowFactory, history_store: HistoryStore) -> None:
    history_store.record("https://example.com/a", 1)
    history_store.record("https://example.com/b", 1)
    searched: list[str] = []
    window = _window_with_history(make_window, history_store, searched)
    window.on_history()
    dialog = window._history_dialog
    assert dialog is not None
    dialog.open_selected()

    assert "選んでください" in dialog.status_var.get()
    assert dialog.exists()
    assert searched == []


def test_deleting_a_history_entry(make_window: WindowFactory, history_store: HistoryStore) -> None:
    for name in ("a", "b", "c"):
        history_store.record(f"https://example.com/{name}", 1)
    window = _window_with_history(make_window, history_store, [])
    window.on_history()
    dialog = window._history_dialog
    assert dialog is not None
    middle = dialog.tree.get_children()[1]  # b
    dialog.tree.selection_set(middle)
    dialog.delete_selected()

    assert [e.url[-1] for e in history_store.entries()] == ["c", "a"]
    assert dialog.tree.selection() != ()  # 続けて削除できるよう、近くの項目が選ばれる
    assert dialog.status_var.get() == "全2件"


def test_deleting_without_a_selection_does_nothing(make_window: WindowFactory, history_store: HistoryStore) -> None:
    history_store.record("https://example.com/a", 1)
    window = _window_with_history(make_window, history_store, [])
    window.on_history()
    dialog = window._history_dialog
    assert dialog is not None
    dialog.delete_selected()

    assert history_store.count() == 1
    assert "選んでください" in dialog.status_var.get()


def test_clear_all_asks_for_confirmation(make_window: WindowFactory, history_store: HistoryStore) -> None:
    history_store.record("https://example.com/a", 1)
    history_store.record("https://example.com/b", 1)
    window = _window_with_history(make_window, history_store, [])
    window.on_history()
    dialog = window._history_dialog
    assert dialog is not None
    asked: list[str] = []

    def decline(title: str, message: str) -> bool:
        asked.append(message)
        return False

    dialog._confirm = decline
    dialog.clear_all()
    assert history_store.count() == 2  # 取り消すと、削除しない
    assert len(asked) == 1

    dialog._confirm = lambda title, message: True
    dialog.clear_all()
    assert history_store.count() == 0
    assert dialog.tree.get_children() == ()
    assert "2件を削除しました" in dialog.status_var.get()


def test_clear_all_on_empty_history_does_not_ask(make_window: WindowFactory, history_store: HistoryStore) -> None:
    window = _window_with_history(make_window, history_store, [])
    window.on_history()
    dialog = window._history_dialog
    assert dialog is not None
    dialog._confirm = lambda title, message: pytest.fail("確認は出さない")
    dialog.clear_all()

    assert dialog.status_var.get() == "履歴はありません"


def test_history_dialog_survives_a_database_error(make_window: WindowFactory, history_store: HistoryStore) -> None:
    history_store.record("https://example.com/a", 1)
    window = _window_with_history(make_window, history_store, [])
    window.on_history()
    dialog = window._history_dialog
    assert dialog is not None

    def broken(*args: object, **kwargs: object) -> list[object]:
        raise sqlite3.OperationalError("locked")

    history_store.entries = broken  # type: ignore[method-assign, assignment]
    dialog.refresh()

    assert "読み込めませんでした" in dialog.status_var.get()
    assert dialog.exists()


def test_shutdown_closes_the_history_dialog(make_window: WindowFactory, history_store: HistoryStore) -> None:
    window = _window_with_history(make_window, history_store, [])
    window.on_history()
    dialog = window._history_dialog
    assert dialog is not None
    window.shutdown()

    assert not dialog.exists()


def test_escape_closes_the_history_dialog(make_window: WindowFactory, history_store: HistoryStore) -> None:
    window = _window_with_history(make_window, history_store, [])
    window.on_history()
    dialog = window._history_dialog
    assert dialog is not None

    assert dialog.window.bind("<Escape>")
    assert dialog.tree.bind("<Double-1>") and dialog.tree.bind("<Return>") and dialog.tree.bind("<Delete>")


def test_theme_change_restyles_the_open_history_dialog(make_window: WindowFactory, history_store: HistoryStore) -> None:
    window = _window_with_history(make_window, history_store, [])
    window.on_history()
    dialog = window._history_dialog
    assert dialog is not None
    window.set_theme("light")

    assert str(dialog.window.cget("background")) == LIGHT.bg
