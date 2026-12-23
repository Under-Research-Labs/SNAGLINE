import pytest

from snagline.events import StepEvent


def _event(**kwargs):
    return StepEvent("s", "e", 1.0, "tool_call", "sig", **kwargs)


@pytest.mark.parametrize("field", ["tool_name", "error_type", "intent"])
@pytest.mark.parametrize("value", [123, "", "   ", ["a"], {"a": 1}])
def test_step_event_rejects_invalid_optional_string_fields(field, value):
    with pytest.raises(ValueError, match=field):
        _event(**{field: value})


@pytest.mark.parametrize("field", ["tool_name", "error_type", "intent"])
def test_step_event_accepts_none_and_non_blank_strings(field):
    assert getattr(_event(**{field: None}), field) is None
    assert getattr(_event(**{field: "Read"}), field) == "Read"
