"""メイン画面(URL入力・画像表示・前後移動)。

通信は BackgroundRunner のワーカーで行い、結果は after() の定期 poll で UI スレッドに戻す。
検索や画像読み込みを連続で行った場合は、トークンで古い結果を捨てる。
"""

from collections.abc import Callable
from functools import partial
import logging
import sqlite3
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from app.services.autoplay import MAX_INTERVAL_MS, MIN_INTERVAL_MS, AutoPlay, parse_interval_seconds
from app.services.background import BackgroundRunner
from app.services.browser import open_url
from app.services.image_loader import ImageExcludedError, fit_size, load_image
from app.services.search import describe_error, log_failure, validate_search_url
from app.services.viewer_state import ViewerState, parse_jump_number
from app.storage.history import HistoryStore
from app.storage.settings import DEFAULT_THEME, Settings
from app.ui.context_menu import EditMenu
from app.ui.history_dialog import HistoryDialog
from app.ui.input_dialog import ask_text
from app.ui.theme import THEMES, apply_ttk_theme, menu_options
from scraper import SurDeep_imgthread
from scraper.http_client import safe_url

logger = logging.getLogger(__name__)

POLL_INTERVAL_MS = 50
RESIZE_DEBOUNCE_MS = 50


class MainWindow:
    def __init__(
        self,
        root: tk.Tk,
        settings: Settings,
        runner: BackgroundRunner | None = None,
        collect: Callable[[str], list[str]] = SurDeep_imgthread,
        image_loader: Callable[[str, str | None], Image.Image] | None = None,
        autoplay: AutoPlay | None = None,
        browser_opener: Callable[[str], bool] | None = None,
        history: HistoryStore | None = None,
    ) -> None:
        self.root = root
        self.runner = runner or BackgroundRunner()
        self.state = ViewerState()
        self._collect = collect
        # 既定の読み込みは、設定の条件(小さい画像・極端な縦横比)に合わない画像を除外する
        self._image_loader = image_loader or partial(load_image, limits=settings.image_limits())
        self._source_url: str | None = None  # 収集元のページ URL。画像取得の Referer に使う
        self._direction = 1  # 直前の移動方向(1=次、-1=前)。読み込みに失敗したとき、この向きに自動で進む
        self.autoplay = autoplay or AutoPlay()
        self._open_in_browser = browser_opener or partial(open_url, browser_path=settings.browser_path)
        self._history = history  # None なら、履歴は使わない(設定で無効、または DB を開けない)
        self._history_dialog: HistoryDialog | None = None
        self._play_job: str | None = None
        self._loading = False  # 画像の読み込み中。自動再生は、読み込み中は次へ進まない

        self._search_token = 0
        self._image_token = 0
        self._image: Image.Image | None = None
        self._photo: ImageTk.PhotoImage | None = None  # 参照を保持しないと表示が消える
        self._resize_job: str | None = None

        root.title("img-harvest-ui")
        root.geometry(f"{settings.window_width}x{settings.window_height}")
        root.minsize(480, 320)
        self.theme = THEMES.get(settings.theme, THEMES[DEFAULT_THEME])
        self._build_widgets()
        self._bind_events()
        self.set_theme(self.theme.name)  # ttk のスタイルと、各部品の色を反映する
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._poll_job: str | None = root.after(POLL_INTERVAL_MS, self._poll)

    # --- 構築 ---

    def _build_widgets(self) -> None:
        top = ttk.Frame(self.root, padding=8)
        top.pack(side=tk.TOP, fill=tk.X)
        ttk.Label(top, text="URL").pack(side=tk.LEFT)
        self.url_var = tk.StringVar()
        self.url_entry = ttk.Entry(top, textvariable=self.url_var)
        self.url_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        self.search_button = ttk.Button(top, text="検索", command=self.on_search)
        self.search_button.pack(side=tk.LEFT)
        self.history_button = ttk.Button(top, text="履歴", command=self.on_history)
        self.history_button.pack(side=tk.LEFT, padx=(4, 0))

        self.status_var = tk.StringVar(value="URLを入力して検索してください")
        ttk.Label(self.root, textvariable=self.status_var, anchor=tk.W, padding=(8, 4)).pack(side=tk.BOTTOM, fill=tk.X)

        # 表示中の画像の URL。選択してコピーできる(右クリックでもコピーできる)
        urlbar = ttk.Frame(self.root, padding=(8, 0))
        urlbar.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Label(urlbar, text="画像URL").pack(side=tk.LEFT)
        self.image_url_var = tk.StringVar()
        self.image_url_entry = ttk.Entry(urlbar, textvariable=self.image_url_var, state="readonly")
        self.image_url_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        self.web_button = ttk.Button(urlbar, text="Webで開く", command=self.on_open_web)
        self.web_button.pack(side=tk.LEFT)
        self._url_menu = EditMenu(self.url_entry, paste=True)
        self._image_url_menu = EditMenu(self.image_url_entry, paste=False, copy_all_when_no_selection=True)

        nav = ttk.Frame(self.root, padding=(8, 4))
        nav.pack(side=tk.BOTTOM, fill=tk.X)
        self.back_button = ttk.Button(nav, text="◀ BACK", command=self.on_prev)
        self.back_button.pack(side=tk.LEFT)
        self.position_var = tk.StringVar(value="0 / 0")
        # 位置の表示を押すと、番号を指定して移動できる(旧版と同じ)
        self.position_button = ttk.Button(nav, textvariable=self.position_var, command=self.on_jump)
        self.position_button.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        self.next_button = ttk.Button(nav, text="NEXT ▶", command=self.on_next)
        self.next_button.pack(side=tk.RIGHT)

        play = ttk.Frame(self.root, padding=(8, 0))
        play.pack(side=tk.BOTTOM, fill=tk.X)
        self.play_button = ttk.Button(play, text="▶ 再生", command=self.on_play_forward)
        self.play_button.pack(side=tk.LEFT)
        self.play_back_button = ttk.Button(play, text="◀ 逆再生", command=self.on_play_backward)
        self.play_back_button.pack(side=tk.LEFT, padx=4)
        self.stop_button = ttk.Button(play, text="■ STOP", command=self.on_stop)
        self.stop_button.pack(side=tk.LEFT)
        ttk.Label(play, text="間隔(秒・空=既定)").pack(side=tk.LEFT, padx=(16, 4))
        self.interval_var = tk.StringVar()
        self.interval_entry = ttk.Spinbox(
            play,
            from_=MIN_INTERVAL_MS / 1000,
            to=MAX_INTERVAL_MS / 1000,
            increment=0.1,
            width=6,
            textvariable=self.interval_var,
            command=self.apply_interval,
        )
        self.interval_entry.pack(side=tk.LEFT)

        self.canvas = tk.Canvas(self.root, background=self.theme.canvas_bg, highlightthickness=0)
        self.canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self._build_menubar()

    def _build_menubar(self) -> None:
        """メニュー「設定 > テーマ」(旧版の「setting > style」に相当)。"""
        menubar = tk.Menu(self.root, tearoff=False)
        settings_menu = tk.Menu(menubar, tearoff=False)
        theme_menu = tk.Menu(settings_menu, tearoff=False)
        self.theme_var = tk.StringVar(value=self.theme.name)
        for theme in THEMES.values():
            theme_menu.add_radiobutton(
                label=theme.label,
                value=theme.name,
                variable=self.theme_var,
                command=partial(self.set_theme, theme.name),
            )
        settings_menu.add_cascade(label="テーマ", menu=theme_menu)
        menubar.add_cascade(label="設定", menu=settings_menu)
        self.root.configure(menu=menubar)
        self.menubar = menubar

    # --- テーマ ---

    def set_theme(self, name: str) -> None:
        """配色をダーク / ライトに切り替える。保存はしない(設定の INI は読み取り専用)。"""
        theme = THEMES.get(name)
        if theme is None:
            return
        self.theme = theme
        self.theme_var.set(theme.name)
        apply_ttk_theme(ttk.Style(self.root), theme)
        self.root.configure(background=theme.bg)
        self.canvas.configure(background=theme.canvas_bg)
        self.canvas.itemconfigure("message", fill=theme.canvas_fg)  # 表示中のメッセージの色
        for context_menu in (self._url_menu, self._image_url_menu):
            context_menu.restyle(**menu_options(theme))
        if self._history_dialog is not None and self._history_dialog.exists():
            self._history_dialog.restyle(theme)
        logger.info("theme: %s", theme.name)

    def _bind_events(self) -> None:
        self.url_entry.bind("<Return>", lambda _event: self.on_search())
        self.canvas.bind("<Configure>", lambda _event: self._schedule_render())
        self.root.bind("<Left>", lambda _event: self._on_key(self.on_prev))
        self.root.bind("<Right>", lambda _event: self._on_key(self.on_next))
        self.root.bind("<space>", lambda _event: self._on_key(self.on_toggle_play))
        self.root.bind("<Escape>", lambda _event: self.on_escape())
        self.interval_entry.bind("<Return>", lambda _event: self.apply_interval())
        self.interval_entry.bind("<FocusOut>", lambda _event: self.apply_interval())
        # ボタンにキーボードのフォーカスを渡さない。フォーカス中のボタンは Space で押されるため、
        # Space(再生/停止)と二重に反応してしまう。ボタンはマウスで操作し、キーは上のショートカットを使う
        for button in (
            self.search_button,
            self.history_button,
            self.web_button,
            self.back_button,
            self.position_button,
            self.next_button,
            self.play_button,
            self.play_back_button,
            self.stop_button,
        ):
            button.configure(takefocus=False)

    def _on_key(self, action: Callable[[], None]) -> None:
        # URL入力中・画像URLの選択中・間隔の入力中のカーソル移動(左右キー)と Space を、ショートカットとして扱わない
        if self.root.focus_get() in (self.url_entry, self.image_url_entry, self.interval_entry):
            return
        action()

    # --- UIスレッドへの結果受け取り ---

    def _poll(self) -> None:
        try:
            self.runner.poll()
        finally:
            self._poll_job = self.root.after(POLL_INTERVAL_MS, self._poll)

    def shutdown(self) -> None:
        """定期 poll とワーカーを止める。ウィンドウは閉じない。"""
        if self._history_dialog is not None:
            self._history_dialog.close()
            self._history_dialog = None
        if self._poll_job is not None:
            self.root.after_cancel(self._poll_job)
            self._poll_job = None
        if self._resize_job is not None:
            self.root.after_cancel(self._resize_job)
            self._resize_job = None
        self._cancel_tick()
        self.runner.shutdown()

    def on_close(self) -> None:
        self.shutdown()
        self.root.destroy()

    # --- 検索履歴 ---

    def _record_history(self, result_count: int) -> None:
        """成功した検索を履歴に残す。履歴の失敗で、検索や表示を止めない。"""
        if self._history is None or self._source_url is None:
            return
        try:
            self._history.record(self._source_url, result_count)
        except sqlite3.Error as exc:
            logger.warning("履歴を記録できない: %s", type(exc).__name__)

    def on_history(self) -> None:
        """検索履歴の一覧を開く(開いていれば、最新の内容にして前面へ出す)。"""
        if self._history is None:
            self.status_var.set("検索履歴は無効です(設定の [history] enabled、またはデータベースを確認してください)")
            return
        if self._history_dialog is not None and self._history_dialog.exists():
            self._history_dialog.refresh()
            self._history_dialog.window.lift()
            return
        self._history_dialog = HistoryDialog(self.root, self._history, self._search_again, self.theme)

    def _search_again(self, url: str) -> None:
        """履歴の URL を入力欄へ入れて、検索する。"""
        self.url_var.set(url)
        self.on_search()

    # --- 検索 ---

    def on_search(self) -> None:
        url = validate_search_url(self.url_var.get())
        if url is None:
            messagebox.showwarning("URLを確認してください", "http:// または https:// で始まるURLを入力してください。")
            return
        self._search_token += 1
        token = self._search_token
        self._source_url = url
        self.search_button.state(["disabled"])
        self.status_var.set("画像URLを収集中...")
        logger.info("search started: %s", safe_url(url))
        self.runner.submit(
            partial(self._collect, url),
            partial(self._on_collected, token),
            partial(self._on_collect_error, token),
        )

    def _on_collected(self, token: int, urls: list[str]) -> None:
        if token != self._search_token:
            logger.debug("stale search result ignored (token=%d, current=%d)", token, self._search_token)
            return
        self.search_button.state(["!disabled"])
        self.on_stop()  # 一覧が差し替わるため、再生は止める
        self.state.load(urls)
        self._direction = 1
        logger.info("search finished: %d image URLs", len(urls))
        if not urls:
            self._clear_image("画像が見つかりませんでした(0件)")
            self.image_url_var.set("")
            self.status_var.set("画像が見つかりませんでした(0件)")
            self._record_history(0)
            self._update_position()
            return
        self.status_var.set(f"{len(urls)}件の画像URLを収集しました")
        self._record_history(len(urls))
        self._show_current()

    def _on_collect_error(self, token: int, exc: Exception) -> None:
        if token != self._search_token:
            return
        self.search_button.state(["!disabled"])
        self.status_var.set("画像URLの収集に失敗しました")
        log_failure("search", exc)
        messagebox.showerror("収集エラー", describe_error(exc))

    # --- 表示 ---

    def on_next(self) -> None:
        self.on_stop()  # 手動の移動は、再生を止める(旧版と同じ)
        self._direction = 1
        self.state.next()
        self._show_current()

    def on_prev(self) -> None:
        self.on_stop()
        self._direction = -1
        self.state.prev()
        self._show_current()

    def on_jump(self) -> None:
        """番号の入力を求め、その番号の画像へ移動する。取り消しは何もしない。不正な入力は理由を表示する。"""
        count = self.state.count
        if count == 0:
            self.status_var.set("移動できる画像がありません")
            return
        text = self._ask_number(f"ジャンプする番号を入力してください(1〜{count})")
        if text is None or not text.strip():
            return
        try:
            number = parse_jump_number(text, count)
        except ValueError as exc:
            messagebox.showwarning("番号を確認してください", str(exc))
            return
        self.jump_to(number)

    def jump_to(self, number: int) -> None:
        """1始まりの番号の画像へ移動する。手動の移動なので、再生は止める。"""
        if not self.state.jump(number):
            return
        self.on_stop()
        self._direction = 1
        self._show_current()

    def _ask_number(self, prompt: str) -> str | None:
        return ask_text(self.root, "ジャンプ", prompt, self.theme)

    # --- 外部ブラウザ ---

    def on_open_web(self) -> None:
        """表示中の画像のURLを、ブラウザで開く。旧版と同じく、再生は止める。"""
        url = self.state.current_url
        if url is None:
            self.status_var.set("開く画像がありません")
            return
        self.on_stop()
        if self._open_in_browser(url):
            self.status_var.set(f"ブラウザで開きました: {url}")
            logger.info("opened in browser: %s", safe_url(url))
        else:
            self.status_var.set(f"ブラウザで開けませんでした: {url}")
            logger.warning("browser open failed: %s", safe_url(url))

    # --- 自動再生 ---

    def on_play_forward(self) -> None:
        self._start_play(1)

    def on_play_backward(self) -> None:
        self._start_play(-1)

    def on_stop(self) -> None:
        self.autoplay.stop()
        self._cancel_tick()
        self._update_position()

    def on_toggle_play(self) -> None:
        """Space: 再生中なら止め、停止中なら直前の向き(初めは順方向)で再生を始める。"""
        if self.autoplay.playing:
            self.on_stop()
        else:
            self._start_play(self.autoplay.direction)

    def on_escape(self) -> None:
        """Esc: 再生を止めて、URL の入力欄へ戻る(一覧画面ができるまでの「一覧へ戻る」)。"""
        self.on_stop()
        self.url_entry.focus_set()
        self.url_entry.selection_range(0, tk.END)

    def apply_interval(self) -> None:
        """間隔の入力欄の値を、再生の間隔として使う。空なら指定を解除し、不正な値は理由を警告して元に戻す。"""
        try:
            milliseconds = parse_interval_seconds(self.interval_var.get())
        except ValueError as exc:
            messagebox.showwarning("再生間隔を確認してください", str(exc))
            fixed = self.autoplay.fixed_interval_ms
            self.interval_var.set("" if fixed is None else f"{fixed / 1000:g}")
            return
        if milliseconds is None:
            if self.autoplay.fixed_interval_ms is not None:
                self.autoplay.clear_interval()
                self.status_var.set("再生間隔の指定を解除しました(再生は 1.0 秒から、押すたびに遅くなります)")
            return
        if milliseconds == self.autoplay.fixed_interval_ms:
            return  # 変わっていない(FocusOut の繰り返しで、再生の待ち時間を数え直さない)
        self.autoplay.set_interval_ms(milliseconds)
        self.interval_var.set(f"{milliseconds / 1000:g}")
        if self.autoplay.playing:
            self._schedule_tick()
            self._update_position()
        self.status_var.set(f"再生間隔を {milliseconds / 1000:g} 秒にしました")
        logger.info("autoplay interval set: %d ms", milliseconds)

    def _start_play(self, direction: int) -> None:
        if self.state.count - self.state.failed_count < 2:
            self.status_var.set("再生できる画像が2枚以上ありません")
            return
        self.autoplay.start(direction)
        self._direction = direction
        self._schedule_tick()
        self._update_position()
        logger.info("autoplay: %s", self.autoplay.describe())

    def _schedule_tick(self) -> None:
        self._cancel_tick()
        interval = self.autoplay.interval_ms
        if interval is not None:
            self._play_job = self.root.after(interval, self._tick)

    def _cancel_tick(self) -> None:
        if self._play_job is not None:
            self.root.after_cancel(self._play_job)
            self._play_job = None

    def _tick(self) -> None:
        self._play_job = None
        if not self.autoplay.playing or self._loading:
            return  # 読み込み中なら、表示できた時点で次の予約をする
        self._direction = self.autoplay.direction
        if self._direction > 0:
            self.state.next()
        else:
            self.state.prev()
        self._show_current()

    def _show_current(self, note: str = "") -> None:
        self._update_position()
        url = self.state.current_url
        self.image_url_var.set(url or "")
        if url is None:
            return
        self._image_token += 1
        token = self._image_token
        self._loading = True
        self.status_var.set(f"読み込み中: {url}{note}")
        self.runner.submit(
            partial(self._image_loader, url, self._source_url),
            partial(self._on_image_loaded, token, url),
            partial(self._on_image_error, token, url),
        )

    def _on_image_loaded(self, token: int, url: str, image: Image.Image) -> None:
        if token != self._image_token:
            return
        self._image = image
        self._loading = False
        self.state.clear_failed()  # 番号指定で、失敗した画像へ戻って表示できた場合
        self.status_var.set(url)
        logger.debug("image loaded: %s %dx%d", safe_url(url), image.width, image.height)
        self._render()
        if self.autoplay.playing:
            self._schedule_tick()  # 表示できてから、間隔を数える

    def _on_image_error(self, token: int, url: str, exc: Exception) -> None:
        if token != self._image_token:
            return
        reason = describe_error(exc)
        self.state.mark_failed(reason)
        if isinstance(exc, ImageExcludedError):
            logger.info("image excluded: %s (%s)", safe_url(url), reason)
        else:
            logger.warning("image load failed: %s (%s: %s)", safe_url(url), type(exc).__name__, exc)
        self._update_position()
        if self.state.all_failed:
            self._loading = False
            self.on_stop()
            self._clear_image("表示できる画像がありませんでした")
            self.status_var.set(f"スキップ: {url} ({reason})。すべての画像({self.state.count}件)を表示できませんでした")
            return
        # 読み込めない画像と除外した画像は、直前の移動方向の次の画像へ自動で進む
        if self._direction > 0:
            self.state.next()
        else:
            self.state.prev()
        self._show_current(f"(直前の画像を飛ばしました: {reason})")

    def _update_position(self) -> None:
        number = self.state.index + 1 if self.state.count else 0
        text = f"{number} / {self.state.count}"
        if self.state.failed_count:
            text += f"(スキップ {self.state.failed_count}件)"
        if self.autoplay.playing:
            text += f"  {self.autoplay.describe()}"
        self.position_var.set(text)

    def _clear_image(self, message: str) -> None:
        self._image = None
        self._photo = None
        self.canvas.delete("all")
        self.canvas.create_text(
            self.canvas.winfo_width() // 2,
            self.canvas.winfo_height() // 2,
            text=message,
            fill=self.theme.canvas_fg,
            tags="message",
        )

    def _schedule_render(self) -> None:
        # ウィンドウのドラッグ中に連続発生する Configure を間引く
        if self._resize_job is not None:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(RESIZE_DEBOUNCE_MS, self._render)

    def _render(self) -> None:
        self._resize_job = None
        if self._image is None:
            return
        box_w, box_h = self.canvas.winfo_width(), self.canvas.winfo_height()
        size = fit_size(self._image.width, self._image.height, box_w, box_h)
        resized = self._image.resize(size, Image.Resampling.LANCZOS)
        self._photo = ImageTk.PhotoImage(resized)
        self.canvas.delete("all")
        self.canvas.create_image(box_w // 2, box_h // 2, image=self._photo, anchor=tk.CENTER)
