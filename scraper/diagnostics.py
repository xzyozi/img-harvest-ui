"""ページ内の「画像の書き方」を網羅的に調べる診断機能。収集の取りこぼしを見つけるために使う(#21)。

収集処理(image_scraper)とは独立していて、結果には影響しない。
"""

from dataclasses import dataclass, field
import re

from lxml import html

from scraper.image_scraper import _base_of, _resolve_all, _srcset_values
from scraper.srcset import best_candidate
from scraper.url_resolve import is_image_url, is_svg_url

# 画像の書き方ごとの XPath。(名前, XPath, 値の取り出し方)
#   "value": 属性値そのものが URL
#   "srcset": 「URL 幅記述子, URL 幅記述子」の形式
#   "css_url": style 属性内の url(...)
_SOURCES: list[tuple[str, str, str]] = [
    ("img[src]", "//img/@src", "value"),
    ("img[data-src]", "//img/@data-src", "value"),
    ("img[data-original]", "//img/@data-original", "value"),
    ("img[data-lazy-src]", "//img/@data-lazy-src", "value"),
    # srcset は、収集(img_srcset)と同じく、要素ごとに最大の候補を1つ数える。属性の XPath は使わない
    ("img[srcset/data-srcset] の最大", "//img[@srcset or @data-srcset]", "img_srcset"),
    ("source[srcset] の最大", "//source[@srcset]", "source_srcset"),
    ("a[href] 画像の拡張子", "//a/@href", "image_link"),
    ("a[href] 拡張子なし(画像かは取得するまで不明)", "//a/@href", "other_link"),
    ("style の background-image", "//@style", "css_url"),
    ("meta og:image", '//meta[@property="og:image"]/@content', "value"),
]

_CSS_URL = re.compile(r"url\(\s*(['\"]?)(.+?)\1\s*\)", re.IGNORECASE)


@dataclass(frozen=True)
class SourceReport:
    """1つの書き方について、ページ内で見つかった URL(絶対URL、重複なし)。"""

    name: str
    urls: list[str] = field(default_factory=list)

    def missed(self, collected: set[str]) -> list[str]:
        """収集結果に含まれていない URL。"""
        return [url for url in self.urls if url not in collected]


def _values(raw: list[str], kind: str) -> list[str]:
    if kind == "css_url":
        return [match.group(2) for value in raw for match in _CSS_URL.finditer(value)]
    return list(raw)


def _srcset_best(tree: html.HtmlElement, kind: str) -> list[str]:
    """収集(img_srcset)と同じ規則で、要素ごとの最大の候補を返す。「未収集」が実際の取りこぼしを表すように。"""
    pairs = _srcset_values(tree)
    # _srcset_values は img を先に、source を後に並べる。img の件数で、どちらの種類かを分ける
    img_count = len(tree.xpath("//img[@srcset or @data-srcset]"))
    chosen = pairs[:img_count] if kind == "img_srcset" else pairs[img_count:]
    picked = (best_candidate(value) for value, _src in chosen)
    return [item for item in picked if item is not None]


def inspect_tree(url: str, tree: html.HtmlElement, *, include_svg: bool = False) -> list[SourceReport]:
    """tree に含まれる画像の書き方を、種類ごとに数えて返す。

    include_svg=False のとき、SVG は含めない(収集結果と同じ規則にそろえ、「未収集」に SVG が並ばないようにする)。
    """
    base = _base_of(url, tree)
    reports: list[SourceReport] = []
    for name, xpath, kind in _SOURCES:
        if kind in ("img_srcset", "source_srcset"):
            resolved = _resolve_all(base, _srcset_best(tree, kind))
        else:
            resolved = _resolve_all(base, _values(tree.xpath(xpath), kind))
        if kind == "image_link":
            resolved = [item for item in resolved if is_image_url(item)]
        elif kind == "other_link":
            resolved = [
                item for item in resolved if not is_image_url(item) and item.startswith(("http://", "https://"))
            ]
        if not include_svg:
            resolved = [item for item in resolved if not is_svg_url(item)]
        reports.append(SourceReport(name, list(dict.fromkeys(resolved))))
    return reports
