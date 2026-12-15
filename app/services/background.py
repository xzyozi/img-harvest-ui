"""バックグラウンド実行と、UIスレッドへの結果の受け渡し。

tkinter はスレッドセーフではないため、ワーカースレッドからウィジェットを触らない。
ワーカーは結果をキューへ積み、UIスレッドが poll() でコールバックを実行する。
"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import queue
from typing import TypeVar

T = TypeVar("T")


class BackgroundRunner:
    def __init__(self, max_workers: int = 4) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers)
        self._results: queue.Queue[Callable[[], None]] = queue.Queue()

    def submit(
        self,
        func: Callable[[], T],
        on_success: Callable[[T], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        """func をワーカーで実行する。on_success / on_error は poll() を呼んだスレッドで実行される。"""

        def job() -> None:
            try:
                value = func()
            except Exception as exc:
                self._results.put(partial(on_error, exc))
            else:
                self._results.put(partial(on_success, value))

        self._executor.submit(job)

    def poll(self) -> int:
        """溜まった結果のコールバックを実行し、実行した件数を返す。UIスレッドから呼ぶ。"""
        executed = 0
        while True:
            try:
                callback = self._results.get_nowait()
            except queue.Empty:
                return executed
            executed += 1
            callback()

    def shutdown(self) -> None:
        """未開始の処理を破棄し、待たずに終了する。"""
        self._executor.shutdown(wait=False, cancel_futures=True)
