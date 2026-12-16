"""SQLite の接続と、スキーマの版管理(マイグレーション)。"""

from pathlib import Path
import sqlite3

import pytest

from app.storage import database
from app.storage.database import SCHEMA_VERSION, DatabaseVersionError, connect, migrate, schema_version


def _tables(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row["name"] for row in rows}


def test_new_database_is_created_at_the_latest_version(tmp_path: Path) -> None:
    connection = connect(tmp_path / "app.db")
    try:
        assert schema_version(connection) == SCHEMA_VERSION
        assert "search_history" in _tables(connection)
    finally:
        connection.close()


def test_parent_directory_is_created(tmp_path: Path) -> None:
    path = tmp_path / "a" / "b" / "app.db"
    connect(path).close()

    assert path.is_file()


def test_reopening_keeps_the_data_and_does_not_migrate_again(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    first = connect(path)
    first.execute("INSERT INTO search_history (url, first_searched_at, last_searched_at) VALUES ('u', 'a', 'a')")
    first.close()

    second = connect(path)
    try:
        assert second.execute("SELECT COUNT(*) FROM search_history").fetchone()[0] == 1
        assert schema_version(second) == SCHEMA_VERSION
    finally:
        second.close()


def test_memory_database_works() -> None:
    connection = connect(":memory:")
    try:
        assert schema_version(connection) == SCHEMA_VERSION
    finally:
        connection.close()


def test_newer_database_is_refused_and_left_untouched(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    raw = sqlite3.connect(path)
    raw.execute("CREATE TABLE future (x)")
    raw.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    raw.commit()
    raw.close()

    with pytest.raises(DatabaseVersionError, match="新しい"):
        connect(path)

    check = sqlite3.connect(path)
    try:
        assert check.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION + 1
        assert {row[0] for row in check.execute("SELECT name FROM sqlite_master WHERE type = 'table'")} == {"future"}
    finally:
        check.close()


def test_a_non_database_file_raises_and_does_not_leak_the_connection(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    path.write_bytes(b"this is not a sqlite database" * 100)

    with pytest.raises(sqlite3.DatabaseError):
        connect(path)
    path.unlink()  # 接続が閉じられていれば、Windows でも削除できる


def test_failed_migration_rolls_back_that_version(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    broken = (
        ("CREATE TABLE ok_table (x)", "CREATE TABLE ok_table (y)"),  # 2つ目が失敗する
    )
    monkeypatch.setattr(database, "MIGRATIONS", broken)
    monkeypatch.setattr(database, "SCHEMA_VERSION", 1)
    path = tmp_path / "app.db"

    with pytest.raises(sqlite3.OperationalError):
        connect(path)

    check = sqlite3.connect(path)
    try:
        assert check.execute("PRAGMA user_version").fetchone()[0] == 0  # 版は上がらない
        assert "ok_table" not in {row[0] for row in check.execute("SELECT name FROM sqlite_master")}  # 1つ目も戻る
    finally:
        check.close()


def test_migrations_apply_in_order_from_an_intermediate_version(monkeypatch: pytest.MonkeyPatch) -> None:
    steps = (("CREATE TABLE a (x)",), ("CREATE TABLE b (x)",), ("CREATE TABLE c (x)",))
    monkeypatch.setattr(database, "MIGRATIONS", steps)
    monkeypatch.setattr(database, "SCHEMA_VERSION", 3)
    connection = sqlite3.connect(":memory:", isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("CREATE TABLE a (x)")
    connection.execute("PRAGMA user_version = 1")  # 版 1 は適用済み
    try:
        assert migrate(connection) == 3
        assert {"a", "b", "c"} <= _tables(connection)
    finally:
        connection.close()


def test_history_url_is_unique(tmp_path: Path) -> None:
    connection = connect(tmp_path / "app.db")
    try:
        connection.execute("INSERT INTO search_history (url, first_searched_at, last_searched_at) VALUES ('u', 'a', 'a')")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO search_history (url, first_searched_at, last_searched_at) VALUES ('u', 'b', 'b')"
            )
    finally:
        connection.close()
