import pytest

from snagline.buffer import BoundedEventBuffer


def test_buffer_capacity_eviction():
    buf = BoundedEventBuffer(capacity=2)
    assert not buf.push("a")
    assert not buf.push("b")
    assert buf.push("c")
    assert buf.items == ["b", "c"]


def test_buffer_rejects_invalid_capacity():
    for invalid_capacity in [True, False, 1.5, 0, -1]:
        with pytest.raises(
            ValueError, match="capacity must be a positive integer"
        ):
            BoundedEventBuffer(capacity=invalid_capacity)  # type: ignore[arg-type]
