"""robots.txt の解釈(RFC 9309)。通信は行わない。

標準ライブラリの RobotFileParser は、`*`(任意の文字列)と `$`(末尾)を扱わず、最長一致でもない。
そのため、許可されたページを拒否したり、禁止されたページを許可したりする。ここでは次を実装する。

- User-agent の行をまとめたグループ。製品名に一致するグループがあればそれを使い、なければ `*` のグループを使う
- Allow / Disallow の照合は、`*` と `$` を解釈した前方一致。最も長い規則が勝ち、同じ長さなら Allow が勝つ
- Crawl-delay(RFC 9309 には含まれないが、広く使われている拡張)
"""

from dataclasses import dataclass, field
import math
from urllib.parse import unquote, urlparse

_MAX_PATTERN_LENGTH = 2048  # 異常に長い規則は無視する(照合の時間を抑える)


@dataclass
class _Group:
    allow: list[str] = field(default_factory=list)
    disallow: list[str] = field(default_factory=list)
    crawl_delay: float | None = None


def _pattern_matches(pattern: str, path: str) -> bool:
    """pattern(`*` と末尾の `$` を含みうる)が、path の先頭に一致するか。"""
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    first, *rest = pattern.split("*")
    if not path.startswith(first):
        return False
    position = len(first)
    if not rest:
        return position == len(path) if anchored else True
    *middle, last = rest
    for part in middle:
        found = path.find(part, position)
        if found < 0:
            return False
        position = found + len(part)
    if anchored:
        return len(path) - len(last) >= position and path.endswith(last)
    return path.find(last, position) >= 0


def _normalize(text: str) -> str:
    # パーセントエンコードの有無で結果が変わらないように、規則と URL の両方を展開して比べる
    return unquote(text)


class RobotsRules:
    """1つのオリジンの robots.txt を解釈した結果。"""

    def __init__(self, text: str = "") -> None:
        self._groups: dict[str, _Group] = {}
        self._parse(text)

    def _parse(self, text: str) -> None:
        current: list[_Group] = []  # 直前の User-agent 行たちが共有するグループ
        reading_agents = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            name, separator, value = line.partition(":")
            if not separator:
                continue
            field_name, value = name.strip().lower(), value.strip()
            if field_name == "user-agent":
                if not reading_agents:
                    current = []
                    reading_agents = True
                agent = value.lower()
                if agent:
                    current.append(self._groups.setdefault(agent, _Group()))  # 同じ名前のグループは統合する
                continue
            reading_agents = False
            if field_name in ("allow", "disallow"):
                if not value or len(value) > _MAX_PATTERN_LENGTH:
                    continue  # 空の Disallow は「何も禁止しない」。空の Allow は意味がない
                for group in current:
                    (group.allow if field_name == "allow" else group.disallow).append(_normalize(value))
            elif field_name == "crawl-delay":
                try:
                    delay = float(value)
                except ValueError:
                    continue
                if math.isfinite(delay) and delay >= 0:
                    for group in current:
                        group.crawl_delay = delay

    def _group_for(self, agent: str) -> _Group | None:
        return self._groups.get(agent.lower()) or self._groups.get("*")

    def can_fetch(self, agent: str, url: str) -> bool:
        group = self._group_for(agent)
        if group is None:
            return True
        parts = urlparse(url)
        path = _normalize((parts.path or "/") + (f"?{parts.query}" if parts.query else ""))
        allow_length = max((len(rule) for rule in group.allow if _pattern_matches(rule, path)), default=-1)
        disallow_length = max((len(rule) for rule in group.disallow if _pattern_matches(rule, path)), default=-1)
        return allow_length >= disallow_length  # 同じ長さなら Allow。どちらにも一致しなければ(-1 同士で)許可

    def crawl_delay(self, agent: str) -> float | None:
        group = self._group_for(agent)
        return group.crawl_delay if group is not None else None


ALLOW_ALL = RobotsRules()
DISALLOW_ALL = RobotsRules("User-agent: *\nDisallow: /")
