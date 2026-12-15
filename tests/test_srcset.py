import pytest

from scraper.srcset import Candidate, best_candidate, parse_srcset


def _urls(value: str) -> list[str]:
    return [candidate.url for candidate in parse_srcset(value)]


# --- 解析 ---


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("a.jpg 1x, b.jpg 2x", [Candidate("a.jpg", density=1.0), Candidate("b.jpg", density=2.0)]),
        ("a.jpg 400w, b.jpg 800w", [Candidate("a.jpg", width=400), Candidate("b.jpg", width=800)]),
        ("a.jpg", [Candidate("a.jpg")]),  # 記述子なし
        ("a.jpg 1.5x", [Candidate("a.jpg", density=1.5)]),
        ("a.jpg .5x", [Candidate("a.jpg", density=0.5)]),
        ("a.jpg 400W", [Candidate("a.jpg", width=400)]),  # 大文字
        ("", []),
        ("   ", []),
        (",,,", []),
    ],
)
def test_parse_srcset_basic(value: str, expected: list[Candidate]) -> None:
    assert parse_srcset(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "a.jpg 1x,b.jpg 2x",  # カンマの後に空白がない
        "a.jpg 1x ,  b.jpg 2x",
        "  a.jpg   1x  ,\n\tb.jpg\t2x  ",  # 空白・改行・タブの揺れ
        "a.jpg 1x, b.jpg 2x,",  # 末尾のカンマ
        ", a.jpg 1x, , b.jpg 2x",  # 先頭と途中の空のカンマ
    ],
)
def test_parse_srcset_tolerates_whitespace_and_extra_commas(value: str) -> None:
    assert _urls(value) == ["a.jpg", "b.jpg"]


def test_parse_srcset_keeps_commas_inside_urls() -> None:
    """画像の変換指定をパスに持つ CDN の URL は、カンマを含む。単純にカンマで分けると壊れる。"""
    value = "https://cdn.example.com/w_400,h_300,c_fill/img.jpg 400w, https://cdn.example.com/w_800,h_600,c_fill/img.jpg 800w"
    assert _urls(value) == [
        "https://cdn.example.com/w_400,h_300,c_fill/img.jpg",
        "https://cdn.example.com/w_800,h_600,c_fill/img.jpg",
    ]


def test_parse_srcset_treats_trailing_comma_of_a_url_as_separator_not_part_of_it() -> None:
    # URL の直後のカンマ(空白なしで続く)は区切り。記述子がない候補は、そこで終わる
    assert _urls("a.jpg, b.jpg 2x") == ["a.jpg", "b.jpg"]
    assert _urls("a.jpg, b.jpg, c.jpg") == ["a.jpg", "b.jpg", "c.jpg"]
    assert _urls("a.jpg,, b.jpg") == ["a.jpg", "b.jpg"]  # 末尾のカンマが複数でも、区切りとして扱う


def test_parse_srcset_does_not_split_urls_on_commas_without_whitespace() -> None:
    """仕様: 空白のない `a.jpg,b.jpg,c.jpg` は、1つの URL。末尾のカンマだけが区切りになる。"""
    assert _urls("a.jpg,b.jpg,c.jpg") == ["a.jpg,b.jpg,c.jpg"]


def test_parse_srcset_keeps_a_comma_that_is_inside_a_url_without_whitespace() -> None:
    # "a,b.jpg" は1つの URL(カンマの後に空白がないため、区切りではない)
    assert _urls("a,b.jpg 1x") == ["a,b.jpg"]


def test_parse_srcset_keeps_query_strings_and_data_like_urls_intact() -> None:
    value = "https://example.com/img.jpg?w=400&q=80 400w, https://example.com/img.jpg?w=800&q=80 800w"
    assert _urls(value) == ["https://example.com/img.jpg?w=400&q=80", "https://example.com/img.jpg?w=800&q=80"]


@pytest.mark.parametrize(
    "value",
    [
        "a.jpg 400w 2x",  # 幅と密度の併記は仕様で無効
        "a.jpg 2x 400w",
        "a.jpg abc",  # 解釈できない記述子
        "a.jpg 400h",  # h は未対応
        "a.jpg -1x",
        "a.jpg 1.5.5x",
    ],
)
def test_parse_srcset_drops_candidates_with_invalid_descriptors(value: str) -> None:
    assert parse_srcset(value) == []


def test_parse_srcset_drops_only_the_invalid_candidate() -> None:
    assert _urls("bad.jpg abc, good.jpg 2x") == ["good.jpg"]


def test_parse_srcset_is_not_confused_by_parentheses_in_descriptors() -> None:
    # 括弧の中のカンマは、区切りではない(仕様の手順)。解釈できない記述子なので、その候補は捨てる
    assert _urls("a.jpg (1, 2), b.jpg 2x") == ["b.jpg"]


# --- 最大の候補 ---


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("a.jpg 400w, b.jpg 1200w, c.jpg 800w", "b.jpg"),  # 幅が最大
        ("a.jpg 1x, b.jpg 3x, c.jpg 2x", "b.jpg"),  # 密度が最大
        ("a.jpg, b.jpg 2x", "b.jpg"),  # 記述子なしは 1x
        ("a.jpg, b.jpg 0.5x", "a.jpg"),  # 0.5x より、記述子なし(1x)が大きい
        ("only.jpg", "only.jpg"),
        ("a.jpg 400w, b.jpg 400w", "a.jpg"),  # 同じ大きさなら、先に書かれているもの
        ("a.jpg 1x, b.jpg 1x", "a.jpg"),
        ("a.jpg 10000w, b.jpg 3x", "a.jpg"),  # 幅と密度が混在する場合は、幅を優先する
    ],
)
def test_best_candidate_picks_the_largest(value: str, expected: str) -> None:
    assert best_candidate(value) == expected


@pytest.mark.parametrize("value", ["", "   ", ",", "a.jpg abc"])
def test_best_candidate_is_none_without_usable_candidates(value: str) -> None:
    assert best_candidate(value) is None


def test_best_candidate_with_cdn_urls_containing_commas() -> None:
    value = "https://c.example/w_100,h_100/x.jpg 100w, https://c.example/w_900,h_900/x.jpg 900w"
    assert best_candidate(value) == "https://c.example/w_900,h_900/x.jpg"
