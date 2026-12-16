"""自動再生の間隔と向きの管理。UI に依存しない。

旧版(SC_Viewer v13)の操作に合わせる。
- 停止中に「再生」を押すと、基準の間隔(0.5 秒)に1段階(0.5 秒)を足した 1.0 秒間隔で始まる
- 再生中にもう一度押すたびに、間隔が1段階ずつ長くなる(遅くなる)
- 逆方向の再生に切り替えたときは、基準から数え直す(1.0 秒から)
- 停止すると間隔は破棄され、次に再生するときは 1.0 秒から始まる

旧版にない機能として、間隔を直接指定できる(set_interval_ms)。指定した間隔は、停止しても残り、
次に再生を始めるとき(向きを変えたときも)の最初の間隔になる。clear_interval で指定を解除する。
"""

DEFAULT_BASE_MS = 500
DEFAULT_STEP_MS = 500
MIN_INTERVAL_MS = 100  # 指定できる最短の間隔。これより短いと、読み込みが追いつかず、画面が落ち着かない
MAX_INTERVAL_MS = 60_000


class AutoPlay:
    def __init__(self, base_ms: int = DEFAULT_BASE_MS, step_ms: int = DEFAULT_STEP_MS) -> None:
        self._base_ms = base_ms
        self._step_ms = step_ms
        self._interval_ms: int | None = None
        self._fixed_ms: int | None = None  # 直接指定された間隔
        self._direction = 1

    @property
    def playing(self) -> bool:
        return self._interval_ms is not None

    @property
    def interval_ms(self) -> int | None:
        """再生中の間隔(ミリ秒)。停止中は None。"""
        return self._interval_ms

    @property
    def fixed_interval_ms(self) -> int | None:
        """直接指定された間隔(ミリ秒)。指定がなければ None。"""
        return self._fixed_ms

    @property
    def direction(self) -> int:
        """再生の向き(1=順方向、-1=逆方向)。停止中は最後の向き。"""
        return self._direction

    def start(self, direction: int) -> None:
        """direction の向きで再生を始める。再生中に同じ向きで呼ぶと、間隔が1段階長くなる。"""
        if direction not in (1, -1):
            raise ValueError("direction は 1 または -1")
        if self._interval_ms is None or direction != self._direction:
            if self._fixed_ms is not None:
                self._interval_ms = self._fixed_ms  # 指定された間隔で始める(段階は足さない)
            else:
                self._interval_ms = self._base_ms + self._step_ms
        else:
            self._interval_ms += self._step_ms
        self._direction = direction

    def stop(self) -> None:
        self._interval_ms = None

    def set_interval_ms(self, interval_ms: int) -> None:
        """間隔を直接指定する。再生中なら、すぐに反映する。範囲外は ValueError。"""
        if not MIN_INTERVAL_MS <= interval_ms <= MAX_INTERVAL_MS:
            raise ValueError(f"間隔は {MIN_INTERVAL_MS / 1000:g}〜{MAX_INTERVAL_MS / 1000:g} 秒で指定してください")
        self._fixed_ms = interval_ms
        if self._interval_ms is not None:
            self._interval_ms = interval_ms

    def clear_interval(self) -> None:
        """直接指定を解除する。再生中の間隔はそのままで、次に始めるときから旧版の既定(1.0 秒)に戻る。"""
        self._fixed_ms = None

    def describe(self) -> str:
        """画面に出す短い説明。停止中は空文字。"""
        if self._interval_ms is None:
            return ""
        arrow = "▶" if self._direction > 0 else "◀"
        return f"{arrow} 再生中 {self._interval_ms / 1000:.1f}秒"


def parse_interval_seconds(text: str) -> int | None:
    """入力された秒数をミリ秒にする。空(空白のみ)は None(指定の解除)。不正なら、理由つきで ValueError。"""
    text = text.strip()
    if not text:
        return None
    try:
        seconds = float(text)  # 全角の数字も受け付ける
    except ValueError:
        raise ValueError("再生間隔は、秒数の数値で入力してください(例: 1.5)") from None
    if seconds != seconds or seconds in (float("inf"), float("-inf")):
        raise ValueError("再生間隔は、有限の数値で入力してください")
    milliseconds = round(seconds * 1000)
    if not MIN_INTERVAL_MS <= milliseconds <= MAX_INTERVAL_MS:
        raise ValueError(f"再生間隔は {MIN_INTERVAL_MS / 1000:g}〜{MAX_INTERVAL_MS / 1000:g} 秒で入力してください")
    return milliseconds
