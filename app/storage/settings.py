"""設定ファイル(JSON)の読み込み。

ファイルが無い・壊れている・値が不正な場合は、項目ごとに既定値へ戻す。
"""

from dataclasses import dataclass, fields
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "data" / "config.json"


@dataclass(frozen=True)
class Settings:
    window_width: int = 1000
    window_height: int = 700


def load_settings(path: Path = DEFAULT_CONFIG_PATH) -> Settings:
    """path の JSON から Settings を作る。読めない項目は既定値を使う。"""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    if not isinstance(raw, dict):
        return Settings()

    values: dict[str, int] = {}
    for field in fields(Settings):
        value = raw.get(field.name)
        # bool は int のサブクラスなので除外する。正の整数だけ受け付ける
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            values[field.name] = value
    return Settings(**values)
