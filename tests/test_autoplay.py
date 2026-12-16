"""自動再生の間隔と向き(旧版 SC_Viewer v13 の操作)。"""

import pytest

from app.services.autoplay import AutoPlay, parse_interval_seconds


def test_initially_stopped() -> None:
    play = AutoPlay()
    assert not play.playing
    assert play.interval_ms is None
    assert play.describe() == ""


def test_first_start_uses_one_second() -> None:
    play = AutoPlay()
    play.start(1)
    assert play.playing
    assert play.interval_ms == 1000  # 基準 0.5 秒 + 1段階 0.5 秒
    assert play.direction == 1


def test_each_press_while_playing_slows_down_by_half_a_second() -> None:
    play = AutoPlay()
    for expected in (1000, 1500, 2000, 2500):
        play.start(1)
        assert play.interval_ms == expected


def test_reverse_playback_has_the_same_steps() -> None:
    play = AutoPlay()
    play.start(-1)
    assert (play.interval_ms, play.direction) == (1000, -1)
    play.start(-1)
    assert play.interval_ms == 1500


def test_switching_direction_restarts_from_one_second() -> None:
    play = AutoPlay()
    play.start(1)
    play.start(1)
    assert play.interval_ms == 1500
    play.start(-1)
    assert (play.interval_ms, play.direction) == (1000, -1)
    play.start(1)
    assert (play.interval_ms, play.direction) == (1000, 1)


def test_stop_discards_the_interval() -> None:
    play = AutoPlay()
    play.start(1)
    play.start(1)
    play.stop()
    assert not play.playing
    play.start(1)
    assert play.interval_ms == 1000  # 停止後は、1.0 秒から始まる


def test_stop_when_stopped_is_harmless() -> None:
    play = AutoPlay()
    play.stop()
    assert not play.playing


def test_describe_shows_direction_and_seconds() -> None:
    play = AutoPlay()
    play.start(1)
    assert play.describe() == "▶ 再生中 1.0秒"
    play.start(-1)
    play.start(-1)
    assert play.describe() == "◀ 再生中 1.5秒"


def test_invalid_direction_is_rejected() -> None:
    with pytest.raises(ValueError):
        AutoPlay().start(0)


def test_base_and_step_can_be_changed() -> None:
    play = AutoPlay(base_ms=0, step_ms=20)
    play.start(1)
    assert play.interval_ms == 20
    play.start(1)
    assert play.interval_ms == 40


# --- 間隔の直接指定 ---


def test_fixed_interval_is_used_instead_of_the_first_step() -> None:
    play = AutoPlay()
    play.set_interval_ms(2000)
    assert not play.playing  # 指定しただけでは再生しない
    play.start(1)
    assert play.interval_ms == 2000  # 1.0 秒ではなく、指定した間隔から始まる
    play.start(1)
    assert play.interval_ms == 2500  # 押すたびに遅くなる操作は、指定した間隔から数える


def test_setting_the_interval_while_playing_applies_immediately() -> None:
    play = AutoPlay()
    play.start(1)
    play.start(1)
    play.set_interval_ms(3000)
    assert play.interval_ms == 3000
    assert play.direction == 1


def test_fixed_interval_survives_stop_and_direction_change() -> None:
    play = AutoPlay()
    play.set_interval_ms(1200)
    play.start(1)
    play.start(1)
    play.stop()
    play.start(-1)
    assert (play.interval_ms, play.direction) == (1200, -1)
    play.start(1)  # 向きを変えると、指定した間隔から数え直す
    assert (play.interval_ms, play.direction) == (1200, 1)


def test_clear_interval_returns_to_the_legacy_default() -> None:
    play = AutoPlay()
    play.set_interval_ms(2000)
    play.clear_interval()
    assert play.fixed_interval_ms is None
    play.start(1)
    assert play.interval_ms == 1000


def test_clear_interval_does_not_change_the_running_interval() -> None:
    play = AutoPlay()
    play.set_interval_ms(2000)
    play.start(1)
    play.clear_interval()
    assert play.interval_ms == 2000


@pytest.mark.parametrize("value", [0, 99, 60_001, -1])
def test_out_of_range_interval_is_rejected_without_changes(value: int) -> None:
    play = AutoPlay()
    play.set_interval_ms(1500)
    with pytest.raises(ValueError, match="0.1〜60"):
        play.set_interval_ms(value)
    assert play.fixed_interval_ms == 1500


@pytest.mark.parametrize("value", [100, 60_000])
def test_interval_limits_are_inclusive(value: int) -> None:
    play = AutoPlay()
    play.set_interval_ms(value)
    assert play.fixed_interval_ms == value


@pytest.mark.parametrize(
    ("text", "expected"),
    [("1", 1000), ("1.5", 1500), (" 2 ", 2000), ("0.1", 100), ("60", 60_000), ("５", 5000), ("1.2345", 1234), ("", None), ("   ", None)],
)
def test_parse_interval_seconds(text: str, expected: int | None) -> None:
    assert parse_interval_seconds(text) == expected


@pytest.mark.parametrize("text", ["abc", "1,5", "1秒", "1 2"])
def test_parse_interval_rejects_non_numbers(text: str) -> None:
    with pytest.raises(ValueError, match="数値"):
        parse_interval_seconds(text)


@pytest.mark.parametrize("text", ["0", "0.05", "61", "-1", "1e9"])
def test_parse_interval_rejects_out_of_range_with_the_range(text: str) -> None:
    with pytest.raises(ValueError, match="0.1〜60"):
        parse_interval_seconds(text)


@pytest.mark.parametrize("text", ["nan", "inf", "-inf"])
def test_parse_interval_rejects_non_finite_numbers(text: str) -> None:
    with pytest.raises(ValueError, match="有限"):
        parse_interval_seconds(text)
