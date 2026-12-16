"""検索履歴の保存(SQLite)。"""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3

import pytest

from app.storage.database import connect
from app.storage.history import HistoryStore
from app.storage.settings import DEFAULT_DB_PATH, PROJECT_ROOT, Settings, load_settings

START = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


class Clock:
    """呼ぶたびに 1 分進む時計。"""

    def __init__(self) -> None:
        self.value = START

    def __call__(self) -> datetime:
        self.value += timedelta(minutes=1)
        return self.value


@pytest.fixture
def connection() -> Iterator[sqlite3.Connection]:
    conn = connect(":memory:")
    yield conn
    conn.close()


@pytest.fixture
def store(connection: sqlite3.Connection) -> HistoryStore:
    return HistoryStore(connection, max_entries=5, now=Clock())


def test_empty_history(store: HistoryStore) -> None:
    assert store.entries() == []
    assert store.count() == 0


def test_record_and_read_back(store: HistoryStore) -> None:
    store.record("https://example.com/a", 12)

    (entry,) = store.entries()
    assert entry.url == "https://example.com/a"
    assert entry.search_count == 1
    assert entry.last_result_count == 12
    assert entry.first_searched_at == entry.last_searched_at
    assert entry.last_searched_at.tzinfo is not None  # 協定世界時のタイムゾーンつき


def test_same_url_is_merged_and_updated(store: HistoryStore) -> None:
    store.record("https://example.com/a", 12)
    store.record("https://example.com/a", 0)  # 0件でも記録する。件数は最後の結果に更新される

    (entry,) = store.entries()
    assert store.count() == 1
    assert entry.search_count == 2
    assert entry.last_result_count == 0
    assert entry.last_searched_at > entry.first_searched_at


def test_newest_search_comes_first_and_research_moves_it_up(store: HistoryStore) -> None:
    for name in "abc":
        store.record(f"https://example.com/{name}", 1)
    store.record("https://example.com/a", 1)  # a をもう一度検索する

    assert [entry.url[-1] for entry in store.entries()] == ["a", "c", "b"]


def test_url_is_stripped_and_empty_is_rejected(store: HistoryStore) -> None:
    store.record("  https://example.com/a \n", 1)
    assert store.entries()[0].url == "https://example.com/a"

    with pytest.raises(ValueError):
        store.record("   ", 1)


def test_negative_result_count_is_stored_as_zero(store: HistoryStore) -> None:
    store.record("https://example.com/a", -3)
    assert store.entries()[0].last_result_count == 0


def test_oldest_entries_are_removed_over_the_limit(store: HistoryStore) -> None:
    for number in range(8):
        store.record(f"https://example.com/{number}", 1)

    urls = [entry.url[-1] for entry in store.entries()]
    assert urls == ["7", "6", "5", "4", "3"]  # 上限は5件。古いものから消える
    assert store.count() == 5


def test_researching_an_old_entry_protects_it_from_removal(store: HistoryStore) -> None:
    for number in range(5):
        store.record(f"https://example.com/{number}", 1)
    store.record("https://example.com/0", 1)  # 最も古い 0 を検索し直す
    store.record("https://example.com/new", 1)  # 上限を超えるので、最も古い 1 が消える

    urls = {entry.url.rsplit("/", 1)[1] for entry in store.entries()}
    assert urls == {"0", "2", "3", "4", "new"}


def test_filter_matches_part_of_the_url_ignoring_case(store: HistoryStore) -> None:
    store.record("https://Example.com/Cats", 1)
    store.record("https://example.com/dogs", 1)

    assert [entry.url for entry in store.entries("CATS")] == ["https://Example.com/Cats"]
    assert len(store.entries("example")) == 2
    assert store.entries("birds") == []


def test_filter_treats_wildcards_literally(store: HistoryStore) -> None:
    store.record("https://example.com/100%_real", 1)
    store.record("https://example.com/1000real", 1)

    assert [entry.url for entry in store.entries("100%_")] == ["https://example.com/100%_real"]
    assert [entry.url for entry in store.entries("%")] == ["https://example.com/100%_real"]


def test_filter_is_safe_against_sql_injection(store: HistoryStore) -> None:
    store.record("https://example.com/a", 1)

    assert store.entries("'; DROP TABLE search_history; --") == []
    assert store.count() == 1  # テーブルは無事


def test_url_with_quotes_is_stored_as_is(store: HistoryStore) -> None:
    url = "https://example.com/search?q=it's&x=\"y\"; DROP TABLE search_history"
    store.record(url, 1)

    assert store.entries()[0].url == url
    assert store.count() == 1


def test_japanese_urls_round_trip(store: HistoryStore) -> None:
    url = "https://ja.wikipedia.org/wiki/富士山"
    store.record(url, 5)

    assert store.entries("富士")[0].url == url


def test_limit_of_entries(store: HistoryStore) -> None:
    for number in range(5):
        store.record(f"https://example.com/{number}", 1)

    assert [entry.url[-1] for entry in store.entries(limit=2)] == ["4", "3"]


def test_delete_removes_only_that_entry(store: HistoryStore) -> None:
    for name in "abc":
        store.record(f"https://example.com/{name}", 1)
    target = next(entry for entry in store.entries() if entry.url.endswith("b"))

    assert store.delete(target.id)
    assert [entry.url[-1] for entry in store.entries()] == ["c", "a"]
    assert not store.delete(target.id)  # もうない


def test_clear_removes_everything_and_reports_the_count(store: HistoryStore) -> None:
    for name in "abc":
        store.record(f"https://example.com/{name}", 1)

    assert store.clear() == 3
    assert store.count() == 0
    assert store.clear() == 0


def test_invalid_max_entries_is_rejected(connection: sqlite3.Connection) -> None:
    with pytest.raises(ValueError):
        HistoryStore(connection, max_entries=0)


def test_history_survives_closing_and_reopening(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    first = connect(path)
    HistoryStore(first, now=Clock()).record("https://example.com/a", 7)
    first.close()

    second = connect(path)
    try:
        (entry,) = HistoryStore(second).entries()
        assert (entry.url, entry.last_result_count) == ("https://example.com/a", 7)
    finally:
        second.close()


def test_failed_record_rolls_back_without_leaving_a_transaction(connection: sqlite3.Connection) -> None:
    store = HistoryStore(connection, max_entries=5, now=Clock())
    store.record("https://example.com/a", 1)
    connection.execute("DROP TABLE search_history")

    with pytest.raises(sqlite3.OperationalError):
        store.record("https://example.com/b", 1)
    assert not connection.in_transaction  # 失敗しても、トランザクションを開いたままにしない


# --- 設定 ---


def test_history_settings_defaults() -> None:
    settings = Settings()
    assert settings.history_enabled is True
    assert settings.history_max_entries == 500
    assert settings.database_path() == DEFAULT_DB_PATH
    assert DEFAULT_DB_PATH == PROJECT_ROOT / "data" / "app.db"


def _ini(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "c.ini"
    path.write_text(text, encoding="utf-8")
    return path


def test_history_settings_from_the_ini(tmp_path: Path) -> None:
    ini = _ini(tmp_path, "[history]\nenabled = false\nmax_entries = 50\n[storage]\ndb_path = mydata/x.db\n")
    settings = load_settings(ini)

    assert settings.history_enabled is False
    assert settings.history_max_entries == 50
    assert settings.database_path() == PROJECT_ROOT / "mydata" / "x.db"  # 相対パスは、プロジェクトのルートから


def test_absolute_db_path_is_used_as_is(tmp_path: Path) -> None:
    ini = _ini(tmp_path, f"[storage]\ndb_path = {tmp_path / 'abs.db'}\n")

    assert load_settings(ini).database_path() == tmp_path / "abs.db"


@pytest.mark.parametrize("value", ["0", "-5", "abc"])
def test_invalid_max_entries_falls_back_to_the_default(tmp_path: Path, value: str) -> None:
    assert load_settings(_ini(tmp_path, f"[history]\nmax_entries = {value}\n")).history_max_entries == 500
