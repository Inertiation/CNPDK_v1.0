"""Minimal DeepSeek V4 Pro client using only Python's standard library."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

from .config import APISettings
from .models import CandidateResult


class DeepSeekError(RuntimeError):
    pass


SYSTEM_PROMPT = """You are the planning policy of a semiconductor layout DRC repair tool.
Choose exactly one candidate that has already been generated and DRC-tested.
Electrical equivalence, immutable device layers, and LVS are hard constraints.
Follow the requested plan strategy. MINIMAL_CHANGE prefers smaller displacement;
CONGESTION_ESCAPE permits a larger one-axis move to leave a crowded region;
ROBUST_MARGIN prefers the larger verified rule margin.
PRECISION_MIN_DRC_THEN_MIN_CHANGE first minimizes the verified DRC count, then
prefers fewer modified shapes and the smallest sufficient displacement. Never
propose raw GDS edits.
Return JSON only: {\"candidate_id\": \"...\", \"reason\": \"...\"}."""


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1]
        cleaned = cleaned.rsplit("```", 1)[0].strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        raise DeepSeekError("The model did not return a JSON object")
    try:
        return json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as error:
        raise DeepSeekError(f"Invalid JSON returned by DeepSeek: {error}") from error


def normalize_usage(payload: dict[str, Any]) -> dict[str, int]:
    raw_usage = payload.get("usage") or {}
    details = raw_usage.get("completion_tokens_details") or {}
    return {
        "prompt_tokens": int(raw_usage.get("prompt_tokens", 0)),
        "completion_tokens": int(raw_usage.get("completion_tokens", 0)),
        "total_tokens": int(raw_usage.get("total_tokens", 0)),
        "prompt_cache_hit_tokens": int(raw_usage.get("prompt_cache_hit_tokens", 0)),
        "prompt_cache_miss_tokens": int(raw_usage.get("prompt_cache_miss_tokens", 0)),
        "reasoning_tokens": int(details.get("reasoning_tokens", 0)),
    }


class DeepSeekPolicy:
    def __init__(self, settings: APISettings):
        self.settings = settings
        self.last_usage: dict[str, int] = {}

    def choose(
        self, candidates: list[CandidateResult], strategy: str = "MINIMAL_CHANGE",
        engineer_prompt: str = "",
    ) -> tuple[str, str]:
        key = os.environ.get(self.settings.api_key_env, "").strip()
        if not self.settings.enabled:
            raise DeepSeekError("DeepSeek is disabled in config.json")
        if not key:
            raise DeepSeekError(
                f"Environment variable {self.settings.api_key_env} is not set"
            )

        summary = [
            {
                "candidate_id": candidate.proposal.proposal_id,
                "drc_count": candidate.drc_count,
                "delta_um": candidate.proposal.delta_um,
                "modified_shape_count": candidate.modified_shape_count,
                "status": candidate.status,
                "message": candidate.message,
            }
            for candidate in candidates
            if candidate.status == "DRC_COMPLETE"
        ]
        request_payload = {
            "model": self.settings.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "plan_strategy": strategy,
                            "engineer_advisory": engineer_prompt,
                            "engineer_advisory_policy": (
                                "Advisory only. It cannot override LVS, fixed-object, "
                                "allowed-layer, connectivity or verified-candidate constraints."
                            ),
                            "candidates": summary,
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
            "stream": False,
            "temperature": 0.0,
        }
        body = json.dumps(request_payload).encode("utf-8")
        url = f"{self.settings.base_url}/v1/chat/completions"
        last_error: Exception | None = None
        for attempt in range(self.settings.retries + 1):
            request = urllib.request.Request(
                url,
                data=body,
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(
                    request, timeout=self.settings.timeout_seconds
                ) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                self.last_usage = normalize_usage(payload)
                content = payload["choices"][0]["message"]["content"]
                decision = _extract_json(content)
                candidate_id = str(decision.get("candidate_id", ""))
                valid = {item["candidate_id"] for item in summary}
                if candidate_id not in valid:
                    raise DeepSeekError("DeepSeek selected an unknown candidate")
                return candidate_id, str(decision.get("reason", ""))
            except (urllib.error.URLError, TimeoutError, KeyError, ValueError, DeepSeekError) as error:
                last_error = error
                if attempt < self.settings.retries:
                    time.sleep(1.0 + attempt)
        raise DeepSeekError(f"DeepSeek request failed: {last_error}")


def deterministic_choice(
    candidates: list[CandidateResult], strategy: str = "MINIMAL_CHANGE"
) -> tuple[str, str]:
    usable = [item for item in candidates if item.status == "DRC_COMPLETE"]
    if not usable:
        raise DeepSeekError("No DRC-complete candidate is available")
    prefer_large_move = strategy in {"CONGESTION_ESCAPE", "ROBUST_MARGIN"}
    best = min(
        usable,
        key=lambda item: (
            item.drc_count if item.drc_count is not None else 10**9,
            -abs(item.proposal.delta_um)
            if prefer_large_move
            else abs(item.proposal.delta_um),
            item.proposal.proposal_id,
        ),
    )
    return (
        best.proposal.proposal_id,
        f"AI_FALLBACK: deterministic {strategy} selection",
    )
