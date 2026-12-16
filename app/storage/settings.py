"""設定ファイル(INI)の読み込み。読み込み専用で、アプリから書き戻さない。

INI にしたのはコメントを書けるため。configparser は書き戻すときにコメントを失うので、
このモジュールは読み込みだけを提供する(#8)。

ファイルが無い・壊れている・値が不正な場合は、項目ごとに既定値へ戻す。
不正な値と構文エラーは、ログ(警告)に残す。
"""

import configparser
from dataclasses import dataclass
import logging
from pathlib import Path
from typing import Any

from app.services.image_loader import DEFAULT_ASPECT_HIGH, DEFAULT_ASPECT_LOW, DEFAULT_SMALL_WIDTH, ImageLimits
from app.storage.history import DEFAULT_MAX_ENTRIES
from scraper.http_client import HttpConfig

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "data" / "config.ini"
DEFAULT_LOG_DIR = PROJECT_ROOT / "data" / "logs"
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "app.db"

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
THEME_NAMES = ("dark", "light")  # app.ui.theme.THEMES のキーと一致させる(テストで確認する)
DEFAULT_THEME = "dark"  # 旧版の既定(DarkTeal6)がダークのため
_HTTP = HttpConfig()  # 通信設定の既定値は HttpConfig を正とする
_MB = 1024 * 1024


@dataclass(frozen=True)
class Settings:
    window_width: int = 1000
    window_height: int = 700
    theme: str = DEFAULT_THEME  # "dark" または "light"。メニューから切り替えられるが、保存はしない
    # [http]
    user_agent: str = _HTTP.user_agent
    connect_timeout: float = _HTTP.connect_timeout
    read_timeout: float = _HTTP.read_timeout
    max_page_mb: int = _HTTP.max_page_bytes // _MB
    max_image_mb: int = _HTTP.max_image_bytes // _MB
    page_interval_sec: float = _HTTP.page_interval_sec
    send_referer: bool = _HTTP.send_referer
    # [collect]
    include_svg: bool = False
    # [display] 除外する画像の条件(既定値は旧版 SC_Viewer v13 と同じ)
    small_width: int = DEFAULT_SMALL_WIDTH  # この幅(px)以下は除外。0 で無効
    aspect_low: float = DEFAULT_ASPECT_LOW  # 高さ/幅 がこの値以下は除外
    aspect_high: float = DEFAULT_ASPECT_HIGH  # 高さ/幅 がこの値以上は除外
    # [browser] 画像のURLを開くブラウザの実行ファイル。空なら既定のブラウザ
    browser_path: str = ""
    # [storage] / [history]
    db_path: str = ""  # SQLite のファイル。空なら data/app.db。相対パスは、プロジェクトのルートからの位置
    history_enabled: bool = True
    history_max_entries: int = DEFAULT_MAX_ENTRIES
    # [logging]
    log_level: str = "INFO"
    log_to_file: bool = True

    def image_limits(self) -> ImageLimits:
        return ImageLimits(self.small_width, self.aspect_low, self.aspect_high)

    def database_path(self) -> Path:
        """SQLite のファイルの場所。"""
        if not self.db_path:
            return DEFAULT_DB_PATH
        path = Path(self.db_path).expanduser()
        return path if path.is_absolute() else PROJECT_ROOT / path

    def http_config(self) -> HttpConfig:
        return HttpConfig(
            user_agent=self.user_agent,
            connect_timeout=self.connect_timeout,
            read_timeout=self.read_timeout,
            max_page_bytes=self.max_page_mb * _MB,
            max_image_bytes=self.max_image_mb * _MB,
            page_interval_sec=self.page_interval_sec,
            send_referer=self.send_referer,
        )


# Settings のフィールド名 -> (INI のセクション, キー, 値の種類)
_INI_KEYS: dict[str, tuple[str, str, str]] = {
    "window_width": ("window", "width", "positive_int"),
    "window_height": ("window", "height", "positive_int"),
    "theme": ("window", "theme", "theme"),
    "user_agent": ("http", "user_agent", "header_text"),
    "connect_timeout": ("http", "connect_timeout", "positive_float"),
    "read_timeout": ("http", "read_timeout", "positive_float"),
    "max_page_mb": ("http", "max_page_mb", "positive_int"),
    "max_image_mb": ("http", "max_image_mb", "positive_int"),
    "page_interval_sec": ("http", "page_interval", "non_negative_float"),
    "send_referer": ("http", "send_referer", "bool"),
    "include_svg": ("collect", "include_svg", "bool"),
    "small_width": ("display", "small_width", "non_negative_int"),
    "aspect_low": ("display", "aspect_low", "positive_float"),
    "aspect_high": ("display", "aspect_high", "positive_float"),
    "browser_path": ("browser", "path", "path_text"),
    "db_path": ("storage", "db_path", "path_text"),
    "history_enabled": ("history", "enabled", "bool"),
    "history_max_entries": ("history", "max_entries", "positive_int"),
    "log_level": ("logging", "level", "log_level"),
    "log_to_file": ("logging", "to_file", "bool"),
}


def _read(parser: configparser.ConfigParser, section: str, key: str, kind: str) -> Any:
    """値を読んで検証する。不正なら ValueError、セクションやキーが無ければ configparser.Error。"""
    if kind == "bool":
        return parser.getboolean(section, key)
    if kind == "positive_int":
        value_int = parser.getint(section, key)
        if value_int <= 0:
            raise ValueError("1 以上の整数が必要")
        return value_int
    if kind == "non_negative_int":
        value_int = parser.getint(section, key)
        if value_int < 0:
            raise ValueError("0 以上の整数が必要")
        return value_int
    if kind in ("positive_float", "non_negative_float"):
        value_float = parser.getfloat(section, key)
        if value_float != value_float or value_float in (float("inf"), float("-inf")):
            raise ValueError("有限の数値が必要")
        if value_float < 0 or (kind == "positive_float" and value_float == 0):
            raise ValueError("正の数値が必要" if kind == "positive_float" else "0 以上の数値が必要")
        return value_float
    text = parser.get(section, key).strip()
    if kind == "log_level":
        if text.upper() not in LOG_LEVELS:
            raise ValueError(f"{'/'.join(LOG_LEVELS)} のいずれかが必要")
        return text.upper()
    if kind == "theme":
        if text.lower() not in THEME_NAMES:
            raise ValueError(f"{'/'.join(THEME_NAMES)} のいずれかが必要")
        return text.lower()
    if kind == "path_text":
        # 空は「指定なし」。実在するかは、使うときに確認する(設定の読み込みでは確認しない)
        if not text.isprintable():
            raise ValueError("印字可能な文字だけが必要")
        return text.strip('"')  # エクスプローラーの「パスのコピー」は、引用符で囲まれる
    if kind == "header_text":
        # HTTP ヘッダーに入れるため、ASCII の印字可能文字だけを許す(改行の混入と、送信時の文字コードエラーを防ぐ)
        if not text or not text.isascii() or not text.isprintable():
            raise ValueError("空でない ASCII の印字可能文字が必要")
        return text
    raise AssertionError(f"unknown kind: {kind}")


def load_settings(path: Path = DEFAULT_CONFIG_PATH) -> Settings:
    """path の INI から Settings を作る。読めない項目は既定値を使う。"""
    parser = configparser.ConfigParser(interpolation=None)
    try:
        # utf-8-sig: メモ帳などが付ける BOM を許容する
        with path.open(encoding="utf-8-sig") as file:
            parser.read_file(file)
    except FileNotFoundError:
        logger.info("設定ファイルがないため、既定値を使う: %s", path.name)
        return Settings()
    except (OSError, UnicodeDecodeError, configparser.Error) as exc:
        # 構文エラー(セクション見出しなし、キー重複など)はファイル全体を既定値にする
        logger.warning("設定ファイルを読めないため、既定値を使う: %s (%s)", path.name, type(exc).__name__)
        return Settings()

    values: dict[str, Any] = {}
    for name, (section, key, kind) in _INI_KEYS.items():
        try:
            values[name] = _read(parser, section, key, kind)
        except (configparser.NoSectionError, configparser.NoOptionError):
            continue  # 指定がない項目は、既定値のまま(警告しない)
        except (configparser.Error, ValueError) as exc:
            logger.warning("設定 [%s] %s が不正なため、既定値を使う: %s", section, key, exc)
    if values.get("aspect_low", DEFAULT_ASPECT_LOW) >= values.get("aspect_high", DEFAULT_ASPECT_HIGH):
        # 範囲が空(または逆転)だと、すべての画像を除外してしまう
        logger.warning("設定 [display] aspect_low は aspect_high より小さい必要があるため、2つとも既定値を使う")
        values.pop("aspect_low", None)
        values.pop("aspect_high", None)
    return Settings(**values)
