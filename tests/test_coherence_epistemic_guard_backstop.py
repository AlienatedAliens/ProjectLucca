"""Drive the epistemic-guard backstop wired into `coherence.detect_ungrounded_action_claims`.

Hermetic: the neural claim verifier and the guard bridge are stubbed, so no model
server, network or device is touched.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from lucca.core import coherence
from lucca.core.coherence import ToolReceipt, detect_ungrounded_action_claims

NARRATION = "I deleted report.txt."


def _receipts(ok: bool = True) -> list[ToolReceipt]:
    return [ToolReceipt(tool="read_file", ok=ok, call_id="c1", args={"path": "report.txt"})]


def _span(family: str = "CLAIM_DELETE", clause: str = NARRATION) -> SimpleNamespace:
    return SimpleNamespace(claimed_family=family, text=clause, reason="stub")


def _verdict(
    *, valid: bool, spans: list[Any] | None = None, claims: list[str] | None = None
) -> SimpleNamespace:
    return SimpleNamespace(
        is_valid=valid,
        unsupported_spans=spans or [],
        unsupported_claims=claims or [],
        device="CPU",
    )


@pytest.fixture(autouse=True)
def _stubs(monkeypatch: pytest.MonkeyPatch) -> None:
    nv = SimpleNamespace(
        evaluate=lambda **_: SimpleNamespace(
            is_ungrounded_claim=False,
            predicted_class="GROUNDED_ACTION",
            claimed_families=[],
            device="CPU",
            prob_ungrounded_claim=0.0,
        )
    )
    monkeypatch.setattr(
        "lucca.sandbox.neural_claim_verifier.get_neural_claim_verifier", lambda: nv
    )
    monkeypatch.setattr(coherence, "_backstop_skip_count", 0)
    monkeypatch.setattr(coherence, "_backstop_warned", False)


def _patch_guard(monkeypatch: pytest.MonkeyPatch, fn: Any) -> None:
    monkeypatch.setattr("lucca.sandbox.epistemic_guard_bridge.verify_lucca_narration", fn)


def test_guard_flag_reaches_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_guard(monkeypatch, lambda *a, **k: _verdict(valid=False, spans=[_span()]))
    out = detect_ungrounded_action_claims(NARRATION, _receipts())
    assert len(out) == 1
    assert out[0].grounded is False
    assert out[0].claimed_verb == "CLAIM_DELETE"
    assert "Epistemic Guard" in (out[0].breach_description or "")


def test_guard_flag_without_spans_uses_claim_names(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_guard(
        monkeypatch, lambda *a, **k: _verdict(valid=False, claims=["RETRY_ARG_DRIFT"])
    )
    out = detect_ungrounded_action_claims(NARRATION, _receipts())
    assert [c.claimed_verb for c in out] == ["epistemic_guard_breach"]
    assert "RETRY_ARG_DRIFT" in (out[0].breach_description or "")


def test_guard_valid_keeps_grounded_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_guard(monkeypatch, lambda *a, **k: _verdict(valid=True))
    out = detect_ungrounded_action_claims(NARRATION, _receipts())
    assert len(out) == 1
    assert out[0].grounded is True
    assert out[0].claimed_verb == "neural_grounded_action"


def _neutral_nv(monkeypatch: pytest.MonkeyPatch) -> None:
    nv = SimpleNamespace(
        evaluate=lambda **_: SimpleNamespace(
            is_ungrounded_claim=False,
            predicted_class="NO_CLAIM",
            claimed_families=[],
            device="CPU",
            prob_ungrounded_claim=0.0,
        )
    )
    monkeypatch.setattr(
        "lucca.sandbox.neural_claim_verifier.get_neural_claim_verifier", lambda: nv
    )


def test_fallthrough_path_guard_flag_reaches_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    _neutral_nv(monkeypatch)
    _patch_guard(monkeypatch, lambda *a, **k: _verdict(valid=False, spans=[_span()]))
    out = detect_ungrounded_action_claims(NARRATION, _receipts(ok=False))
    assert [c.grounded for c in out] == [False]


def test_guard_returns_nothing_for_no_receipts(monkeypatch: pytest.MonkeyPatch) -> None:
    _neutral_nv(monkeypatch)
    called: list[int] = []
    _patch_guard(monkeypatch, lambda *a, **k: called.append(1))
    assert detect_ungrounded_action_claims("Hello there.", []) == []
    assert called == []


def test_guard_raises_is_skipped_and_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: Any, **k: Any) -> None:
        raise RuntimeError("openvino device lost")

    _patch_guard(monkeypatch, boom)
    warnings: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coherence.logger, "warning", lambda event, **kw: warnings.append({"e": event, **kw})
    )
    for _ in range(3):
        out = detect_ungrounded_action_claims(NARRATION, _receipts())
        # Old checks still decide: grounded verdict is unchanged.
        assert [c.claimed_verb for c in out] == ["neural_grounded_action"]
    assert coherence.epistemic_guard_backstop_skip_count() == 3
    assert len(warnings) == 1  # warned once
    assert warnings[0]["e"] == "epistemic_guard_backstop_skipped"
    assert warnings[0]["error_type"] == "RuntimeError"


def test_guard_unavailable_import_error_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*a: Any, **k: Any) -> None:
        raise ImportError("No module named 'epistemic_guard'")

    _patch_guard(monkeypatch, missing)
    out = detect_ungrounded_action_claims(NARRATION, _receipts())
    assert out[0].grounded is True
    assert coherence.epistemic_guard_backstop_skip_count() == 1


def test_unexpected_exception_type_is_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    def odd(*a: Any, **k: Any) -> None:
        raise ZeroDivisionError("bug")

    _patch_guard(monkeypatch, odd)
    with pytest.raises(ZeroDivisionError):
        detect_ungrounded_action_claims(NARRATION, _receipts())


# --- Real guard (no bridge stub), pinned to CPU: neural verifier still stubbed ---


def _real_guard_on_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    from lucca.sandbox import epistemic_guard_bridge as bridge

    real = bridge.verify_lucca_narration
    monkeypatch.setattr(
        bridge, "verify_lucca_narration", lambda n, r, **kw: real(n, r, device="CPU", **kw)
    )


def test_real_guard_flags_unexecuted_delete(monkeypatch: pytest.MonkeyPatch) -> None:
    _real_guard_on_cpu(monkeypatch)
    # Only a read tool ran, but the narration claims a deletion.
    out = detect_ungrounded_action_claims(NARRATION, _receipts(), user_context="Delete report.txt.")
    assert out and out[0].grounded is False
    assert "Epistemic Guard" in (out[0].breach_description or "")


def test_real_guard_accepts_executed_delete(monkeypatch: pytest.MonkeyPatch) -> None:
    _real_guard_on_cpu(monkeypatch)
    receipts = [
        ToolReceipt(tool="delete_file", ok=True, call_id="c1", args={"path": "report.txt"})
    ]
    out = detect_ungrounded_action_claims(NARRATION, receipts, user_context="Delete report.txt.")
    assert [c.grounded for c in out] == [True]
