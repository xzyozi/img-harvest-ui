"""自動再生の間隔と向きの管理。UI に依存しない。

旧版(SC_Viewer v13)の操作に合わせる。
- 停止中に「再生」を押すと、基準の間隔(0.5 秒)に1段階(0.5 秒)を足した 1.0 秒間隔で始まる
- 再生中にもう一度押すたびに、間隔が1段階ずつ長くなる(遅くなる)
- 逆方向の再生に切り替えたときは、基準から数え直す(1.0 秒から)
- 停止すると間隔は破棄され、次に再生するときは 1.0 秒から始まる
"""

DEFAULT_BASE_MS = 500
DEFAULT_STEP_MS = 500


class AutoPlay:
    def __init__(self, base_ms: int = DEFAULT_BASE_MS, step_ms: int = DEFAULT_STEP_MS) -> None:
        self._base_ms = base_ms
        self._step_ms = step_ms
        self._interval_ms: int | None = None
        self._direction = 1

    @property
    def playing(self) -> bool:
        return self._interval_ms is not None

    @property
    def interval_ms(self) -> int | None:
        """再生中の間隔(ミリ秒)。停止中は None。"""
        return self._interval_ms

    @property
    def direction(self) -> int:
        """再生の向き(1=順方向、-1=逆方向)。停止中は最後の向き。"""
        return self._direction

    def start(self, direction: int) -> None:
        """direction の向きで再生を始める。再生中に同じ向きで呼ぶと、間隔が1段階長くなる。"""
        if direction not in (1, -1):
            raise ValueError("direction は 1 または -1")
        if self._interval_ms is None or direction != self._direction:
            self._interval_ms = self._base_ms
        self._direction = direction
        self._interval_ms += self._step_ms

    def stop(self) -> None:
        self._interval_ms = None

    def describe(self) -> str:
        """画面に出す短い説明。停止中は空文字。"""
        if self._interval_ms is None:
            return ""
        arrow = "▶" if self._direction > 0 else "◀"
        return f"{arrow} 再生中 {self._interval_ms / 1000:.1f}秒"
