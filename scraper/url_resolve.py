"""画像URLの正規化。GUI に依存しない。"""

import re
from urllib.parse import urljoin, urlparse

IMG_STYLE = ["jpg", "png", "gif", "jpeg", "webp"]  # 画像として扱う拡張子(ドットなし・小文字)
SVG_EXTENSIONS = (".svg", ".svgz")  # Pillow で読めない画像。既定では収集結果から除く(#38)
FETCHABLE_SCHEMES = ("http", "https")  # requests で取得できるスキーム
_CSS_URL = re.compile(r"url\(\s*(['\"]?)(.+?)\1\s*\)", re.IGNORECASE)


def extract_css_urls(style_text: str) -> list[str]:
    """style 属性などの文字列から CSS の url(...) 内の参照文字列を出現順で返す。"""
    return [match.group(2) for match in _CSS_URL.finditer(style_text)]


def resolve_img_url(base_url: str, src: str) -> str | None:
    """src (相対/絶対/プロトコル相対) を base_url 基準の絶対URLに変換する。

    urljoin は `//host/x`、`/x`、`./x`、`../x`、クエリ付きを標準仕様どおりに扱う。

    次のものは None を返す。
    - 空の src と、`#` だけで始まる src。urljoin はこれらに対して base_url(ページ自身のURL)を返すため、
      そのままでは画像として結果に混ざる。
    - http(s) 以外の URL(`data:`、`javascript:`、`blob:`、`mailto:` など)。取得できないため。
    """
    stripped = src.strip()
    if not stripped or stripped.startswith("#"):
        return None
    resolved = urljoin(base_url, stripped)
    if urlparse(resolved).scheme not in FETCHABLE_SCHEMES:
        return None
    return resolved


def is_image_url(url: str) -> bool:
    """URL のパス部分の拡張子で画像か判定する。クエリ・フラグメントと大文字小文字は無視する。"""
    path = urlparse(url).path.lower()
    return path.endswith(tuple(f".{ext}" for ext in IMG_STYLE))


def is_svg_url(url: str) -> bool:
    """URL のパス部分の拡張子が SVG か。クエリ・フラグメントと大文字小文字は無視する。"""
    return urlparse(url).path.lower().endswith(SVG_EXTENSIONS)
