"""画像URLの抽出関数群。GUI に依存しない。

XPath の '//' は全階層を対象にするため、1回の評価で足りる。
1ページの取得とパースは SurDeep_imgthread が1回だけ行い、各関数へ共有する。

robots.txt の確認は、複数ページを自動で連続取得する img_webS_srcList だけで行う。
利用者が URL を指定して1ページを開く SurDeep_imgthread と画像の表示では、ブラウザと同じ扱いで確認しない。
"""

import logging
import threading
import time
from urllib.parse import urldefrag, urljoin

from lxml import html
import requests

from scraper.http_client import (
    DisallowedByRobotsError,
    FetchError,
    crawl_delay_for,
    fetch_tree,
    get_config,
    is_allowed_by_robots,
    safe_url,
)
from scraper.plugins import run_fallback_collectors
from scraper.srcset import best_candidate
from scraper.url_resolve import extract_css_urls, is_image_url, is_svg_url, resolve_img_url

logger = logging.getLogger(__name__)

# ページ取得の失敗として扱う例外(通信の失敗と、応答を利用できない場合)
_FETCH_ERRORS = (requests.RequestException, FetchError)
_MAX_FALLBACK_LINK_PAGES = 5  # リンク辿りフォールバックで取得するページ数の上限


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
        logger.warning("img_web_surfaceList failed: %s", safe_url(url), exc_info=True)
    return _dedupe(img_tags)


def _wait_before(url: str) -> float:
    """url を取得する前に待つ秒数。設定の間隔と、robots.txt の Crawl-delay の大きい方。"""
    return max(get_config().page_interval_sec, crawl_delay_for(url) or 0.0)


def img_webS_srcList(urls: list[str], *, include_svg: bool = False) -> list[str]:
    """複数URLに対する `//img/@src` を統合して返す。

    - 自動で連続取得するため、robots.txt で許可されていない URL は取得せず、ログに残して飛ばす
    - 2件目以降の取得の前に待機する(設定の間隔と Crawl-delay の大きい方)。最後のページの後は待たない
    - 取得に失敗した URL は、ログに残して飛ばす
    - すべての URL が取得できなかった場合は、最初のエラーを送出する(0件との区別のため)
    """
    img_tags: list[str] = []
    errors: list[Exception] = []
    started = time.perf_counter()
    for index, url in enumerate(urls):
        if not is_allowed_by_robots(url):
            logger.warning("img_webS_srcList: skipped by robots.txt: %s", safe_url(url))
            errors.append(DisallowedByRobotsError(f"robots.txt により取得が許可されていません: {safe_url(url)}"))
            continue
        if index > 0:
            wait = _wait_before(url)
            logger.debug("img_webS_srcList: waiting %.1fs before %s", wait, safe_url(url))
            time.sleep(wait)  # ページ間の待機(複数ページの連続取得用)
        try:
            tree = fetch_tree(url)
        except _FETCH_ERRORS as exc:
            logger.warning("img_webS_srcList: skipped %s (%s: %s)", safe_url(url), type(exc).__name__, exc)
            errors.append(exc)
        else:
            try:
                found = _resolve_xpath(url, tree, "//img/@src")
            except Exception:
                logger.warning("img_webS_srcList failed: %s", safe_url(url), exc_info=True)
            else:
                logger.debug("img_webS_srcList: %d images from %s", len(found), safe_url(url))
                img_tags.extend(found)

    result, svg_excluded = _finalize(img_tags, include_svg)
    logger.info(
        "img_webS_srcList: %d pages (%d skipped), %d image URLs, %.0fms",
        len(urls),
        len(errors),
        len(result),
        (time.perf_counter() - started) * 1000,
    )
    if svg_excluded:
        logger.info("img_webS_srcList: excluded %d SVG images (set include_svg to keep them)", svg_excluded)
    if urls and len(errors) == len(urls):
        raise errors[0]
    return result


def img_web_AHREFsrc(url: str, tree: html.HtmlElement | None = None) -> list[str]:
    """`//a/@href` のうち、画像拡張子のものを絶対URLで返す。"""
    img_tags: list[str] = []
    a_tags: list[str] = []
    tree = _tree_of(url, tree)
    try:
        a_tags.extend(_resolve_xpath(url, tree, "//a/@href"))
    except Exception:
        logger.warning("img_web_AHREFsrc failed: %s", safe_url(url), exc_info=True)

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
        logger.warning("web_P_imgsrc failed: %s", safe_url(url), exc_info=True)
    return _dedupe(img_tags)


def detaSlider(url: str, tree: html.HtmlElement | None = None) -> list[str]:
    """`//img/@data-src`(遅延読み込みの画像)を絶対URLで返す。"""
    img_tags: list[str] = []
    tree = _tree_of(url, tree)
    try:
        img_tags.extend(_resolve_xpath(url, tree, "//img/@data-src"))
    except Exception:
        logger.warning("detaSlider failed: %s", safe_url(url), exc_info=True)
    return _dedupe(img_tags)


def img_web_Aimgsrc(url: str, tree: html.HtmlElement | None = None) -> list[str]:
    """`//a/img/@src` を絶対URLで返す。"""
    img_tags: list[str] = []
    tree = _tree_of(url, tree)
    try:
        img_tags.extend(_resolve_xpath(url, tree, "//a/img/@src"))
    except Exception:
        logger.warning("img_web_Aimgsrc failed: %s", safe_url(url), exc_info=True)
    return _dedupe(img_tags)


def _srcset_values(tree: html.HtmlElement) -> list[tuple[str, str | None]]:
    """tree 内の srcset を持つ要素について、(srcset の値, その要素の src) を返す。img と picture 内の source が対象。

    遅延読み込みのサイトでは、srcset にプレースホルダー、data-srcset に本物の候補を入れることがある。
    両方ある場合は、候補を結合して扱い、その中から最大のものを選べるようにする。
    """
    pairs: list[tuple[str, str | None]] = []
    for img in tree.xpath("//img[@srcset or @data-srcset]"):
        combined = ", ".join(filter(None, (img.get("srcset"), img.get("data-srcset"))))
        pairs.append((combined, img.get("src")))
    for source in tree.xpath("//source[@srcset]"):
        pairs.append((source.get("srcset") or "", None))
    return pairs


def img_srcset(url: str, tree: html.HtmlElement | None = None) -> list[str]:
    """`<img srcset>`、`<img data-srcset>`、`<source srcset>` から、要素ごとに最大の画像を1つずつ絶対URLで返す。

    同じ画像の複数サイズが並ぶため、候補のうち最大のものだけを採る(幅記述子を優先。scraper.srcset を参照)。
    """
    tree = _tree_of(url, tree)
    best: list[str] = []
    try:
        for value, _src in _srcset_values(tree):
            candidate = best_candidate(value)
            if candidate is not None:
                best.append(candidate)
        resolved = _resolve_all(_base_of(url, tree), best)
    except Exception:
        logger.warning("img_srcset failed: %s", safe_url(url), exc_info=True)
        return []
    return _dedupe(resolved)


def _superseded_src_urls(url: str, tree: html.HtmlElement) -> set[str]:
    """srcset から最大の画像が取れる <img> の src(多くは小さい版)の URL。最大の候補と同じ URL は含めない。"""
    base = _base_of(url, tree)
    superseded: set[str] = set()
    for value, src in _srcset_values(tree):
        candidate = best_candidate(value)
        if candidate is None or not src:
            continue
        best_url = resolve_img_url(base, candidate)
        src_url = resolve_img_url(base, src)
        if best_url is not None and src_url is not None and src_url != best_url:
            superseded.add(src_url)
    return superseded


def img_style_url(url: str, tree: html.HtmlElement | None = None) -> list[str]:
    """`//@style` 内の CSS `url(...)` を絶対URLで返す(フォールバック用)。"""
    tree = _tree_of(url, tree)
    try:
        raw = [item for value in tree.xpath("//@style") for item in extract_css_urls(value)]
        resolved = _resolve_all(_base_of(url, tree), raw)
    except Exception:
        logger.warning("img_style_url failed: %s", safe_url(url), exc_info=True)
        return []
    return _dedupe(resolved)


def _finalize(urls: list[str], include_svg: bool) -> tuple[list[str], int]:
    """重複を除き、SVG を除く(include_svg=False のとき)。(結果, 除いた SVG の件数) を返す。"""
    unique = _dedupe(urls)
    if include_svg:
        return unique, 0
    kept = [item for item in unique if not is_svg_url(item)]
    return kept, len(unique) - len(kept)


def _extract_from_tree(
    url: str, tree: html.HtmlElement
) -> tuple[list[str], tuple[int, int, int, int, int, int, int], int]:
    """取得済みの 1 ページ分の tree から各抽出方法で画像 URL を集めて統合前のリストを返す。"""
    img_surfacelist: list[str] = []
    a_href_imglist: list[str] = []
    a_img_srclist: list[str] = []
    p_img_list: list[str] = []
    slide_list: list[str] = []
    srcset_list: list[str] = []
    style_list: list[str] = []

    # 結果リストは順序を固定して結合する(スレッドの完了順に依存させない)
    jobs = [
        (img_surfacelist, img_web_surfaceList),
        (a_href_imglist, img_web_AHREFsrc),
        (a_img_srclist, img_web_Aimgsrc),
        (p_img_list, web_P_imgsrc),
        (slide_list, detaSlider),
        (srcset_list, img_srcset),
        (style_list, img_style_url),
    ]
    threads = [threading.Thread(target=lambda out=out, func=func: out.extend(func(url, tree))) for out, func in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # srcset から最大の画像が取れる <img> の src(小さい版)は、同じ写真の重複になるため除く
    superseded = _superseded_src_urls(url, tree)
    combined = (
        [
            item
            for item in img_surfacelist + a_href_imglist + a_img_srclist + p_img_list + slide_list
            if item not in superseded
        ]
        + srcset_list
        + style_list
    )
    counts = (
        len(img_surfacelist),
        len(a_href_imglist),
        len(a_img_srclist),
        len(p_img_list),
        len(slide_list),
        len(srcset_list),
        len(style_list),
    )
    return combined, counts, len(superseded)


def _thumbnail_link_candidates(url: str, tree: html.HtmlElement, max_pages: int) -> list[str]:
    """子要素に画像または style を持つ `<a>` のリンク先(画像拡張子以外)を重複なしで返す。"""
    base = _base_of(url, tree)
    self_base = urldefrag(base).url
    candidates: list[str] = []
    for anchor in tree.xpath("//a[@href and (.//img or .//*[@style])]"):
        resolved = resolve_img_url(base, anchor.get("href") or "")
        if resolved is None or is_image_url(resolved) or urldefrag(resolved).url == self_base:
            continue
        if resolved not in candidates:
            candidates.append(resolved)
            if len(candidates) >= max_pages:
                break
    return candidates


def _fallback_linked_images(
    url: str, tree: html.HtmlElement, *, max_pages: int = _MAX_FALLBACK_LINK_PAGES
) -> list[str]:
    """ページ内に直接画像が無い場合のフォールバック。robots.txt で許可されたサムネイルリンク先だけ辿る。"""
    candidates = _thumbnail_link_candidates(url, tree, max_pages)
    if not candidates:
        return []

    collected: list[str] = []
    fetched_count = 0
    for link in candidates:
        if not is_allowed_by_robots(link):
            logger.warning("SurDeep_imgthread fallback: skipped by robots.txt: %s", safe_url(link))
            continue
        if fetched_count > 0:
            wait = _wait_before(link)
            logger.debug("SurDeep_imgthread fallback: waiting %.1fs before %s", wait, safe_url(link))
            time.sleep(wait)
        try:
            sub_tree = fetch_tree(link)
        except _FETCH_ERRORS as exc:
            logger.warning("SurDeep_imgthread fallback: skipped %s (%s: %s)", safe_url(link), type(exc).__name__, exc)
        else:
            found, _counts, _superseded = _extract_from_tree(link, sub_tree)
            collected.extend(found)
        finally:
            fetched_count += 1
    return collected


def SurDeep_imgthread(
    url: str,
    *,
    include_svg: bool = False,
    use_fallback: bool = True,
    tree: html.HtmlElement | None = None,
) -> list[str]:
    """1ページから各種抽出を並列実行し、重複を除いて統合する。ページ取得は1回だけ。

    - SVG は、Pillow で読めず、ロゴやアイコンが大半のため、既定では結果から除く(include_svg=True で含める)
    - use_fallback=True(既定)のとき:
      - ローカルプラグインが登録されており結果を返した場合は、そのフォールバック結果を採用する
      - ページ内に画像が見つからない場合は、robots.txt で許可されたリンク先(上限あり)をフォールバックで辿る
    - use_fallback=False のときは、そのページ単体の抽出だけを行う(別ページの取得もプラグインの実行もしない)。
      「そのページから何が取れるか」を調べるときに使う。
    - tree を渡すと、ページの取得を省略する(取得済みのページを再利用して、同じページを2回取得しないため)
    """
    # ページの取得とパースは1回だけ行い、各スクレイピング関数へ共有する
    started = time.perf_counter()
    if tree is None:
        tree = fetch_tree(url)

    combined, counts, superseded_count = _extract_from_tree(url, tree)
    merged, svg_excluded = _finalize(combined, include_svg)

    plugin_urls = run_fallback_collectors(url, tree, include_svg=include_svg) if use_fallback else None
    if plugin_urls is not None:
        resolved_plugin = _resolve_all(_base_of(url, tree), plugin_urls)
        merged, svg_excluded = _finalize(resolved_plugin, include_svg)
        logger.info("SurDeep_imgthread: fallback plugin matched %s -> %d image URLs", safe_url(url), len(merged))
        if svg_excluded:
            logger.info("SurDeep_imgthread: excluded %d SVG images (set include_svg to keep them)", svg_excluded)
        return merged

    if use_fallback and not merged:
        linked = _fallback_linked_images(url, tree)
        if linked:
            merged, svg_excluded = _finalize(linked, include_svg)
            logger.info(
                "SurDeep_imgthread: linked fallback %s -> %d image URLs",
                safe_url(url),
                len(merged),
            )

    img_cnt, a_href_cnt, a_img_cnt, p_img_cnt, data_src_cnt, srcset_cnt, style_cnt = counts
    # 取りこぼしの調査用に、抽出方法ごとの件数を出す(#21)
    logger.info(
        "SurDeep_imgthread: %s -> %d image URLs (img=%d a_href=%d a_img=%d p_img=%d data_src=%d srcset=%d) %.0fms",
        safe_url(url),
        len(merged),
        img_cnt,
        a_href_cnt,
        a_img_cnt,
        p_img_cnt,
        data_src_cnt,
        srcset_cnt,
        (time.perf_counter() - started) * 1000,
    )
    if style_cnt:
        logger.info("SurDeep_imgthread: style_url=%d", style_cnt)
    if superseded_count:
        logger.info("SurDeep_imgthread: dropped %d smaller <img src> variants that srcset supersedes", superseded_count)
    if svg_excluded:
        logger.info("SurDeep_imgthread: excluded %d SVG images (set include_svg to keep them)", svg_excluded)
    if not merged:
        logger.info("SurDeep_imgthread: no images found. page has %d <img> elements", len(tree.xpath("//img")))
    return merged
