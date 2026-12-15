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
