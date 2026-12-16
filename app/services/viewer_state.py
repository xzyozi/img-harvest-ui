"""ビューアーの表示位置を管理する。UI に依存しない。"""


class ViewerState:
    """画像URLの一覧と、いま表示している位置。next/prev は端で反対側へ循環する。

    読み込みに失敗した画像は mark_failed で記録する。記録した画像は next/prev が飛ばす。
    jump は番号を明示した操作なので、失敗した画像にも移動できる。
    """

    def __init__(self) -> None:
        self._urls: list[str] = []
        self._index = 0
        self._failed: dict[int, str] = {}  # 位置(0始まり) -> 失敗の理由

    def load(self, urls: list[str]) -> None:
        """一覧を差し替え、先頭に戻す。失敗の記録も消す。"""
        self._urls = list(urls)
        self._index = 0
        self._failed = {}

    @property
    def count(self) -> int:
        return len(self._urls)

    @property
    def index(self) -> int:
        """0始まりの現在位置。一覧が空のときは 0。"""
        return self._index

    @property
    def current_url(self) -> str | None:
        return self._urls[self._index] if self._urls else None

    @property
    def failed_count(self) -> int:
        return len(self._failed)

    @property
    def all_failed(self) -> bool:
        """一覧が空でなく、すべての画像が失敗として記録されている。"""
        return bool(self._urls) and len(self._failed) == len(self._urls)

    @property
    def current_failed(self) -> bool:
        return self._index in self._failed

    def failures(self) -> list[tuple[str, str]]:
        """失敗した画像の (URL, 理由) を位置の順に返す。"""
        return [(self._urls[i], reason) for i, reason in sorted(self._failed.items())]

    def mark_failed(self, reason: str) -> None:
        """現在位置の画像を、読み込み失敗として記録する。一覧が空なら何もしない。"""
        if self._urls:
            self._failed[self._index] = reason

    def next(self) -> None:
        self._step(1)

    def prev(self) -> None:
        self._step(-1)

    def _step(self, direction: int) -> None:
        """direction の向きに、失敗していない次の画像へ移動する。見つからなければ動かない。"""
        total = len(self._urls)
        for offset in range(1, total + 1):
            candidate = (self._index + direction * offset) % total
            if candidate not in self._failed:
                self._index = candidate
                return

    def jump(self, number: int) -> bool:
        """1始まりの番号へ移動する。範囲外なら移動せず False を返す。"""
        if 1 <= number <= len(self._urls):
            self._index = number - 1
            return True
        return False
