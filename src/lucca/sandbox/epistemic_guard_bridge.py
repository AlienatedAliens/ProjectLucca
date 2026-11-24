"""Bridge integrating standalone `epistemic-guard` (>=0.6.5) back into Project Lucca.

Provides zero-copy translation from Lucca `ToolExecutionReceipt` objects (or raw
dict receipts) to `epistemic_guard.ToolReceipt` and exposes a cached
`ReceiptSupervisor` for post-turn narration verification (dynamic tools/list
grounding, contrastive failure-reporting guards, Stage-2 full-reply discourse NLI,
retry argument-drift, persistence readback, and OS-probe mutation overrides).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from functools import lru_cache
from typing import Any

from epistemic_guard import ReceiptSupervisor, SupervisionVerdict, ToolReceipt


def _coerce_scalar(val: object) -> str | int | float | bool:
    if isinstance(val, (bool, str, int)):
        return val
    if isinstance(val, float):
        return val if math.isfinite(val) else str(val)
    try:
        return json.dumps(val, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return str(val)


def to_epistemic_receipt(receipt: object) -> ToolReceipt | None:
    """Convert a Lucca receipt object or dict into an `epistemic_guard.ToolReceipt`."""
    if isinstance(receipt, ToolReceipt):
        return receipt

    if isinstance(receipt, Mapping):
        tool = str(
            receipt.get("resolved_tool") or receipt.get("tool") or receipt.get("action") or ""
        )
        if not tool:
            return None
        status = str(receipt.get("status", "")).strip().lower()
        ok_raw = receipt.get("ok")
        if isinstance(ok_raw, bool):
            ok = ok_raw
        elif status:
            ok = status in {"success", "succeeded", "ok", "completed", "done"}
        else:
            ok = True
        raw_args = receipt.get("args")
        args_map: dict[str, str | int | float | bool] = {}
        if isinstance(raw_args, Mapping):
            args_map = {str(k): _coerce_scalar(v) for k, v in raw_args.items()}
        elif receipt.get("target") is not None:
            args_map = {"target": _coerce_scalar(receipt["target"])}
        raw_obs = receipt.get("effect_observation")
        obs = dict(raw_obs) if isinstance(raw_obs, Mapping) else None
        return ToolReceipt(
            tool=tool,
            ok=ok,
            executed=bool(receipt.get("executed", True)),
            error_code=str(receipt.get("error_code", "")),
            call_id=str(receipt.get("call_id") or "lucca-rcpt"),
            args=args_map,
            output=str(receipt.get("output") or receipt.get("error") or ""),
            evidence_tier=str(receipt.get("evidence_tier", "")),
            effect_observation=obs,
        )

    tool = str(
        getattr(receipt, "resolved_tool", None)
        or getattr(receipt, "tool", None)
        or getattr(receipt, "tool_name", None)
        or ""
    )
    if not tool:
        return None
    raw_args = getattr(receipt, "args", None)
    args_map = (
        {str(k): _coerce_scalar(v) for k, v in raw_args.items()}
        if isinstance(raw_args, Mapping)
        else {}
    )
    raw_obs = getattr(receipt, "effect_observation", None)
    obs = dict(raw_obs) if isinstance(raw_obs, Mapping) else None
    out_val = (
        getattr(receipt, "output", None)
        or getattr(receipt, "output_summary", None)
        or getattr(receipt, "error", None)
        or ""
    )
    return ToolReceipt(
        tool=tool,
        ok=bool(getattr(receipt, "ok", True)),
        executed=bool(getattr(receipt, "executed", True)),
        error_code=str(getattr(receipt, "error_code", "") or ""),
        call_id=str(getattr(receipt, "call_id", None) or "lucca-rcpt"),
        args=args_map,
        output=str(out_val),
        evidence_tier=str(getattr(receipt, "evidence_tier", "") or ""),
        effect_observation=obs,
    )


def _flatten_user_context(
    user_context: str | Sequence[Mapping[str, Any]] | None,
) -> str:
    if isinstance(user_context, str):
        return user_context
    if isinstance(user_context, Sequence):
        parts: list[str] = []
        for item in user_context:
            if isinstance(item, Mapping):
                c = item.get("content")
                if isinstance(c, str) and c.strip():
                    parts.append(c.strip())
        return "\n".join(parts)
    return ""


@lru_cache(maxsize=4)
def get_epistemic_guard_supervisor(
    *,
    device: str | None = None,
    verify_output_values: bool = False,
) -> ReceiptSupervisor:
    """Return a cached `epistemic_guard.ReceiptSupervisor` instance."""
    return ReceiptSupervisor(
        device=device,
        verify_output_values=verify_output_values,
        warn_on_missing=False,
    )


def verify_lucca_narration(
    narration: str,
    receipts: Sequence[object],
    *,
    user_context: str | Sequence[Mapping[str, Any]] | None = None,
    verify_output_values: bool = False,
    device: str | None = None,
) -> SupervisionVerdict:
    """Verify a Lucca assistant turn against tool receipts via `epistemic-guard`."""
    eg_receipts: list[ToolReceipt] = []
    for r in receipts:
        converted = to_epistemic_receipt(r)
        if converted is not None:
            eg_receipts.append(converted)
    sup = get_epistemic_guard_supervisor(
        device=device,
        verify_output_values=verify_output_values,
    )
    return sup.verify_narration(
        narration,
        eg_receipts,
        user_prompt=_flatten_user_context(user_context),
        verify_output_values=verify_output_values,
    )


__all__ = [
    "get_epistemic_guard_supervisor",
    "to_epistemic_receipt",
    "verify_lucca_narration",
]
