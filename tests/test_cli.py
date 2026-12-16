from collections.abc import Iterator
import io
import json
import logging
from pathlib import Path

from lxml import html
from PIL import Image
import pytest
import requests

from app import cli
from app.logging_setup import _HANDLER_TAG
from conftest import FakeResponse

URL = "https://example.com/gallery/"
IMAGES = ["https://example.com/a.jpg", "https://example.com/b.png", "https://example.com/c.gif"]


@pytest.fixture(autouse=True)
def _cli_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """実際の data/ にログを書かない。ルートロガーの設定は、テスト後に元へ戻す。"""
    monkeypatch.setattr(cli, "DEFAULT_LOG_DIR", tmp_path / "logs")
    root = logging.getLogger()
    level = root.level
    yield
    for handler in [h for h in root.handlers if getattr(h, _HANDLER_TAG, False)]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)


def _run(*argv: str) -> int:
    return cli.main(["--config", "no-such-file.ini", *argv])


def _fake_collect(monkeypatch: pytest.MonkeyPatch, result: list[str] | Exception) -> list[list[str]]:
    """収集関数をフェイクにし、渡された URL を記録して返す。include_svg は cli_include_svg に記録する。"""
    calls: list[list[str]] = []
    cli_include_svg.clear()

    def single(url: str, *, include_svg: bool = False) -> list[str]:
        calls.append([url])
        cli_include_svg.append(include_svg)
        if isinstance(result, Exception):
            raise result
        return result

    def multi(urls: list[str], *, include_svg: bool = False) -> list[str]:
        calls.append(list(urls))
        cli_include_svg.append(include_svg)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(cli, "SurDeep_imgthread", single)
    monkeypatch.setattr(cli, "img_webS_srcList", multi)
    return calls


cli_include_svg: list[bool] = []  # フェイクの収集関数が受け取った include_svg(呼び出しごと)


# --- collect ---


def test_collect_single_url_prints_count_and_numbered_urls(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = _fake_collect(monkeypatch, IMAGES)
    assert _run("collect", URL) == cli.EXIT_OK

    out = capsys.readouterr().out
    assert "収集: 3 件" in out
    assert "   1  https://example.com/a.jpg" in out
    assert "   3  https://example.com/c.gif" in out
    assert calls == [[URL]]


def test_collect_multiple_urls_uses_the_multi_page_collector(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_collect(monkeypatch, IMAGES)
    assert _run("collect", URL, "https://example.com/second/") == cli.EXIT_OK
    assert calls == [[URL, "https://example.com/second/"]]


def test_collect_json_output(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_collect(monkeypatch, IMAGES)
    assert _run("--json", "collect", URL) == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload == {"sources": [URL], "count": 3, "urls": IMAGES, "verify": []}


@pytest.mark.parametrize(
    "argv",
    [
        ("--json", "collect", URL),  # サブコマンドの前
        ("collect", URL, "--json"),  # サブコマンドの後ろ(URL の後)
        ("collect", "--json", URL),  # サブコマンドの直後
    ],
)
def test_common_options_are_accepted_before_and_after_the_subcommand(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], argv: tuple[str, ...]
) -> None:
    _fake_collect(monkeypatch, IMAGES)
    assert _run(*argv) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["count"] == 3


def test_common_options_are_accepted_after_inspect_too(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_inspect(monkeypatch)
    assert _run("inspect", URL, "--json") == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["collected"] == 2


def test_verbose_after_the_subcommand_sets_debug_level(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_collect(monkeypatch, IMAGES)
    _run("collect", URL, "-v")
    assert logging.getLogger().level == logging.DEBUG


def test_option_given_before_the_subcommand_is_not_overridden_by_defaults(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """メイン側で指定した値を、サブコマンド側の既定値が上書きしない。"""
    _fake_collect(monkeypatch, IMAGES)
    cli.main(["--json", "-v", "--config", "no-such-file.ini", "collect", URL])
    assert json.loads(capsys.readouterr().out)["count"] == 3
    assert logging.getLogger().level == logging.DEBUG


def test_options_default_when_not_given(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_collect(monkeypatch, IMAGES)
    cli.main(["collect", URL])  # --config も --json も -v も指定しない
    assert "収集: 3 件" in capsys.readouterr().out  # テキスト出力
    assert logging.getLogger().level != logging.DEBUG


# --- SVG(#38) ---


def test_svg_is_excluded_by_default_and_the_flag_is_passed_to_the_collector(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_collect(monkeypatch, IMAGES)
    _run("collect", URL)
    assert cli_include_svg == [False]


@pytest.mark.parametrize("argv", [("--include-svg", "collect", URL), ("collect", URL, "--include-svg")])
def test_include_svg_flag_is_accepted_before_and_after_the_subcommand(
    monkeypatch: pytest.MonkeyPatch, argv: tuple[str, ...]
) -> None:
    _fake_collect(monkeypatch, IMAGES)
    _run(*argv)
    assert cli_include_svg == [True]


def test_include_svg_flag_is_passed_to_the_multi_page_collector(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_collect(monkeypatch, IMAGES)
    _run("collect", URL, "https://example.com/second/", "--include-svg")
    assert cli_include_svg == [True]


def test_include_svg_can_be_turned_on_in_the_settings_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fake_collect(monkeypatch, IMAGES)
    config = tmp_path / "c.ini"
    config.write_text("[collect]\ninclude_svg = true\n[logging]\nto_file = false\n", encoding="utf-8")
    cli.main(["--config", str(config), "collect", URL])
    assert cli_include_svg == [True]


def test_inspect_hides_svg_unless_requested(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    page = '<html><body><img src="a.jpg"><img src="logo.svg"></body></html>'
    monkeypatch.setattr(cli, "fetch_tree", lambda url: html.fromstring(page.encode(), base_url=url))
    monkeypatch.setattr(
        cli,
        "SurDeep_imgthread",
        lambda url, *, include_svg=False, use_fallback=True, tree=None: [f"{URL}a.jpg"],
    )

    _run("--json", "inspect", URL)
    rows = {row["name"]: row for row in json.loads(capsys.readouterr().out)["sources"]}
    assert rows["img[src]"]["found"] == 1  # logo.svg は数えない
    assert rows["img[src]"]["missed"] == []  # 「未収集」にも並ばない

    _run("--json", "inspect", URL, "--include-svg")
    rows = {row["name"]: row for row in json.loads(capsys.readouterr().out)["sources"]}
    assert rows["img[src]"]["found"] == 2
    assert rows["img[src]"]["missed"] == [f"{URL}logo.svg"]


def test_collect_limit_shows_first_n_but_reports_total(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_collect(monkeypatch, IMAGES)
    assert _run("collect", URL, "--limit", "2") == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "収集: 3 件" in out
    assert "c.gif" not in out
    assert "他 1 件" in out


def test_collect_limit_zero_shows_no_urls(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_collect(monkeypatch, IMAGES)
    assert _run("--json", "collect", URL, "--limit", "0") == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 3
    assert payload["urls"] == []


def test_collect_zero_images_returns_exit_code_3(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_collect(monkeypatch, [])
    assert _run("collect", URL) == cli.EXIT_NO_IMAGES
    assert "収集: 0 件" in capsys.readouterr().out


def _http_error(status: int) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (_http_error(404), "HTTP 404"),
        (_http_error(500), "HTTP 500"),
        (_http_error(403), "拒否"),  # ボット対策などで、サイトが取得を拒否した可能性
        (_http_error(429), "多すぎる"),  # アクセス過多
        (requests.Timeout(), "タイムアウト"),
        (requests.ConnectionError(), "接続できません"),
    ],
)
def test_collect_failure_returns_exit_code_1_with_readable_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], error: Exception, expected: str
) -> None:
    _fake_collect(monkeypatch, error)
    assert _run("collect", URL) == cli.EXIT_FAILED
    captured = capsys.readouterr()
    assert expected in captured.err
    assert captured.out == ""  # 失敗時は、結果を標準出力に出さない


@pytest.mark.parametrize("bad", ["not-a-url", "ftp://example.com/", "example.com", "file:///etc/passwd", ""])
def test_collect_rejects_invalid_urls_without_fetching(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], bad: str
) -> None:
    calls = _fake_collect(monkeypatch, IMAGES)
    assert _run("collect", URL, bad) == cli.EXIT_USAGE
    assert "http" in capsys.readouterr().err
    assert calls == []  # 1つでも不正なら、1件も取得しない


@pytest.mark.parametrize("option", ["--limit", "--verify"])
def test_collect_rejects_negative_numbers(monkeypatch: pytest.MonkeyPatch, option: str) -> None:
    calls = _fake_collect(monkeypatch, IMAGES)
    assert _run("collect", URL, option, "-1") == cli.EXIT_USAGE
    assert calls == []


def test_missing_command_and_missing_url_are_usage_errors(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as no_command:
        _run()
    assert no_command.value.code == cli.EXIT_USAGE
    with pytest.raises(SystemExit) as no_url:
        _run("collect")
    assert no_url.value.code == cli.EXIT_USAGE
    assert capsys.readouterr().err  # 使い方が表示される


# --- collect --verify ---


def _verify_loader(monkeypatch: pytest.MonkeyPatch, failing: set[str]) -> list[tuple[str, str | None]]:
    calls: list[tuple[str, str | None]] = []

    def fake_load(url: str, referer: str | None = None) -> Image.Image:
        calls.append((url, referer))
        if url in failing:
            raise _http_error(403)
        image = Image.new("RGB", (40, 30))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return Image.open(io.BytesIO(buffer.getvalue()))

    monkeypatch.setattr(cli, "load_image", fake_load)
    return calls


def test_verify_picks_evenly_spaced_images_with_the_source_page_as_referer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_collect(monkeypatch, IMAGES)
    loads = _verify_loader(monkeypatch, failing=set())
    assert _run("collect", URL, "--verify", "2") == cli.EXIT_OK

    # 3件から2枚なら、先頭と末尾。Referer は収集元のページ
    assert loads == [(IMAGES[0], URL), (IMAGES[2], URL)]
    out = capsys.readouterr().out
    assert "検証: 全 3 件から等間隔に 2 枚を取得" in out
    assert "OK    [   1] 40x30 PNG" in out
    assert "OK    [   3] 40x30 PNG" in out  # 収集結果の中の位置が分かる


def test_verify_failure_returns_exit_code_4_and_shows_reason(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_collect(monkeypatch, IMAGES)
    _verify_loader(monkeypatch, failing={IMAGES[1]})
    assert _run("collect", URL, "--verify", "3") == cli.EXIT_VERIFY_FAILED

    out = capsys.readouterr().out
    assert "FAIL  [   2] HTTPError" in out
    assert "HTTP 403" in out
    assert out.count("OK ") == 2  # 失敗があっても、残りの画像は確認する


def test_verify_results_are_in_json(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_collect(monkeypatch, IMAGES)
    _verify_loader(monkeypatch, failing={IMAGES[1]})
    _run("--json", "collect", URL, "--verify", "3")
    verify = json.loads(capsys.readouterr().out)["verify"]
    assert verify[0] == {"no": 1, "url": IMAGES[0], "ok": True, "width": 40, "height": 30, "format": "PNG"}
    assert verify[1]["no"] == 2
    assert verify[1]["ok"] is False
    assert verify[1]["error"] == "HTTPError"


@pytest.mark.parametrize(
    ("total", "count", "expected"),
    [
        (10, 3, [1, 5, 10]),  # 先頭・中間・末尾
        (10, 2, [1, 10]),
        (10, 1, [1]),  # 1枚なら先頭
        (5, 5, [1, 2, 3, 4, 5]),  # 件数と同じなら、すべて
        (3, 10, [1, 2, 3]),  # 件数より多ければ、すべて
        (100, 4, [1, 34, 67, 100]),
        (0, 3, []),
        (5, 0, []),
        (5, -1, []),
    ],
)
def test_pick_evenly_includes_first_and_last_and_spreads_the_rest(total: int, count: int, expected: list[int]) -> None:
    items = [f"u{n}" for n in range(1, total + 1)]
    picked = cli.pick_evenly(items, count)
    assert [position for position, _ in picked] == expected
    assert all(item == f"u{position}" for position, item in picked)  # 位置と要素が対応している


def test_pick_evenly_has_no_duplicates() -> None:
    for total in range(1, 40):
        for count in range(1, total + 1):
            positions = [position for position, _ in cli.pick_evenly(["x"] * total, count)]
            assert len(positions) == len(set(positions)) == count
            assert positions == sorted(positions)


def test_verify_more_than_available_checks_only_what_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_collect(monkeypatch, IMAGES[:1])
    loads = _verify_loader(monkeypatch, failing=set())
    assert _run("collect", URL, "--verify", "10") == cli.EXIT_OK
    assert len(loads) == 1


def test_verify_is_skipped_when_nothing_was_collected(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_collect(monkeypatch, [])
    loads = _verify_loader(monkeypatch, failing=set())
    assert _run("collect", URL, "--verify", "3") == cli.EXIT_NO_IMAGES
    assert loads == []


# --- inspect ---

INSPECT_HTML = """
<html><body>
  <img src="a.jpg">
  <img src="b.jpg" data-original="c.jpg" srcset="d-1x.jpg 1x, d-2x.jpg 2x">
</body></html>
"""


def _fake_inspect(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    """inspect の通信をフェイクにする。fetch_tree と SurDeep_imgthread の呼び出しを記録して返す。"""
    calls: list[dict[str, object]] = []

    def fake_fetch(url: str) -> html.HtmlElement:
        calls.append({"fetch": url})
        return html.fromstring(INSPECT_HTML.encode(), base_url=url)

    def fake_collect(
        url: str, *, include_svg: bool = False, use_fallback: bool = True, tree: html.HtmlElement | None = None
    ) -> list[str]:
        calls.append({"collect": url, "use_fallback": use_fallback, "tree_given": tree is not None})
        return [f"{URL}a.jpg", f"{URL}b.jpg"]  # 収集できているのは、img[src] の2件だけ

    monkeypatch.setattr(cli, "fetch_tree", fake_fetch)
    monkeypatch.setattr(cli, "SurDeep_imgthread", fake_collect)
    return calls


def test_inspect_fetches_the_page_only_once_and_reuses_it_for_collection(monkeypatch: pytest.MonkeyPatch) -> None:
    """同じページを2回取得しない(サイトへの負荷を減らす)。取得済みのツリーを、収集に渡す。"""
    calls = _fake_inspect(monkeypatch)
    assert _run("inspect", URL) == cli.EXIT_OK
    assert [c for c in calls if "fetch" in c] == [{"fetch": URL}]
    assert calls[-1]["tree_given"] is True


def test_inspect_does_not_use_fallbacks_by_default(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """既定は、そのページ単体の調査。リンク先の取得もプラグインの実行もしない。"""
    calls = _fake_inspect(monkeypatch)
    _run("inspect", URL)
    assert calls[-1]["use_fallback"] is False
    assert "ページ単体のみ" in capsys.readouterr().out


def test_inspect_with_fallback_enables_linked_pages_and_plugins(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = _fake_inspect(monkeypatch)
    _run("inspect", URL, "--with-fallback")
    assert calls[-1]["use_fallback"] is True
    assert "リンク先とプラグインを含む" in capsys.readouterr().out


def test_inspect_json_tells_which_mode_was_used(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_inspect(monkeypatch)
    _run("--json", "inspect", URL)
    assert json.loads(capsys.readouterr().out)["fallback"] is False
    _run("--json", "inspect", URL, "--with-fallback")
    assert json.loads(capsys.readouterr().out)["fallback"] is True


def test_with_fallback_is_an_inspect_option_only() -> None:
    with pytest.raises(SystemExit) as excinfo:
        _run("collect", URL, "--with-fallback")
    assert excinfo.value.code == cli.EXIT_USAGE


def test_inspect_shows_missed_images_per_way_of_writing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_inspect(monkeypatch)
    assert _run("inspect", URL) == cli.EXIT_OK

    out = capsys.readouterr().out
    rows = {line.split()[0]: line.split()[-3:] for line in out.splitlines() if line.startswith(("img[", "source["))}
    assert rows["img[src]"] == ["2", "2", "0"]  # 見つかった・収集済み・未収集
    assert rows["img[data-original]"] == ["1", "0", "1"]
    assert rows["img[srcset/data-srcset]"] == ["1", "0", "1"]  # 要素ごとに最大の1つ(d-2x)
    assert f"{URL}c.jpg" in out  # 未収集の例
    assert f"{URL}d-2x.jpg" in out
    assert f"{URL}d-1x.jpg" not in out  # 最大でない候補は、取りこぼしとして数えない


def test_inspect_json_output(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_inspect(monkeypatch)
    assert _run("--json", "inspect", URL) == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    by_name = {row["name"]: row for row in payload["sources"]}
    assert payload["collected"] == 2
    assert by_name["img[data-original]"] == {
        "name": "img[data-original]",
        "found": 1,
        "collected": 0,
        "missed": [f"{URL}c.jpg"],
    }


def test_inspect_invalid_url_is_a_usage_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_inspect(monkeypatch)
    assert _run("inspect", "not-a-url") == cli.EXIT_USAGE


def test_inspect_failure_returns_exit_code_1(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def failing(url: str) -> html.HtmlElement:
        raise requests.Timeout()

    monkeypatch.setattr(cli, "fetch_tree", failing)
    assert _run("inspect", URL) == cli.EXIT_FAILED
    assert "タイムアウト" in capsys.readouterr().err


# --- 共通 ---


def test_verbose_sets_debug_level(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_collect(monkeypatch, IMAGES)
    _run("-v", "collect", URL)
    assert logging.getLogger().level == logging.DEBUG


def test_default_level_comes_from_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fake_collect(monkeypatch, IMAGES)
    config = tmp_path / "c.ini"
    config.write_text("[logging]\nlevel = WARNING\nto_file = false\n", encoding="utf-8")
    cli.main(["--config", str(config), "collect", URL])
    assert logging.getLogger().level == logging.WARNING


def test_settings_are_applied_to_http(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from scraper import http_client

    _fake_collect(monkeypatch, IMAGES)
    config = tmp_path / "c.ini"
    config.write_text("[http]\nmax_page_mb = 3\nuser_agent = custom-agent/9\n[logging]\nto_file = false\n", encoding="utf-8")
    cli.main(["--config", str(config), "collect", URL])
    assert http_client.get_config().max_page_bytes == 3 * 1024 * 1024
    assert http_client.get_config().user_agent == "custom-agent/9"


def test_output_is_utf8_when_stdout_is_not_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """パイプやリダイレクトでは、実行環境の文字コード(日本語 Windows では cp932)ではなく UTF-8 で出す。"""
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp932")
    monkeypatch.setattr("sys.stdout", stream)
    monkeypatch.setattr("sys.stderr", io.TextIOWrapper(io.BytesIO(), encoding="cp932"))
    _fake_collect(monkeypatch, IMAGES)

    _run("collect", URL)
    stream.flush()
    assert "収集: 3 件" in raw.getvalue().decode("utf-8")


def test_real_collection_path_works_end_to_end_with_fake_http(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """収集関数をフェイクにせず、通信(_get)だけをフェイクにして、CLI から収集までを通す。"""
    from scraper import http_client

    page = '<html><body><img src="x.jpg"><img data-original="y.jpg"></body></html>'
    monkeypatch.setattr(http_client, "_get", lambda url, headers=None: FakeResponse(content=page, url=url))
    assert _run("--json", "collect", URL) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["urls"] == [f"{URL}x.jpg"]  # data-original は未対応(#21)
