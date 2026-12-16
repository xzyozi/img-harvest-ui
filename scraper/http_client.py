"""HTTP 取得とHTMLパース。GUI に依存しない。

- 通信設定は HttpConfig で与える(configure)。何も設定しなくても既定値で動く
- スレッドごとに requests.Session を持つ(Session のスレッド安全性は保証されないため)
- ページ取得は、タイムアウト・応答サイズの上限・Content-Type を確認する
- robots.txt は RFC 9309 に従う(4xx は全許可、5xx と接続不能は全拒否)。結果は TTL 付きでキャッシュする
- 取得結果を利用できない場合は FetchError の子クラスを送出する(通信自体の失敗は requests の例外)
"""

from dataclasses import dataclass
import logging
import threading
import time
from urllib.parse import urlparse, urlunparse
from urllib.robotparser import RobotFileParser

from lxml import etree, html
import requests

logger = logging.getLogger(__name__)

# robots.txt の User-agent 照合に使う製品名。User-Agent ヘッダーの全文とは別に持つ
# (RobotFileParser は "/" より前の部分で照合するため、"Mozilla/5.0 ..." のままだと "mozilla" になる)
PRODUCT_TOKEN = "img-harvest-ui"
DEFAULT_USER_AGENT = f"Mozilla/5.0 (compatible; {PRODUCT_TOKEN}/0.1; +https://github.com/xzyozi/img-harvest-ui)"

_MB = 1024 * 1024


@dataclass(frozen=True)
class HttpConfig:
    """通信の設定。既定値は INI の既定値(app.storage.settings)と一致させる。"""

    user_agent: str = DEFAULT_USER_AGENT
    connect_timeout: float = 10.0  # 秒
    read_timeout: float = 30.0  # 秒(応答のデータが届かない時間の上限)
    max_page_bytes: int = 10 * _MB  # ページ(HTML)の応答サイズの上限
    max_image_bytes: int = 30 * _MB  # 画像の応答サイズの上限
    page_interval_sec: float = 1.0  # 複数ページを連続取得するときの待機秒数
    send_referer: bool = True  # 画像取得時に、収集元ページを Referer に付ける


class FetchError(Exception):
    """通信は成功したが、応答を利用できない。"""


class ResponseTooLargeError(FetchError):
    """応答が、設定した上限サイズを超えた。"""


class UnexpectedContentTypeError(FetchError):
    """HTML を期待したが、別の種類の応答だった。"""


class EmptyResponseError(FetchError):
    """応答の本文が空、または HTML として解釈できない。"""


class DisallowedByRobotsError(FetchError):
    """robots.txt により取得が許可されていない。"""


class NotAnImageError(FetchError):
    """画像を期待したが、画像ではない応答(HTML のページなど)だった。"""


_config = HttpConfig()
_config_lock = threading.Lock()
_local = threading.local()


def configure(config: HttpConfig) -> None:
    """通信設定を差し替える。以降の取得から有効になる。"""
    global _config
    with _config_lock:
        _config = config
    logger.info(
        "http configured: timeout=(%s, %s)s page_max=%dMB image_max=%dMB interval=%ss referer=%s ua=%s",
        config.connect_timeout,
        config.read_timeout,
        config.max_page_bytes // _MB,
        config.max_image_bytes // _MB,
        config.page_interval_sec,
        config.send_referer,
        config.user_agent,
    )


def get_config() -> HttpConfig:
    return _config


def safe_url(url: str) -> str:
    """ログ用に、クエリとフラグメントを除いた URL を返す(署名付き URL のトークンなどを残さないため)。"""
    parts = urlparse(url)
    shown = urlunparse(parts._replace(query="", fragment=""))
    return f"{shown}?..." if parts.query else shown


def _session() -> requests.Session:
    session: requests.Session | None = getattr(_local, "session", None)
    if session is None:
        session = requests.Session()
        _local.session = session
    return session


def _get(url: str, headers: dict[str, str] | None = None) -> requests.Response:
    """GET する。本文は読まない(stream)。User-Agent とタイムアウトは設定から決める。"""
    config = get_config()
    merged = {"User-Agent": config.user_agent, **(headers or {})}
    # verify は既定(True)のまま。証明書の検証を無効にする経路は作らない。
    # 社内ゲートウェイなどで別の証明書が必要な場合は、requests が標準で読む環境変数 REQUESTS_CA_BUNDLE を使う。
    return _session().get(url, headers=merged, timeout=(config.connect_timeout, config.read_timeout), stream=True)


def _read_body(response: requests.Response, max_bytes: int, *, truncate: bool = False) -> bytes:
    """本文を読む。max_bytes を超えたら ResponseTooLargeError(truncate=True のときは超えた分を捨てる)。"""
    declared = response.headers.get("Content-Length", "")
    if not truncate and declared.isdigit() and int(declared) > max_bytes:
        raise ResponseTooLargeError(f"応答が大きすぎます({int(declared) // 1024}KB。上限 {max_bytes // 1024}KB)")

    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_content(chunk_size=64 * 1024):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            if truncate:
                chunks.append(chunk[: len(chunk) - (total - max_bytes)])
                break
            raise ResponseTooLargeError(f"応答が上限({max_bytes // 1024}KB)を超えました")
        chunks.append(chunk)
    return b"".join(chunks)


def _check_html_content_type(response: requests.Response) -> None:
    content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    # 未指定は許可する。text/* と *xml は HTML として扱う(誤った指定をするサイトがあるため、text/plain も通す)
    if content_type and not (content_type.startswith("text/") or content_type.endswith("xml")):
        raise UnexpectedContentTypeError(f"HTMLではない応答です(Content-Type: {content_type})")


# 画像として取得したとき、「画像ではない」と分かる Content-Type。
# 許可する種類の一覧(image/* など)ではなく、拒否する種類の一覧にしている。
# Content-Type を誤って付けるサーバー(application/binary など)の正しい画像まで拒否しないため。
_NOT_IMAGE_PREFIXES = ("text/", "video/", "audio/")
_NOT_IMAGE_TYPES = frozenset(
    {"application/json", "application/xml", "application/xhtml+xml", "application/pdf", "application/zip"}
)


def _check_image_content_type(response: requests.Response) -> None:
    """画像を期待した応答が、HTML や文書など、明らかに画像でないとき NotAnImageError を送出する。

    本文を読む前に確認する。HTML のページなどを、サイズ上限まで読み込まずに済む。
    image/*(image/svg+xml を含む)、application/octet-stream、未指定は、画像として扱う(判定は Pillow に任せる)。
    """
    content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    if content_type.startswith(_NOT_IMAGE_PREFIXES) or content_type in _NOT_IMAGE_TYPES:
        raise NotAnImageError(f"画像ではない応答です(Content-Type: {content_type})")


def fetch_tree(url: str) -> html.HtmlElement:
    """url を取得し、lxml の要素ツリーを返す。

    - 4xx/5xx は HTTPError、応答の問題は FetchError の子クラスを送出する
    - 返す tree の base_url には、リダイレクト後の URL(response.url)を設定する。相対 URL はこの URL を基準に解決する
    """
    config = get_config()
    started = time.perf_counter()
    response = _get(url)
    try:
        response.raise_for_status()
        _check_html_content_type(response)
        body = _read_body(response, config.max_page_bytes)
        final_url = response.url
    finally:
        response.close()

    if not body.removeprefix(b"\xef\xbb\xbf").strip():  # BOM だけの応答も空として扱う
        raise EmptyResponseError("応答の本文が空です")
    try:
        tree = html.fromstring(body, base_url=final_url)
    except etree.ParserError as exc:
        raise EmptyResponseError("応答をHTMLとして解釈できません") from exc

    logger.debug(
        "fetch_tree ok: %s status=%s bytes=%d %.0fms%s",
        safe_url(url),
        response.status_code,
        len(body),
        (time.perf_counter() - started) * 1000,
        f" redirected_to={safe_url(final_url)}" if final_url != url else "",
    )
    return tree


def fetch_bytes(url: str, referer: str | None = None) -> bytes:
    """url の本文をバイト列で返す(画像取得用)。4xx/5xx は HTTPError、サイズ超過は ResponseTooLargeError。

    referer が指定され、設定で許可されている場合は、Referer ヘッダーに付ける(ホットリンク対策のサイト向け)。
    """
    config = get_config()
    headers = {"Referer": referer} if referer and config.send_referer else None
    started = time.perf_counter()
    response = _get(url, headers)
    try:
        response.raise_for_status()
        _check_image_content_type(response)
        body = _read_body(response, config.max_image_bytes)
    finally:
        response.close()

    logger.debug(
        "fetch_bytes ok: %s status=%s bytes=%d %.0fms referer=%s",
        safe_url(url),
        response.status_code,
        len(body),
        (time.perf_counter() - started) * 1000,
        "yes" if headers else "no",
    )
    return body


# --- robots.txt -----------------------------------------------------------------------------------------

_ROBOTS_MAX_BYTES = 512 * 1024  # RFC 9309: 少なくとも 500KiB まで解釈する
_ROBOTS_TTL_SEC = 3600.0
_ROBOTS_FAILURE_TTL_SEC = 300.0  # 取得に失敗した結果は、短い期間だけ保持して再試行する
_ROBOTS_MAX_ENTRIES = 256


@dataclass
class _RobotsEntry:
    parser: RobotFileParser
    expires_at: float


_robots_cache: dict[str, _RobotsEntry] = {}
_robots_lock = threading.Lock()


def _disallow_all() -> RobotFileParser:
    parser = RobotFileParser()
    parser.parse(["User-agent: *", "Disallow: /"])
    return parser


def _allow_all() -> RobotFileParser:
    parser = RobotFileParser()
    parser.parse([])
    return parser


def _fetch_robots(origin: str) -> tuple[RobotFileParser, float]:
    """origin の robots.txt を取得して解釈する。(パーサー, 保持する秒数) を返す。"""
    robots_url = f"{origin}/robots.txt"
    try:
        response = _get(robots_url)
        try:
            status = response.status_code
            if status >= 500:
                logger.warning("robots.txt がサーバーエラー(HTTP %s)のため、全体を拒否として扱う: %s", status, origin)
                return _disallow_all(), _ROBOTS_FAILURE_TTL_SEC
            if status >= 400:
                logger.debug("robots.txt なし(HTTP %s)のため、全体を許可として扱う: %s", status, origin)
                return _allow_all(), _ROBOTS_TTL_SEC
            body = _read_body(response, _ROBOTS_MAX_BYTES, truncate=True)
        finally:
            response.close()
    except requests.RequestException as exc:
        logger.warning("robots.txt を取得できないため、全体を拒否として扱う: %s (%s)", origin, type(exc).__name__)
        return _disallow_all(), _ROBOTS_FAILURE_TTL_SEC

    parser = RobotFileParser()
    parser.parse(body.decode("utf-8", errors="replace").splitlines())
    logger.debug("robots.txt を取得した: %s (%d バイト)", origin, len(body))
    return parser, _ROBOTS_TTL_SEC


def _robots_for(url: str) -> RobotFileParser:
    parts = urlparse(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    now = time.monotonic()
    with _robots_lock:
        entry = _robots_cache.get(origin)
        if entry is not None and now < entry.expires_at:
            return entry.parser

    parser, ttl = _fetch_robots(origin)
    with _robots_lock:
        if len(_robots_cache) >= _ROBOTS_MAX_ENTRIES:
            _robots_cache.pop(next(iter(_robots_cache)))  # 最も古く登録されたものを捨てる
        _robots_cache[origin] = _RobotsEntry(parser, time.monotonic() + ttl)
    return parser


def is_allowed_by_robots(url: str) -> bool:
    """robots.txt で url の取得が許可されているか。取得できない場合の扱いは RFC 9309 に従う。"""
    allowed = _robots_for(url).can_fetch(PRODUCT_TOKEN, url)
    if not allowed:
        logger.info("robots.txt により許可されていない: %s", safe_url(url))
    return allowed


def crawl_delay_for(url: str) -> float | None:
    """robots.txt の Crawl-delay(秒)。指定がなければ None。"""
    delay = _robots_for(url).crawl_delay(PRODUCT_TOKEN)
    if delay is None:
        return None
    try:
        return float(delay)
    except (TypeError, ValueError):
        return None


# --- 礼儀正しい取得(robots.txt の確認と、ホストごとの待機) --------------------------------------------------

_HOST_THROTTLE_MAX_ENTRIES = 256
_host_next_allowed: dict[str, float] = {}  # ホスト -> 次に取得してよい時刻(time.monotonic)
_throttle_lock = threading.Lock()


def _wait_for_host(url: str) -> float:
    """同じホストへの連続した取得の間隔を、max(設定の間隔, Crawl-delay) だけ空ける。待った秒数を返す。

    - 前回の取得からすでに十分な時間がたっていれば、待たない。別のホストは待たない。
    - 複数のスレッドから呼ばれても、取得できる時刻を先に確保するため、同時に取得しない。
    """
    host = urlparse(url).netloc
    interval = max(get_config().page_interval_sec, crawl_delay_for(url) or 0.0)
    with _throttle_lock:
        now = time.monotonic()
        wait = max(0.0, _host_next_allowed.get(host, now) - now)
        if len(_host_next_allowed) >= _HOST_THROTTLE_MAX_ENTRIES and host not in _host_next_allowed:
            _host_next_allowed.pop(next(iter(_host_next_allowed)))  # 最も古く登録されたものを捨てる
        _host_next_allowed[host] = now + wait + interval
    if wait > 0:
        logger.debug("waiting %.1fs before fetching from %s", wait, host)
        time.sleep(wait)
    return wait


def fetch_tree_politely(url: str) -> html.HtmlElement:
    """robots.txt で許可されたページだけを、同じホストへの取得間隔を守って取得する。

    プラグインなど、利用者が追加のページを取得するときのための関数。
    - robots.txt で許可されていなければ、取得せず DisallowedByRobotsError を送出する
    - 同じホストへの連続した取得は、max(設定の間隔, Crawl-delay) だけ空ける
    - 応答のサイズ上限や Content-Type の確認は、fetch_tree と同じ
    """
    if not is_allowed_by_robots(url):
        raise DisallowedByRobotsError(f"robots.txt により取得が許可されていません: {safe_url(url)}")
    _wait_for_host(url)
    return fetch_tree(url)
