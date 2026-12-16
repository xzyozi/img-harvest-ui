"""robots.txt の規則の照合(RFC 9309)。`*`、`$`、最長一致、Allow 優先、グループの選び方(#48)。"""

import pytest

from scraper.robots import ALLOW_ALL, DISALLOW_ALL, RobotsRules

AGENT = "img-harvest-ui"
HOST = "https://example.com"


def _can(text: str, path: str, agent: str = AGENT) -> bool:
    return RobotsRules(text).can_fetch(agent, f"{HOST}{path}")


# --- Issue #48 の再現 ---

PICSUM = """User-agent: *
Allow: /$
Allow: /?*
Allow: /images
Allow: /images?*
Allow: /id/237/250
Disallow: /
"""


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/", True),  # Allow: /$ がトップページだけを許可する
        ("/?x=1", True),  # Allow: /?*
        ("/images", True),
        ("/images/1", True),
        ("/id/237/250", True),
        ("/foo", False),
        ("/id/1/2", False),
    ],
)
def test_picsum_robots(path: str, expected: bool) -> None:
    assert _can(PICSUM, path) is expected


@pytest.mark.parametrize(
    ("rule", "path", "expected"),
    [
        ("Disallow: /*.pdf$", "/a/b.pdf", False),
        ("Disallow: /*.pdf$", "/a/b.pdf?x=1", True),  # `$` は末尾。クエリが付けば一致しない
        ("Disallow: /*.pdf$", "/a/b.pdfx", True),
        ("Disallow: /*.pdf$", "/a/b.html", True),
        ("Disallow: /private*/", "/private1/x", False),
        ("Disallow: /private*/", "/private/x", False),  # `*` は空でもよい
        ("Disallow: /private*/", "/pub/x", True),
        ("Disallow: /*?session=", "/a?session=1", False),
        ("Disallow: /*?session=", "/a?other=1", True),
        ("Disallow: /a*b*c", "/aXXbYYc/z", False),
        ("Disallow: /a*b*c", "/aXXcYYb", True),  # 順序が違えば一致しない
        ("Disallow: /*", "/anything", False),
        ("Disallow: /private/", "/private/a", False),
        ("Disallow: /private/", "/private", True),  # 末尾のスラッシュまで含めて前方一致
    ],
)
def test_wildcards_and_end_anchor(rule: str, path: str, expected: bool) -> None:
    assert _can(f"User-agent: *\n{rule}\n", path) is expected


# --- 最長一致と Allow 優先 ---


def test_longest_rule_wins_regardless_of_order() -> None:
    allow_first = "User-agent: *\nAllow: /shop/public/\nDisallow: /shop/\n"
    disallow_first = "User-agent: *\nDisallow: /shop/\nAllow: /shop/public/\n"
    for text in (allow_first, disallow_first):
        assert _can(text, "/shop/public/a")
        assert not _can(text, "/shop/private/a")


def test_allow_wins_when_the_rules_have_the_same_length() -> None:
    assert _can("User-agent: *\nDisallow: /a/\nAllow: /a/\n", "/a/x")


def test_longer_disallow_beats_shorter_allow() -> None:
    assert not _can("User-agent: *\nAllow: /a/\nDisallow: /a/b/\n", "/a/b/c")


def test_no_matching_rule_allows() -> None:
    assert _can("User-agent: *\nDisallow: /x\n", "/y")


def test_empty_disallow_allows_everything() -> None:
    assert _can("User-agent: *\nDisallow:\n", "/anything")


def test_empty_allow_is_ignored() -> None:
    assert not _can("User-agent: *\nAllow:\nDisallow: /\n", "/anything")


# --- グループの選び方 ---


def test_product_group_takes_precedence_over_wildcard_group() -> None:
    text = "User-agent: img-harvest-ui\nDisallow: /\n\nUser-agent: *\nAllow: /\n"
    assert not _can(text, "/a")
    assert _can(text, "/a", agent="other-bot")


def test_agent_matching_is_case_insensitive() -> None:
    assert not _can("User-agent: IMG-Harvest-UI\nDisallow: /\n", "/a")


def test_user_agent_lines_separated_by_a_blank_line_share_one_group() -> None:
    # RFC 9309 の文法では、User-agent の行どうしの間に空行があってもグループは続く
    text = "User-agent: img-harvest-ui\n\nUser-agent: *\nDisallow: /\n"
    assert not _can(text, "/a")


def test_one_group_with_several_user_agent_lines_applies_to_each() -> None:
    text = "User-agent: botA\nUser-agent: img-harvest-ui\nDisallow: /x\n"
    assert not _can(text, "/x/1")
    assert not _can(text, "/x/1", agent="botA")
    assert _can(text, "/x/1", agent="botB")


def test_a_user_agent_line_after_rules_starts_a_new_group() -> None:
    text = "User-agent: botA\nDisallow: /a\nUser-agent: img-harvest-ui\nDisallow: /b\n"
    assert _can(text, "/a")
    assert not _can(text, "/b")


def test_groups_with_the_same_name_are_merged() -> None:
    text = "User-agent: *\nDisallow: /a\n\nUser-agent: *\nDisallow: /b\n"
    assert not _can(text, "/a")
    assert not _can(text, "/b")


def test_other_bots_only_file_allows_us() -> None:
    assert _can("User-agent: Googlebot\nDisallow: /\n", "/a")


# --- 書式のゆれ ---


def test_comments_blank_lines_case_and_spacing_are_tolerated() -> None:
    text = "# comment\n\nUSER-AGENT :  *  # all\nDISALLOW:   /secret   # hidden\r\n\r\nGarbage line without colon\n"
    assert not _can(text, "/secret/a")
    assert _can(text, "/open")


def test_percent_encoding_is_compared_after_decoding() -> None:
    text = "User-agent: *\nDisallow: /%E5%86%99%E7%9C%9F/\n"
    assert not _can(text, "/写真/a.jpg")  # 規則はエンコード済み、URL はそのままの日本語
    assert not _can(text, "/%E5%86%99%E7%9C%9F/a.jpg")
    assert not _can("User-agent: *\nDisallow: /写真/\n", "/%E5%86%99%E7%9C%9F/a.jpg")  # 規則が日本語で、URL がエンコード済み


def test_url_without_a_path_is_the_root() -> None:
    assert not RobotsRules("User-agent: *\nDisallow: /\n").can_fetch(AGENT, HOST)


def test_overlong_pattern_is_ignored() -> None:
    assert _can("User-agent: *\nDisallow: /" + "a*" * 2000 + "\n", "/aaaa")


def test_many_wildcards_do_not_take_exponential_time() -> None:
    text = "User-agent: *\nDisallow: /" + "a*" * 500 + "b\n"
    assert _can(text, "/" + "a" * 5000)  # 一致しない。時間がかからないこと


# --- Crawl-delay ---


@pytest.mark.parametrize(("value", "expected"), [("5", 5.0), ("0.5", 0.5), ("abc", None), ("-1", None), ("inf", None), ("nan", None)])
def test_crawl_delay_parsing(value: str, expected: float | None) -> None:
    assert RobotsRules(f"User-agent: *\nCrawl-delay: {value}\n").crawl_delay(AGENT) == expected


def test_crawl_delay_uses_the_group_that_applies() -> None:
    text = "User-agent: img-harvest-ui\nCrawl-delay: 9\n\nUser-agent: *\nCrawl-delay: 2\n"
    rules = RobotsRules(text)
    assert rules.crawl_delay(AGENT) == 9.0
    assert rules.crawl_delay("other-bot") == 2.0


def test_crawl_delay_is_none_without_a_group() -> None:
    assert RobotsRules("User-agent: other\nCrawl-delay: 3\n").crawl_delay(AGENT) is None


# --- 定数 ---


def test_allow_all_and_disallow_all() -> None:
    assert ALLOW_ALL.can_fetch(AGENT, f"{HOST}/a")
    assert ALLOW_ALL.crawl_delay(AGENT) is None
    assert not DISALLOW_ALL.can_fetch(AGENT, f"{HOST}/a")
    assert not DISALLOW_ALL.can_fetch(AGENT, HOST)
