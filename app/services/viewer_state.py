"""ビューアーの表示位置を管理する。UI に依存しない。"""


class ViewerState:
    """画像URLの一覧と、いま表示している位置。next/prev は端で反対側へ循環する。"""

    def __init__(self) -> None:
        self._urls: list[str] = []
        self._index = 0

    def load(self, urls: list[str]) -> None:
        """一覧を差し替え、先頭に戻す。"""
        self._urls = list(urls)
        self._index = 0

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

    def next(self) -> None:
        if self._urls:
            self._index = (self._index + 1) % len(self._urls)

    def prev(self) -> None:
        if self._urls:
            self._index = (self._index - 1) % len(self._urls)

    def jump(self, number: int) -> bool:
        """1始まりの番号へ移動する。範囲外なら移動せず False を返す。"""
        if 1 <= number <= len(self._urls):
            self._index = number - 1
            return True
        return False
