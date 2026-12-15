"""設定ファイル(INI)の読み込み。読み込み専用で、アプリから書き戻さない。

INI にしたのはコメントを書けるため。configparser は書き戻すときにコメントを失うので、
このモジュールは読み込みだけを提供する(#8)。

ファイルが無い・壊れている・値が不正な場合は、項目ごとに既定値へ戻す。
"""

import configparser
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "data" / "config.ini"


@dataclass(frozen=True)
class Settings:
    window_width: int = 1000
    window_height: int = 700


# Settings のフィールド名 -> (INI のセクション, キー)
_INI_KEYS: dict[str, tuple[str, str]] = {
    "window_width": ("window", "width"),
    "window_height": ("window", "height"),
}


def load_settings(path: Path = DEFAULT_CONFIG_PATH) -> Settings:
    """path の INI から Settings を作る。読めない項目は既定値を使う。"""
    parser = configparser.ConfigParser(interpolation=None)
    try:
        # utf-8-sig: メモ帳などが付ける BOM を許容する
        with path.open(encoding="utf-8-sig") as file:
            parser.read_file(file)
    except (OSError, UnicodeDecodeError, configparser.Error):
        # 構文エラー(セクション見出しなし、キー重複など)はファイル全体を既定値にする
        return Settings()

    values: dict[str, int] = {}
    for name, (section, key) in _INI_KEYS.items():
        try:
            value = parser.getint(section, key)
        except (configparser.Error, ValueError):
            continue  # セクション・キーが無い、または整数でない
        if value > 0:
            values[name] = value
    return Settings(**values)
