"""srcset 属性の解析。GUI に依存しない。

HTML 仕様(srcset の解析手順)に沿う。要点は次のとおり。
- 候補は、カンマで区切られる。ただし URL 自体にカンマを含められる(画像の変換指定を持つ CDN の URL など)。
  そのため、まず空白で区切って URL を取り、URL の末尾のカンマだけを区切りとして扱う。
- 記述子は `400w`(幅)または `2x`(密度)。省略すると `1x`。
"""

from dataclasses import dataclass
import re

_WIDTH = re.compile(r"^(\d+)w$")
_DENSITY = re.compile(r"^(\d+(?:\.\d+)?|\.\d+)x$")
_WHITESPACE = " \t\n\f\r"


@dataclass(frozen=True)
class Candidate:
    url: str
    width: int | None = None  # `400w` の 400
    density: float | None = None  # `2x` の 2.0


def parse_srcset(value: str) -> list[Candidate]:
    """srcset の値を、候補のリストにする。解釈できない記述子を持つ候補は、記述子なしの候補として扱わず、捨てる。"""
    candidates: list[Candidate] = []
    position, length = 0, len(value)
    while position < length:
        # 候補の前の空白とカンマを読み飛ばす
        while position < length and (value[position] in _WHITESPACE or value[position] == ","):
            position += 1
        if position >= length:
            break

        # URL: 空白でない文字の並び
        start = position
        while position < length and value[position] not in _WHITESPACE:
            position += 1
        url = value[start:position]

        if url.endswith(","):
            # URL の末尾のカンマは区切り。記述子はない
            url = url.rstrip(",")
            descriptors: list[str] = []
        else:
            # 記述子: 次のカンマ(括弧の外)まで
            start = position
            depth = 0
            while position < length:
                char = value[position]
                if char == "(":
                    depth += 1
                elif char == ")" and depth:
                    depth -= 1
                elif char == "," and depth == 0:
                    break
                position += 1
            descriptors = value[start:position].split()

        if url:
            candidate = _candidate(url, descriptors)
            if candidate is not None:
                candidates.append(candidate)
    return candidates


def _candidate(url: str, descriptors: list[str]) -> Candidate | None:
    width: int | None = None
    density: float | None = None
    for descriptor in descriptors:
        lowered = descriptor.lower()
        if (match := _WIDTH.match(lowered)) and width is None and density is None:
            width = int(match.group(1))
        elif (match := _DENSITY.match(lowered)) and width is None and density is None:
            density = float(match.group(1))
        else:
            return None  # 解釈できない、または矛盾する記述子(仕様では、その候補を捨てる)
    return Candidate(url, width, density)


def best_candidate(value: str) -> str | None:
    """srcset から、最も大きい画像の URL を1つ選ぶ。候補がなければ None。

    - 幅記述子(`w`)を持つ候補があれば、その中で幅が最大のもの
    - なければ、密度記述子(`x`)が最大のもの(記述子なしは `1x` として扱う)
    - 同じ大きさなら、先に書かれているもの
    """
    candidates = parse_srcset(value)
    if not candidates:
        return None
    with_width = [c for c in candidates if c.width is not None]
    if with_width:
        return max(with_width, key=lambda c: c.width or 0).url
    return max(candidates, key=lambda c: c.density if c.density is not None else 1.0).url
