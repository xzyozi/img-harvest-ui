"""画像URLの抽出関数群。GUI に依存しない。

XPath の '//' は全階層を対象にするため、1回の評価で足りる。
1ページの取得とパースは SurDeep_imgthread が1回だけ行い、各関数へ共有する。
"""

import logging
import threading
import time
from urllib.parse import urljoin

from lxml import etree, html
import requests

from scraper.http_client import fetch_tree, is_allowed_by_robots
from scraper.url_resolve import is_image_url, resolve_img_url

logger = logging.getLogger(__name__)

PAGE_INTERVAL_SEC = 1  # 複数ページの連続取得時の待機秒数

# ページ取得の失敗として扱う例外。ParserError は、本文が空のときに lxml が送出する
_FETCH_ERRORS = (requests.RequestException, etree.ParserError)


def _tree_of(url: str, tree: html.HtmlElement | None = None) -> html.HtmlElement:
    """tree が渡されていればそれを使い、無ければ取得する。(1ページの重複取得を避けるため)"""
    return tree if tree is not None else fetch_tree(url)


def _dedupe(items: list[str]) -> list[str]:
    """出現順を保ったまま重複を除く。"""
    return list(dict.fromkeys(items))


def _resolve_all(base_url: str, srcs: list[str]) -> list[str]:
    """各 src を絶対URLにする。空の src など、解決できないものは除く。"""
    resolved = (resolve_img_url(base_url, src) for src in srcs)
    return [item for item in resolved if item is not None]


def _base_of(url: str, tree: html.HtmlElement) -> str:
    """相対URLを解決するときの基準URLを返す。

    優先順位: `<base href>`(tree の基準URLを基準に解決) > tree の基準URL(リダイレクト後のURL) > 引数 url。
    tree の基準URLは fetch_tree が設定する。設定されていない tree では、引数 url を使う。
    """
    page_url = tree.base_url or url
    for href in tree.xpath("//base/@href"):
        if href.strip():
            return urljoin(page_url, href.strip())
    return page_url


def _resolve_xpath(url: str, tree: html.HtmlElement, expr: str) -> list[str]:
    """tree から expr の属性値を集め、基準URLで絶対URLにする。"""
    return _resolve_all(_base_of(url, tree), tree.xpath(expr))


def img_web_surfaceList(url: str, tree: html.HtmlElement | None = None) -> list[str]:
    """`//img/@src` を絶対URLで返す。"""
    img_tags: list[str] = []
    tree = _tree_of(url, tree)
    try:
        img_tags.extend(_resolve_xpath(url, tree, "//img/@src"))
    except Exception:
        logger.warning("img_web_surfaceList failed: %s", url, exc_info=True)
    return _dedupe(img_tags)


def img_webS_srcList(urls: list[str]) -> list[str]:
    """複数URLに対する `//img/@src` と `a/img/@src` を統合して返す。ページ間は待機する。

    取得に失敗した URL は、ログに残して飛ばす。
    ただし、すべての URL が失敗した場合は、最初のエラーを送出する(0件との区別のため)。
    """
    img_tags: list[str] = []
    errors: list[Exception] = []
    for url in urls:
        try:
            tree = fetch_tree(url)
        except _FETCH_ERRORS as exc:
            logger.warning("img_webS_srcList: skipped %s (%s: %s)", url, type(exc).__name__, exc)
            errors.append(exc)
        else:
            try:
                img_tags.extend(_resolve_xpath(url, tree, "//img/@src"))
            except Exception:
                logger.warning("img_webS_srcList (//img/@src) failed: %s", url, exc_info=True)
            try:
                img_tags.extend(_resolve_xpath(url, tree, "a/img/@src"))
            except Exception:
                logger.warning("img_webS_srcList (a/img/@src) failed: %s", url, exc_info=True)

        time.sleep(PAGE_INTERVAL_SEC)  # ページ間の待機(複数ページの連続取得用)

    if urls and len(errors) == len(urls):
        raise errors[0]
    return _dedupe(img_tags)


def deepHTML_img(url: str) -> list[str]:
    """リンク先ページを取得して画像を探す。現在は未使用。

    既知の制限: XPath `/img/@src` は html ルート直下の img だけを指すため、通常は何も取得できない。
    """
    img_tags: list[str] = []
    tree = fetch_tree(url)
    try:
        for href in tree.xpath("//a/@href"):
            # 連続取得: robots.txt を確認し、リンク先ごとに待機する
            link = resolve_img_url(_base_of(url, tree), href)
            if link is None or not is_allowed_by_robots(link):
                continue
            time.sleep(PAGE_INTERVAL_SEC)
            tree_link = fetch_tree(link)
            img_tags.extend(_resolve_all(url, tree_link.xpath("/img/@src")))
    except Exception:
        logger.warning("deepHTML_img failed: %s", url, exc_info=True)
    return _dedupe(img_tags)


def img_web_AHREFsrc(url: str, tree: html.HtmlElement | None = None) -> list[str]:
    """`//a/@href` のうち、画像拡張子のものを絶対URLで返す。"""
    img_tags: list[str] = []
    a_tags: list[str] = []
    tree = _tree_of(url, tree)
    try:
        a_tags.extend(_resolve_xpath(url, tree, "//a/@href"))
    except Exception:
        logger.warning("img_web_AHREFsrc failed: %s", url, exc_info=True)

    for href in a_tags:
        # クエリ付き(a.jpg?w=800)・大文字(a.JPG)も画像として判定する
        if is_image_url(href):
            img_tags.append(href)
    return _dedupe(img_tags)


def web_P_imgsrc(url: str, tree: html.HtmlElement | None = None) -> list[str]:
    """`//p/img/@src` を絶対URLで返す。"""
    img_tags: list[str] = []
    tree = _tree_of(url, tree)
    try:
        img_tags.extend(_resolve_xpath(url, tree, "//p/img/@src"))
    except Exception:
        logger.warning("web_P_imgsrc failed: %s", url, exc_info=True)
    return _dedupe(img_tags)


def detaSlider(url: str, tree: html.HtmlElement | None = None) -> list[str]:
    """`//img/@data-src` を返す。

    既知の制限: 他の関数と異なり、相対URLを絶対化しない(旧 image_scraper.py の挙動を維持)。
    """
    img_tags: list[str] = []
    tree = _tree_of(url, tree)
    try:
        for src in tree.xpath("//img/@data-src"):
            if src.strip():  # 空の data-src は除く(値そのものは変えない)
                img_tags.append(src)
    except Exception:
        logger.warning("detaSlider failed: %s", url, exc_info=True)
    return _dedupe(img_tags)


def img_web_Aimgsrc(url: str, tree: html.HtmlElement | None = None) -> list[str]:
    """`//a/img/@src` を絶対URLで返す。"""
    img_tags: list[str] = []
    tree = _tree_of(url, tree)
    try:
        img_tags.extend(_resolve_xpath(url, tree, "//a/img/@src"))
    except Exception:
        logger.warning("img_web_Aimgsrc failed: %s", url, exc_info=True)
    return _dedupe(img_tags)


def SurDeep_imgthread(url: str) -> list[str]:
    """1ページから5種類の抽出を並列実行し、重複を除いて統合する。ページ取得は1回だけ。"""
    img_surfacelist: list[str] = []
    a_href_imglist: list[str] = []
    a_img_srclist: list[str] = []
    p_img_list: list[str] = []
    slide_list: list[str] = []

    # ページの取得とパースは1回だけ行い、各スクレイピング関数へ共有する
    tree = fetch_tree(url)

    # 結果リストは順序を固定して結合する(スレッドの完了順に依存させない)
    jobs = [
        (img_surfacelist, img_web_surfaceList),
        (a_href_imglist, img_web_AHREFsrc),
        (a_img_srclist, img_web_Aimgsrc),
        (p_img_list, web_P_imgsrc),
        (slide_list, detaSlider),
    ]
    threads = [threading.Thread(target=lambda out=out, func=func: out.extend(func(url, tree))) for out, func in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    return _dedupe(img_surfacelist + a_href_imglist + a_img_srclist + p_img_list + slide_list)
