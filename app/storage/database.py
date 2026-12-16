"""SQLite の接続と、スキーマの版管理(マイグレーション)。

版は `PRAGMA user_version` に持つ。MIGRATIONS の n 番目(1始まり)が、版 n-1 から n へ上げる SQL。
既存の版より新しい DB(新しいアプリで作られたもの)は、データを壊さないよう、開かずに DatabaseVersionError にする。
利用する側は、DB を使えなくても、アプリ全体を止めずに、その機能だけを無効にする。
"""

import logging
from pathlib import Path
import sqlite3

logger = logging.getLogger(__name__)

# 版 1: 検索履歴
MIGRATIONS: tuple[tuple[str, ...], ...] = (
    (
        """
        CREATE TABLE search_history (
            id INTEGER PRIMARY KEY,
            url TEXT NOT NULL UNIQUE,
            first_searched_at TEXT NOT NULL,
            last_searched_at TEXT NOT NULL,
            search_count INTEGER NOT NULL DEFAULT 1,
            last_result_count INTEGER NOT NULL DEFAULT 0
        )
        """,
        "CREATE INDEX idx_search_history_last ON search_history (last_searched_at DESC, id DESC)",
    ),
)
SCHEMA_VERSION = len(MIGRATIONS)


class DatabaseVersionError(Exception):
    """DB の版が、このアプリが扱える版より新しい。"""


def schema_version(connection: sqlite3.Connection) -> int:
    row = connection.execute("PRAGMA user_version").fetchone()
    return int(row[0])


def migrate(connection: sqlite3.Connection) -> int:
    """DB を最新の版へ上げる。版ごとに1つのトランザクションで行い、途中で失敗したらその版は反映しない。"""
    current = schema_version(connection)
    if current > SCHEMA_VERSION:
        raise DatabaseVersionError(
            f"データベースの版({current})が、このアプリが扱える版({SCHEMA_VERSION})より新しい。アプリを更新してください。"
        )
    for version in range(current + 1, SCHEMA_VERSION + 1):
        logger.info("データベースを版 %d へ更新する", version)
        try:
            connection.execute("BEGIN")
            for statement in MIGRATIONS[version - 1]:
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {int(version)}")  # PRAGMA は値を束縛できない。version は整数
            connection.execute("COMMIT")
        except sqlite3.Error:
            connection.execute("ROLLBACK")
            raise
    return schema_version(connection)


def connect(path: Path | str) -> sqlite3.Connection:
    """path の DB を開き(なければ作り)、最新の版へ上げる。メモリ上の DB は ":memory:" を渡す。

    接続は呼び出したスレッドでだけ使う(画面のスレッドで使う前提)。
    """
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, isolation_level=None)  # 手動でトランザクションを管理する
    connection.row_factory = sqlite3.Row
    try:
        migrate(connection)
    except BaseException:
        connection.close()
        raise
    return connection
