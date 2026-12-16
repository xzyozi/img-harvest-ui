from app.services.viewer_state import ViewerState


def _state(*urls: str) -> ViewerState:
    state = ViewerState()
    state.load(list(urls))
    return state


def test_empty_state() -> None:
    state = ViewerState()
    assert (state.count, state.index, state.current_url) == (0, 0, None)


def test_empty_state_navigation_is_noop() -> None:
    state = ViewerState()
    state.next()
    state.prev()
    assert state.index == 0
    assert not state.jump(1)


def test_next_and_prev_wrap_around() -> None:
    state = _state("a", "b", "c")
    state.prev()
    assert state.current_url == "c"
    state.next()
    assert state.current_url == "a"
    state.next()
    assert state.current_url == "b"


def test_jump_uses_one_based_numbers() -> None:
    state = _state("a", "b", "c")
    assert state.jump(3)
    assert state.current_url == "c"
    assert state.jump(1)
    assert state.current_url == "a"


def test_jump_out_of_range_does_not_move() -> None:
    state = _state("a", "b")
    state.next()
    assert not state.jump(0)
    assert not state.jump(3)
    assert state.current_url == "b"


def test_load_resets_position_and_copies_list() -> None:
    urls = ["a", "b"]
    state = ViewerState()
    state.load(urls)
    state.next()
    urls.append("c")  # 呼び出し側のリスト変更が影響しない
    assert state.count == 2
    state.load(["x", "y", "z"])
    assert (state.index, state.current_url) == (0, "x")


def test_next_and_prev_skip_failed_images() -> None:
    state = _state("a", "b", "c", "d")
    state.jump(2)
    state.mark_failed("HTTP 404")
    state.jump(1)
    state.next()
    assert state.current_url == "c"  # b は飛ばす
    state.prev()
    assert state.current_url == "a"


def test_skip_wraps_past_failed_images_at_the_ends() -> None:
    state = _state("a", "b", "c")
    state.jump(3)
    state.mark_failed("x")
    state.jump(2)
    state.next()
    assert state.current_url == "a"  # c を飛ばして先頭へ循環


def test_navigation_stays_when_every_other_image_failed() -> None:
    state = _state("a", "b", "c")
    state.jump(2)
    state.mark_failed("x")
    state.jump(3)
    state.mark_failed("y")
    state.jump(1)
    state.next()
    state.prev()
    assert state.current_url == "a"  # 他に行き先がない


def test_all_failed_is_reported_and_navigation_does_not_move() -> None:
    state = _state("a", "b")
    assert not state.all_failed
    state.mark_failed("x")
    assert not state.all_failed
    state.next()
    state.mark_failed("y")
    assert state.all_failed
    assert state.failed_count == 2
    index = state.index
    state.next()
    state.prev()
    assert state.index == index


def test_failures_lists_url_and_reason_in_order() -> None:
    state = _state("a", "b", "c")
    state.jump(3)
    state.mark_failed("late")
    state.jump(1)
    state.mark_failed("early")
    assert state.failures() == [("a", "early"), ("c", "late")]


def test_jump_can_reach_a_failed_image() -> None:
    state = _state("a", "b")
    state.jump(2)
    state.mark_failed("x")
    state.jump(1)
    assert state.jump(2)
    assert state.current_failed


def test_load_clears_failures() -> None:
    state = _state("a", "b")
    state.mark_failed("x")
    state.load(["a", "b"])
    assert state.failed_count == 0
    assert not state.current_failed


def test_mark_failed_on_empty_state_is_noop() -> None:
    state = ViewerState()
    state.mark_failed("x")
    assert state.failed_count == 0
    assert not state.all_failed
