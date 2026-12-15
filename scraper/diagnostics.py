"""ページ内の「画像の書き方」を網羅的に調べる診断機能。収集の取りこぼしを見つけるために使う(#21)。

収集処理(image_scraper)とは独立していて、結果には影響しない。
"""

from dataclasses import dataclass, field
import re

from lxml import html

from scraper.image_scraper import _base_of, _resolve_all
from scraper.url_resolve import is_image_url

# 画像の書き方ごとの XPath。(名前, XPath, 値の取り出し方)
#   "value": 属性値そのものが URL
#   "srcset": 「URL 幅記述子, URL 幅記述子」の形式
#   "css_url": style 属性内の url(...)
_SOURCES: list[tuple[str, str, str]] = [
    ("img[src]", "//img/@src", "value"),
    ("img[data-src]", "//img/@data-src", "value"),
    ("img[data-original]", "//img/@data-original", "value"),
    ("img[data-lazy-src]", "//img/@data-lazy-src", "value"),
    ("img[srcset]", "//img/@srcset", "srcset"),
    ("img[data-srcset]", "//img/@data-srcset", "srcset"),
    ("source[srcset]", "//source/@srcset", "srcset"),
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
    if kind == "srcset":
        parts = (part.strip().split()[0] for value in raw for part in value.split(",") if part.strip())
        return list(parts)
    if kind == "css_url":
        return [match.group(2) for value in raw for match in _CSS_URL.finditer(value)]
    return list(raw)


def inspect_tree(url: str, tree: html.HtmlElement) -> list[SourceReport]:
    """tree に含まれる画像の書き方を、種類ごとに数えて返す。"""
    base = _base_of(url, tree)
    reports: list[SourceReport] = []
    for name, xpath, kind in _SOURCES:
        resolved = _resolve_all(base, _values(tree.xpath(xpath), kind))
        if kind == "image_link":
            resolved = [item for item in resolved if is_image_url(item)]
        elif kind == "other_link":
            resolved = [
                item for item in resolved if not is_image_url(item) and item.startswith(("http://", "https://"))
            ]
        reports.append(SourceReport(name, list(dict.fromkeys(resolved))))
    return reports
