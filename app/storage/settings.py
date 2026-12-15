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

from scraper.http_client import HttpConfig

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "data" / "config.ini"
DEFAULT_LOG_DIR = PROJECT_ROOT / "data" / "logs"

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
_HTTP = HttpConfig()  # 通信設定の既定値は HttpConfig を正とする
_MB = 1024 * 1024


@dataclass(frozen=True)
class Settings:
    window_width: int = 1000
    window_height: int = 700
    # [http]
    user_agent: str = _HTTP.user_agent
    connect_timeout: float = _HTTP.connect_timeout
    read_timeout: float = _HTTP.read_timeout
    max_page_mb: int = _HTTP.max_page_bytes // _MB
    max_image_mb: int = _HTTP.max_image_bytes // _MB
    page_interval_sec: float = _HTTP.page_interval_sec
    send_referer: bool = _HTTP.send_referer
    ca_bundle: str = _HTTP.ca_bundle
    # [logging]
    log_level: str = "INFO"
    log_to_file: bool = True

    def http_config(self) -> HttpConfig:
        return HttpConfig(
            user_agent=self.user_agent,
            connect_timeout=self.connect_timeout,
            read_timeout=self.read_timeout,
            max_page_bytes=self.max_page_mb * _MB,
            max_image_bytes=self.max_image_mb * _MB,
            page_interval_sec=self.page_interval_sec,
            send_referer=self.send_referer,
            ca_bundle=self.ca_bundle,
        )


# Settings のフィールド名 -> (INI のセクション, キー, 値の種類)
_INI_KEYS: dict[str, tuple[str, str, str]] = {
    "window_width": ("window", "width", "positive_int"),
    "window_height": ("window", "height", "positive_int"),
    "user_agent": ("http", "user_agent", "header_text"),
    "connect_timeout": ("http", "connect_timeout", "positive_float"),
    "read_timeout": ("http", "read_timeout", "positive_float"),
    "max_page_mb": ("http", "max_page_mb", "positive_int"),
    "max_image_mb": ("http", "max_image_mb", "positive_int"),
    "page_interval_sec": ("http", "page_interval", "non_negative_float"),
    "send_referer": ("http", "send_referer", "bool"),
    "ca_bundle": ("http", "ca_bundle", "ca_bundle"),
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
    if kind == "ca_bundle":
        # 空なら既定の証明書。指定があれば、実在するファイルであること(存在しないパスのままだと全通信が失敗する)
        if text and not Path(text).expanduser().is_file():
            raise ValueError(f"証明書ファイルが見つからない: {Path(text).name}")
        return str(Path(text).expanduser()) if text else ""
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
    return Settings(**values)
