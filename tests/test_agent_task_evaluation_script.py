import pytest

from scripts.evaluate_agent_tasks import (
    PAID_EVALUATION_ENV,
    _require_paid_evaluation_confirmation,
    build_parser,
)


@pytest.mark.parametrize(
    ("environment_enabled", "confirmed", "key_present", "message"),
    [
        (False, False, False, f"{PAID_EVALUATION_ENV}=1"),
        (True, False, True, "--confirm-paid-model"),
        (True, True, False, "OPENAI_API_KEY"),
    ],
)
def test_paid_agent_task_evaluation_requires_three_confirmations(
    monkeypatch,
    capsys,
    environment_enabled: bool,
    confirmed: bool,
    key_present: bool,
    message: str,
) -> None:
    if environment_enabled:
        monkeypatch.setenv(PAID_EVALUATION_ENV, "1")
    else:
        monkeypatch.delenv(PAID_EVALUATION_ENV, raising=False)
    if key_present:
        monkeypatch.setenv("OPENAI_API_KEY", "test-only-placeholder")
    else:
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    parser = build_parser()
    args = parser.parse_args(
        ["--confirm-paid-model"] if confirmed else []
    )

    with pytest.raises(SystemExit):
        _require_paid_evaluation_confirmation(parser, args)

    assert message in capsys.readouterr().err


def test_paid_agent_task_evaluation_accepts_all_confirmations(
    monkeypatch,
) -> None:
    monkeypatch.setenv(PAID_EVALUATION_ENV, "1")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-placeholder")
    parser = build_parser()
    args = parser.parse_args(["--confirm-paid-model"])

    _require_paid_evaluation_confirmation(parser, args)
