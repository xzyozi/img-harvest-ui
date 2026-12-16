"""自動再生の間隔と向き(旧版 SC_Viewer v13 の操作)。"""

import pytest

from app.services.autoplay import AutoPlay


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
