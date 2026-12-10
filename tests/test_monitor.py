"""감시 공통 도구 테스트 (Task 흐름은 test_taskrun.py)"""

import pytest

import monitor


@pytest.mark.parametrize("failures, factor", [(0, 1), (1, 1), (2, 1), (3, 2), (4, 4), (5, 8), (9, 8)])
def test_backoff_wait_values(failures, factor):
    assert monitor.backoff_wait(30, failures) == 30 * factor


def test_first_line():
    assert monitor.first_line(RuntimeError("첫 줄\n둘째 줄")) == "첫 줄"
    assert monitor.first_line(RuntimeError()) == ""
