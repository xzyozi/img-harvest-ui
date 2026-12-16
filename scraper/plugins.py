"""ローカル環境向けのフォールバック収集プラグインの受け口。

リポジトリ管理外の `data/plugins/*.py` に `collect(url, tree, *, include_svg=False)` を
定義すると、通常の収集で十分に画像が得られないケースのフォールバックとして呼び出せる。

注意:
- `data/plugins/` のコードは、読み込み時にそのまま実行される。信頼できるコードだけを置くこと。
- プラグインが `None` 以外を返すと、そのページでは通常の収集の結果を置き換える(`[]` を返すと結果は 0 件になる)。
  対象外のページは `None` を返す。
- プラグインが追加のページを取得するときは、`fetch_page(url)` を使う。robots.txt で許可されたページだけを、
  同じホストへの取得間隔(設定の間隔と Crawl-delay の大きい方)を空けて取得する。許可されていなければ
  `DisallowedByRobotsError` になる。`requests` などで直接取得すると、これらの確認は働かない。

例(data/plugins/example.py)::

    from scraper.plugins import fetch_page

    def collect(url, tree, *, include_svg=False):
        if "example.com" not in url:
            return None  # 対象外
        extra = fetch_page("https://example.com/gallery/page2")  # robots.txt と待機を守る
        return [*tree.xpath("//img/@data-full"), *extra.xpath("//img/@data-full")]
"""

from collections.abc import Callable
import importlib.util
import logging
from pathlib import Path
import threading
from typing import Protocol

from lxml import html

from scraper.http_client import fetch_tree_politely

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PLUGIN_DIR = PROJECT_ROOT / "data" / "plugins"


class FallbackCollector(Protocol):
    """フォールバック収集関数の契約。

    対象外のページでは None を返し、処理したページでは画像 URL のリストを返す。
    """

    def __call__(self, url: str, tree: html.HtmlElement, *, include_svg: bool = False) -> list[str] | None: ...


_lock = threading.Lock()
_collectors: list[FallbackCollector] = []
_loaded_files: set[Path] = set()


def fetch_page(url: str) -> html.HtmlElement:
    """プラグイン用の、礼儀正しいページ取得。robots.txt で許可されたページだけを、取得間隔を空けて取得する。

    許可されていなければ DisallowedByRobotsError を送出する(プラグインの実行は、警告ログを出して通常の収集に戻る)。
    """
    return fetch_tree_politely(url)


def register_fallback_collector(collector: FallbackCollector) -> None:
    """フォールバック収集関数を登録する。重複登録は無視する。"""
    with _lock:
        if collector not in _collectors:
            _collectors.append(collector)


def clear_fallback_collectors() -> None:
    """登録済みのフォールバック収集関数をすべて解除する(主にテスト用)。"""
    with _lock:
        _collectors.clear()
        _loaded_files.clear()


def _load_collector_from_file(path: Path) -> Callable[..., list[str] | None] | None:
    module_name = f"_img_harvest_plugin_{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    collector = getattr(module, "collect", None)
    return collector if callable(collector) else None


def load_plugins(directory: Path = DEFAULT_PLUGIN_DIR) -> int:
    """directory 配下の *.py (`_` 始まりを除く) から `collect` 関数を読み込み登録する。

    directory が存在しない場合は 0 を返す。読み込みに失敗したファイルは警告ログを出して飛ばす。
    """
    if not directory.is_dir():
        return 0
    loaded = 0
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_"):
            continue
        resolved = path.resolve()
        with _lock:
            if resolved in _loaded_files:
                continue
        try:
            collector = _load_collector_from_file(resolved)
        except Exception:
            logger.warning("プラグインの読み込みに失敗しました: %s", path.name, exc_info=True)
            continue
        with _lock:
            _loaded_files.add(resolved)
            if collector is not None and collector not in _collectors:
                _collectors.append(collector)
                loaded += 1
                logger.info("フォールバックプラグインを読み込みました: %s", path.name)
    return loaded


def run_fallback_collectors(url: str, tree: html.HtmlElement, *, include_svg: bool = False) -> list[str] | None:
    """登録済みフォールバック収集関数を順に試し、最初に None 以外を返した結果を返す。"""
    with _lock:
        snapshot = list(_collectors)
    for collector in snapshot:
        try:
            result = collector(url, tree, include_svg=include_svg)
        except Exception:
            logger.warning("フォールバックプラグインの実行に失敗しました", exc_info=True)
            continue
        if result is not None:
            return list(result)
    return None
