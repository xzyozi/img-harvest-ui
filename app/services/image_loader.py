"""画像の取得・デコードと、表示サイズの計算。"""

from dataclasses import dataclass
import io

from PIL import Image

from scraper.http_client import fetch_bytes

# 旧版(SC_Viewer v13)の閾値
DEFAULT_SMALL_WIDTH = 150  # この幅(px)以下の画像は除外する
DEFAULT_ASPECT_LOW = 0.277  # 高さ/幅 がこの値以下(極端な横長)の画像は除外する
DEFAULT_ASPECT_HIGH = 3.62  # 高さ/幅 がこの値以上(極端な縦長)の画像は除外する


class ImageExcludedError(Exception):
    """画像として読めたが、表示に向かないため除外した(小さすぎる、縦横比が極端)。メッセージは利用者向け。"""


@dataclass(frozen=True)
class ImageLimits:
    """表示から除外する画像の条件。small_width が 0 なら幅の除外をしない。"""

    small_width: int = DEFAULT_SMALL_WIDTH
    aspect_low: float = DEFAULT_ASPECT_LOW
    aspect_high: float = DEFAULT_ASPECT_HIGH

    def check(self, width: int, height: int) -> None:
        """除外すべきなら ImageExcludedError を送出する。"""
        if width <= 0 or height <= 0:
            raise ImageExcludedError(f"画像の大きさが不正です({width}x{height})。")
        if width <= self.small_width:
            raise ImageExcludedError(f"小さい画像のため除外しました(幅 {width}px、基準は {self.small_width}px 以下)。")
        ratio = height / width
        if ratio <= self.aspect_low:
            raise ImageExcludedError(f"極端な横長のため除外しました({width}x{height}、高さ/幅 = {ratio:.3f})。")
        if ratio >= self.aspect_high:
            raise ImageExcludedError(f"極端な縦長のため除外しました({width}x{height}、高さ/幅 = {ratio:.3f})。")


def load_image(url: str, referer: str | None = None, limits: ImageLimits | None = None) -> Image.Image:
    """url の画像を取得してデコードする。通信エラーとデコード失敗は例外で返す。

    referer は、収集元のページ URL。ホットリンク対策のサイトで、画像を取得できるようにするために付ける。
    limits を渡すと、大きさと縦横比を確認し、除外すべき画像は ImageExcludedError にする(デコードの前に判定する)。
    """
    image = Image.open(io.BytesIO(fetch_bytes(url, referer)))
    if limits is not None:
        limits.check(image.width, image.height)
    image.load()  # 遅延デコードをワーカースレッドで済ませる
    return image


def fit_size(src_w: int, src_h: int, box_w: int, box_h: int) -> tuple[int, int]:
    """縦横比を保ったまま box に収まるサイズを返す。拡大はしない(box より小さい画像は原寸)。"""
    if src_w <= 0 or src_h <= 0 or box_w <= 0 or box_h <= 0:
        return (1, 1)
    scale = min(box_w / src_w, box_h / src_h, 1.0)
    return (max(1, round(src_w * scale)), max(1, round(src_h * scale)))
