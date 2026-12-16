"""検索履歴。SQLite に、検索した URL を新しい順に残す。UI に依存しない。

- 同じ URL は1行にまとめ、最後の検索日時・検索回数・最後の結果件数を更新する
- 新しい順に max_entries 件だけ残し、古いものから削除する
- SQL は、値をすべてパラメーターで渡す(文字列に連結しない)
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import sqlite3

DEFAULT_MAX_ENTRIES = 500


@dataclass(frozen=True)
class HistoryEntry:
    id: int
    url: str
    first_searched_at: datetime  # 協定世界時(タイムゾーンつき)
    last_searched_at: datetime
    search_count: int
    last_result_count: int


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class HistoryStore:
    def __init__(
        self,
        connection: sqlite3.Connection,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries は 1 以上")
        self._connection = connection
        self._max_entries = max_entries
        self._now = now

    @staticmethod
    def _stamp(moment: datetime) -> str:
        # 文字列として並べ替えられる形(協定世界時、マイクロ秒まで)で保存する
        return moment.astimezone(timezone.utc).isoformat(timespec="microseconds")

    def record(self, url: str, result_count: int) -> None:
        """url を検索した記録を残す。既にあれば、日時・回数・件数を更新する。

        件数が上限を超えたら、古いものから削除する。
        """
        url = url.strip()
        if not url:
            raise ValueError("url が空")
        stamp = self._stamp(self._now())
        connection = self._connection
        connection.execute("BEGIN")
        try:
            connection.execute(
                """
                INSERT INTO search_history
                    (url, first_searched_at, last_searched_at, search_count, last_result_count)
                VALUES (?, ?, ?, 1, ?)
                ON CONFLICT (url) DO UPDATE SET
                    last_searched_at = excluded.last_searched_at,
                    search_count = search_count + 1,
                    last_result_count = excluded.last_result_count
                """,
                (url, stamp, stamp, max(0, int(result_count))),
            )
            connection.execute(
                """
                DELETE FROM search_history WHERE id NOT IN (
                    SELECT id FROM search_history ORDER BY last_searched_at DESC, id DESC LIMIT ?
                )
                """,
                (self._max_entries,),
            )
            connection.execute("COMMIT")
        except sqlite3.Error:
            connection.execute("ROLLBACK")
            raise

    def entries(self, query: str = "", limit: int = 200) -> list[HistoryEntry]:
        """新しい順の履歴。query があれば、URL にその文字列を含むものだけ(大文字小文字を区別しない)。"""
        query = query.strip()
        if query:
            rows = self._connection.execute(
                "SELECT * FROM search_history WHERE url LIKE ? ESCAPE '\\' "
                "ORDER BY last_searched_at DESC, id DESC LIMIT ?",
                (f"%{_escape_like(query)}%", limit),
            ).fetchall()
        else:
            rows = self._connection.execute(
                "SELECT * FROM search_history ORDER BY last_searched_at DESC, id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            HistoryEntry(
                id=row["id"],
                url=row["url"],
                first_searched_at=datetime.fromisoformat(row["first_searched_at"]),
                last_searched_at=datetime.fromisoformat(row["last_searched_at"]),
                search_count=row["search_count"],
                last_result_count=row["last_result_count"],
            )
            for row in rows
        ]

    def count(self) -> int:
        return int(self._connection.execute("SELECT COUNT(*) FROM search_history").fetchone()[0])

    def delete(self, entry_id: int) -> bool:
        """1件を削除する。存在したら True。"""
        cursor = self._connection.execute("DELETE FROM search_history WHERE id = ?", (entry_id,))
        return cursor.rowcount > 0

    def clear(self) -> int:
        """すべて削除する。削除した件数を返す。"""
        return self._connection.execute("DELETE FROM search_history").rowcount
