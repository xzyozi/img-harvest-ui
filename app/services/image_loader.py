"""画像の取得・デコードと、表示サイズの計算。"""

import io

from PIL import Image

from scraper.http_client import fetch_bytes


def load_image(url: str, referer: str | None = None) -> Image.Image:
    """url の画像を取得してデコードする。通信エラーとデコード失敗は例外で返す。

    referer は、収集元のページ URL。ホットリンク対策のサイトで、画像を取得できるようにするために付ける。
    """
    image = Image.open(io.BytesIO(fetch_bytes(url, referer)))
    image.load()  # 遅延デコードをワーカースレッドで済ませる
    return image


def fit_size(src_w: int, src_h: int, box_w: int, box_h: int) -> tuple[int, int]:
    """縦横比を保ったまま box に収まるサイズを返す。拡大はしない(box より小さい画像は原寸)。"""
    if src_w <= 0 or src_h <= 0 or box_w <= 0 or box_h <= 0:
        return (1, 1)
    scale = min(box_w / src_w, box_h / src_h, 1.0)
    return (max(1, round(src_w * scale)), max(1, round(src_h * scale)))
