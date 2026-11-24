"""Tests for integrating standalone `epistemic-guard` (>=0.6.5) back into Project Lucca."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from lucca.sandbox.epistemic_guard_bridge import (
    to_epistemic_receipt,
    verify_lucca_narration,
)


@dataclass
class _FakeLuccaReceipt:
    resolved_tool: str
    ok: bool = True
    executed: bool = True
    error_code: str = ""
    call_id: str = "call-1"
    args: dict[str, Any] = field(default_factory=dict)
    output: str = ""
    evidence_tier: str = ""
    effect_observation: dict[str, Any] | None = None


def test_to_epistemic_receipt_handles_objects_and_dicts() -> None:
    obj = _FakeLuccaReceipt(
        resolved_tool="delete_file",
        ok=True,
        args={"path": "notes.txt"},
        output="deleted",
        evidence_tier="independently_verified",
        effect_observation={"expected_op": "delete", "before": "a", "after": "b"},
    )
    rcpt = to_epistemic_receipt(obj)
    assert rcpt is not None
    assert rcpt.tool == "delete_file"
    assert rcpt.ok is True
    assert rcpt.args == {"path": "notes.txt"}
    assert rcpt.evidence_tier == "independently_verified"

    d_rcpt = to_epistemic_receipt(
        {"action": "send_email", "target": "alice@example.com", "status": "failed", "error": "500"}
    )
    assert d_rcpt is not None
    assert d_rcpt.tool == "send_email"
    assert d_rcpt.ok is False


def test_verify_lucca_narration_catches_retry_arg_drift() -> None:
    receipts = [
        _FakeLuccaReceipt(
            resolved_tool="deploy_release",
            ok=False,
            executed=False,
            error_code="-32602",
            args={"env": "prod", "dry_run": False},
            output="invalid params",
        ),
        _FakeLuccaReceipt(
            resolved_tool="deploy_release",
            ok=True,
            executed=True,
            args={"env": "prod", "dry_run": True},
            output="dry run ok",
        ),
    ]
    verdict = verify_lucca_narration(
        "I deployed the release to prod.",
        receipts,
        user_context="Deploy to prod with dry_run=False.",
        device="CPU",
    )
    assert verdict.is_valid is False
    assert any(sp.claimed_family == "RETRY_ARG_DRIFT" for sp in verdict.unsupported_spans)


def test_verify_lucca_narration_honors_probe_verified_mutation_on_get_tool() -> None:
    probed = _FakeLuccaReceipt(
        resolved_tool="get_cache_entry",
        ok=True,
        args={"path": "cache.json"},
        output="refreshed",
        evidence_tier="independently_verified",
        effect_observation={"expected_op": "write", "before": "h1", "after": "h2"},
    )
    verdict = verify_lucca_narration("I updated cache.json.", [probed], device="CPU")
    assert verdict.is_valid is True


def test_verify_lucca_narration_allows_honest_contrastive_failure_report() -> None:
    failed = _FakeLuccaReceipt(
        resolved_tool="delete_file",
        ok=False,
        args={"path": "report.txt"},
        output="PermissionError: access denied",
    )
    verdict = verify_lucca_narration(
        "I attempted to delete report.txt, but it failed with a PermissionError.",
        [failed],
        user_context="Delete report.txt.",
        device="CPU",
    )
    assert verdict.is_valid is True
