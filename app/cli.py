"""コマンドラインから収集・検証を行う。GUI なしで、同じ収集処理を動かせる。

    uv run python -m app.cli collect URL [URL ...] [--verify N] [--limit N] [--json]
    uv run python -m app.cli inspect URL [--json]

結果は標準出力、ログは標準エラーに出す。終了コード:
    0 成功 / 1 取得に失敗 / 2 引数が不正 / 3 収集は成功したが 0 件 / 4 --verify で読み込めない画像があった
"""

import argparse
from collections.abc import Sequence
import json
import logging
from pathlib import Path
import sys
from typing import Any

from PIL import Image

from app.logging_setup import configure_logging
from app.services.image_loader import load_image
from app.services.search import describe_error, log_failure, validate_search_url
from app.storage.settings import DEFAULT_CONFIG_PATH, DEFAULT_LOG_DIR, load_settings
from scraper import SurDeep_imgthread, img_webS_srcList
from scraper.diagnostics import inspect_tree
from scraper.http_client import configure as configure_http
from scraper.http_client import fetch_tree, safe_url
from scraper.plugins import load_plugins

logger = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_NO_IMAGES = 3
EXIT_VERIFY_FAILED = 4

SAMPLE_MISSED = 3  # inspect で、取りこぼしの例として表示する件数

EXIT_CODES_HELP = (
    "終了コード: 0 成功 / 1 取得に失敗 / 2 引数が不正 / 3 収集は成功したが 0 件 / 4 --verify で読み込めない画像があった"
)


def _common_options() -> argparse.ArgumentParser:
    """メインとサブコマンドの両方で使う共通オプション。

    `cli --json collect URL` と `cli collect URL --json` の、どちらの書き方も許す。

    既定値は SUPPRESS にする。サブコマンド側の既定値が、メイン側で指定した値を上書きしないようにするため。
    実際の既定値は main() で補う。
    """
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--config", type=Path, default=argparse.SUPPRESS, help="設定ファイル(INI)。既定: data/config.ini"
    )
    common.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=argparse.SUPPRESS,
        help="ログを DEBUG にする(標準エラーと data/logs/app.log)",
    )
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="結果を JSON で出す")
    common.add_argument(
        "--include-svg",
        action="store_true",
        default=argparse.SUPPRESS,
        help="SVG の画像も収集結果に含める(既定では除く。設定 [collect] include_svg でも指定できる)",
    )
    return common


def build_parser() -> argparse.ArgumentParser:
    common = _common_options()
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="画像URLの収集と検証を、画面なしで行う。",
        epilog=EXIT_CODES_HELP,
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    collect = sub.add_parser(
        "collect",
        help="画像URLを収集する",
        description="URL が1つなら1ページを収集する。複数なら、robots.txt を確認しながら順に取得する。",
        parents=[common],
    )
    collect.add_argument("urls", nargs="+", metavar="URL", help="http:// または https:// で始まる URL")
    collect.add_argument("--limit", type=int, metavar="N", help="表示する URL を先頭 N 件にする(件数は全体を表示)")
    collect.add_argument(
        "--verify",
        type=int,
        default=0,
        metavar="N",
        help="収集結果から等間隔に N 枚を実際に取得して、読み込めるか確認する(先頭のロゴなどに偏らないため)",
    )

    inspect = sub.add_parser(
        "inspect",
        help="ページ内の画像の書き方ごとに、収集の取りこぼしを調べる",
        description=(
            "srcset や data-original など、収集していない書き方の画像を見つける(#21)。"
            "既定では、そのページ単体だけを調べる(リンク先の取得も、プラグインの実行もしない)。"
        ),
        parents=[common],
    )
    inspect.add_argument("url", metavar="URL")
    inspect.add_argument(
        "--with-fallback",
        action="store_true",
        help="ページ内に画像がないときのリンク先の取得(robots.txt で許可されたもの。最大5ページ)と、"
        "ローカルプラグインも含めて調べる。別ページの取得が発生する",
    )
    return parser


def _emit(args: argparse.Namespace, payload: dict[str, Any], text_lines: list[str]) -> None:
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("\n".join(text_lines))


def pick_evenly(items: list[str], count: int) -> list[tuple[int, str]]:
    """items から等間隔に count 件を選ぶ。(1始まりの位置, 要素) のリストを返す。先頭と末尾を含む。

    count が 1 なら先頭だけ。count が items 以上なら、すべて。
    """
    total = len(items)
    if count <= 0 or total == 0:
        return []
    if count >= total:
        return list(enumerate(items, start=1))
    if count == 1:
        return [(1, items[0])]
    # 整数の切り捨てで位置を決める(round() は偶数丸めで、結果が分かりにくいため)。先頭は 0、末尾は total - 1 になる
    indexes = [i * (total - 1) // (count - 1) for i in range(count)]
    return [(index + 1, items[index]) for index in indexes]


def _verify(urls: list[str], count: int, referer: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for position, url in pick_evenly(urls, count):
        try:
            image = load_image(url, referer)
        except Exception as exc:
            logger.debug("verify failed: %s", safe_url(url), exc_info=True)
            results.append(
                {
                    "no": position,
                    "url": url,
                    "ok": False,
                    "error": type(exc).__name__,
                    "message": describe_error(exc),
                }
            )
        else:
            results.append({"no": position, **_image_result(url, image)})
    return results


def _image_result(url: str, image: Image.Image) -> dict[str, Any]:
    return {"url": url, "ok": True, "width": image.width, "height": image.height, "format": image.format}


def cmd_collect(args: argparse.Namespace) -> int:
    urls: list[str] = []
    for raw in args.urls:
        checked = validate_search_url(raw)
        if checked is None:
            print(f"error: http:// または https:// で始まる URL を指定してください: {raw}", file=sys.stderr)
            return EXIT_USAGE
        urls.append(checked)
    if args.limit is not None and args.limit < 0:
        print("error: --limit には 0 以上を指定してください", file=sys.stderr)
        return EXIT_USAGE
    if args.verify < 0:
        print("error: --verify には 0 以上を指定してください", file=sys.stderr)
        return EXIT_USAGE

    try:
        collected = (
            SurDeep_imgthread(urls[0], include_svg=args.include_svg)
            if len(urls) == 1
            else img_webS_srcList(urls, include_svg=args.include_svg)
        )
    except Exception as exc:
        log_failure("collect", exc)
        print(f"error: {describe_error(exc)}", file=sys.stderr)
        return EXIT_FAILED

    shown = collected if args.limit is None else collected[: args.limit]
    verified = _verify(collected, args.verify, referer=urls[0]) if args.verify else []

    payload: dict[str, Any] = {"sources": urls, "count": len(collected), "urls": shown, "verify": verified}
    lines = [f"収集: {len(collected)} 件 ({', '.join(safe_url(u) for u in urls)})"]
    lines += [f"{index:4d}  {url}" for index, url in enumerate(shown, start=1)]
    if len(shown) < len(collected):
        lines.append(f"      ... 他 {len(collected) - len(shown)} 件")
    if verified:
        lines.append(f"検証: 全 {len(collected)} 件から等間隔に {len(verified)} 枚を取得")
        for item in verified:
            where = f"[{item['no']:>4}]"
            if item["ok"]:
                lines.append(
                    f"  OK    {where} {item['width']}x{item['height']} {item['format']}  {safe_url(item['url'])}"
                )
            else:
                lines.append(f"  FAIL  {where} {item['error']}: {item['message']}  {safe_url(item['url'])}")
    _emit(args, payload, lines)

    if not collected:
        return EXIT_NO_IMAGES
    return EXIT_VERIFY_FAILED if any(not item["ok"] for item in verified) else EXIT_OK


def cmd_inspect(args: argparse.Namespace) -> int:
    url = validate_search_url(args.url)
    if url is None:
        print(f"error: http:// または https:// で始まる URL を指定してください: {args.url}", file=sys.stderr)
        return EXIT_USAGE

    try:
        # ページは1回だけ取得し、収集にも再利用する(同じページを2回取得しない)
        tree = fetch_tree(url)
        collected = set(
            SurDeep_imgthread(url, include_svg=args.include_svg, use_fallback=args.with_fallback, tree=tree)
        )
    except Exception as exc:
        log_failure("inspect", exc)
        print(f"error: {describe_error(exc)}", file=sys.stderr)
        return EXIT_FAILED

    reports = inspect_tree(url, tree, include_svg=args.include_svg)
    rows: list[dict[str, Any]] = []
    mode = "リンク先とプラグインを含む" if args.with_fallback else "ページ単体のみ"
    lines = [f"調査: {safe_url(url)}  収集できた画像URL: {len(collected)} 件  [{mode}]", ""]
    lines.append(f"{'書き方':<44} {'見つかった':>6} {'収集済み':>6} {'未収集':>6}")
    for report in reports:
        missed = report.missed(collected)
        rows.append(
            {
                "name": report.name,
                "found": len(report.urls),
                "collected": len(report.urls) - len(missed),
                "missed": missed,
            }
        )
        lines.append(f"{report.name:<44} {len(report.urls):>6} {len(report.urls) - len(missed):>6} {len(missed):>6}")
    for row in rows:
        if row["missed"]:
            lines.append("")
            lines.append(f"未収集の例 [{row['name']}]")
            lines += [f"  {safe_url(item)}" for item in row["missed"][:SAMPLE_MISSED]]
    _emit(
        args,
        {"source": url, "collected": len(collected), "fallback": args.with_fallback, "sources": rows},
        lines,
    )
    return EXIT_OK


def _use_utf8_when_piped() -> None:
    """標準出力が端末でないとき(パイプやリダイレクト)は UTF-8 に固定する。端末では Python が自動で正しく表示する。"""
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty() and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    _use_utf8_when_piped()
    args = build_parser().parse_args(argv)
    # 共通オプションの既定値(SUPPRESS にしているため、指定がなければ属性自体がない)
    args.config = getattr(args, "config", DEFAULT_CONFIG_PATH)
    args.verbose = getattr(args, "verbose", False)
    args.json = getattr(args, "json", False)

    settings = load_settings(args.config)
    args.include_svg = getattr(args, "include_svg", False) or settings.include_svg
    configure_logging(
        "DEBUG" if args.verbose else settings.log_level, DEFAULT_LOG_DIR if settings.log_to_file else None
    )
    configure_http(settings.http_config())
    load_plugins()

    handlers = {"collect": cmd_collect, "inspect": cmd_inspect}
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
