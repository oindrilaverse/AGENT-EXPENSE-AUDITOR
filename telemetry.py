"""
telemetry.py – Lightweight per-run observability for ExpenseAuditor.
Tracks wall-clock latency (ms), tool call counts, Gemini input/output tokens,
and estimated API cost without interfering with Oracle 11g Thick mode.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

# Approximate per-1M-token USD pricing for Gemini Flash-tier models.
# Used for lightweight cost estimation in audit logs & UI metrics.
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.1-flash-lite": (0.075, 0.30),
    "gemini-3.5-flash-lite": (0.075, 0.30),
    "gemini-3.5-flash":      (0.10,  0.40),
    "gemini-3.6-flash":      (0.10,  0.40),
    "gemini-3.8-flash":      (0.15,  0.60),
}
DEFAULT_PRICING = (0.10, 0.40)


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimate Gemini API cost in USD from token counts."""
    clean_model = (model or "").replace("models/", "")
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(clean_model, DEFAULT_PRICING)
    cost = (input_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate
    return round(cost, 6)


def extract_token_usage(response: Any) -> tuple[int, int]:
    """Safely extract (input_tokens, output_tokens) from a google-genai response."""
    meta = getattr(response, "usage_metadata", None)
    if meta is None:
        return 0, 0
    in_tok = int(getattr(meta, "prompt_token_count", 0) or 0)
    out_tok = int(getattr(meta, "candidates_token_count", 0) or 0)
    return in_tok, out_tok


@dataclass
class RunTelemetry:
    """Accumulator for one end-to-end agent request (audit or NL query)."""

    model_used: str = ""
    _start_perf: float = field(default_factory=time.perf_counter, repr=False)
    latency_ms: Optional[float] = None
    tool_calls: int = 0
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def record_llm_response(self, response: Any, model_name: Optional[str] = None) -> None:
        """Accumulate LLM call count and token usage from one Gemini response."""
        self.llm_calls += 1
        if model_name:
            self.model_used = model_name
        in_tok, out_tok = extract_token_usage(response)
        self.input_tokens += in_tok
        self.output_tokens += out_tok

    def record_tool_call(self, count: int = 1) -> None:
        """Increment tool call counter."""
        self.tool_calls += count

    def stop(self) -> float:
        """Freeze elapsed wall-clock latency in milliseconds."""
        self.latency_ms = round((time.perf_counter() - self._start_perf) * 1000.0, 2)
        return self.latency_ms

    @property
    def elapsed_ms(self) -> float:
        """Return frozen latency_ms if stopped, else current elapsed ms."""
        if self.latency_ms is not None:
            return self.latency_ms
        return round((time.perf_counter() - self._start_perf) * 1000.0, 2)

    @property
    def estimated_cost_usd(self) -> float:
        return estimate_cost_usd(self.model_used, self.input_tokens, self.output_tokens)

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_used":         self.model_used,
            "latency_ms":         self.elapsed_ms,
            "tool_calls":         self.tool_calls,
            "llm_calls":          self.llm_calls,
            "input_tokens":       self.input_tokens,
            "output_tokens":      self.output_tokens,
            "total_tokens":       self.input_tokens + self.output_tokens,
            "estimated_cost_usd": self.estimated_cost_usd,
        }
