import threading
import time

from app.services.background import BackgroundRunner


def _drain(runner: BackgroundRunner, expected: int, timeout: float = 3.0) -> int:
    executed = 0
    deadline = time.monotonic() + timeout
    while executed < expected and time.monotonic() < deadline:
        executed += runner.poll()
        time.sleep(0.01)
    return executed


def test_success_callback_runs_on_polling_thread() -> None:
    runner = BackgroundRunner()
    results: list[tuple[int, int]] = []
    worker_ids: list[int] = []

    def work() -> int:
        worker_ids.append(threading.get_ident())
        return 42

    runner.submit(work, lambda v: results.append((v, threading.get_ident())), lambda e: None)
    assert _drain(runner, 1) == 1
    runner.shutdown()

    assert results[0][0] == 42
    assert results[0][1] == threading.get_ident()  # コールバックは poll した側のスレッド
    assert worker_ids[0] != threading.get_ident()  # 処理本体はワーカー


def test_error_callback_receives_exception() -> None:
    runner = BackgroundRunner()
    errors: list[Exception] = []

    def fail() -> int:
        raise ValueError("boom")

    runner.submit(fail, lambda v: None, errors.append)
    assert _drain(runner, 1) == 1
    runner.shutdown()

    assert len(errors) == 1
    assert isinstance(errors[0], ValueError)
    assert str(errors[0]) == "boom"


def test_callbacks_are_not_run_until_poll() -> None:
    runner = BackgroundRunner()
    done = threading.Event()
    results: list[int] = []

    def work() -> int:
        done.set()
        return 1

    runner.submit(work, results.append, lambda e: None)
    assert done.wait(3.0)
    time.sleep(0.05)
    assert results == []
    assert _drain(runner, 1) == 1
    runner.shutdown()
    assert results == [1]


def test_poll_returns_zero_when_nothing_pending() -> None:
    runner = BackgroundRunner()
    assert runner.poll() == 0
    runner.shutdown()
