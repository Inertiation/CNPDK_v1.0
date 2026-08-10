from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import Config
from .runtime_control import emit_progress


STRATEGIES = (
    {
        "id": "AREA", "title": "面积利用率优先",
        "objective": "压缩器件包围盒与空白区，同时保留最低合法布线通道",
        "spacing": 0.80, "gap": 5.00, "margin": 1.50, "side": "RIGHT", "channel": 0.75,
    },
    {
        "id": "WIRELENGTH", "title": "连通性与线长优先",
        "objective": "按网络亲和度聚类器件，降低估算总线长、绕行率和支路数量",
        "spacing": 1.00, "gap": 5.50, "margin": 1.80, "side": "LEFT", "channel": 0.95,
    },
    {
        "id": "ROUTABILITY", "title": "可布通率与拥塞优先",
        "objective": "为高扇出网络和无源器件预留通道，降低金属拥塞与交叉",
        "spacing": 1.20, "gap": 6.50, "margin": 2.20, "side": "RIGHT", "channel": 1.20,
    },
    {
        "id": "ANALOG", "title": "模拟关系与电源优先",
        "objective": "按器件类型、Bulk和Gate网络分组，兼顾匹配关系、电源回路与对称性",
        "spacing": 1.10, "gap": 6.00, "margin": 2.00, "side": "LEFT", "channel": 1.05,
    },
    {
        "id": "SIGNOFF", "title": "签核裕量与可靠性优先",
        "objective": "增加器件、通道和边界裕量，优先降低DRC风险并提高端口可达性",
        "spacing": 1.60, "gap": 7.50, "margin": 3.00, "side": "RIGHT", "channel": 1.30,
    },
)

COMMON_PLAN = {
    "adaptive_passive_gap": True,
    "passive_pack_mode": "AUTO",
    "passive_order_policy": "RES_NEAR_CORE",
    "passive_escape_policy": "OUTWARD",
    "route_order_policy": "MEDIAN_Y",
}


def _logical_lines(reference: Path) -> list[str]:
    logical: list[str] = []
    for raw in reference.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("*"):
            continue
        if line.startswith("+") and logical:
            logical[-1] += " " + line[1:].strip()
        else:
            logical.append(line)
    return logical


def _structured_circuit(reference: Path) -> dict:
    """Expose connectivity, not proprietary comments/raw text, to the planner."""
    lines = _logical_lines(reference)
    top_cell = "TOP"
    pins: list[str] = []
    devices: list[dict] = []
    inside = False
    for line in lines:
        tokens = line.split()
        head = tokens[0].upper()
        if head == ".SUBCKT":
            top_cell = tokens[1] if len(tokens) > 1 else top_cell
            pins = tokens[2:]
            inside = True
            continue
        if head == ".ENDS":
            if inside:
                break
            continue
        if not inside or not tokens:
            continue
        kind = tokens[0][0].upper()
        if kind == "M" and len(tokens) >= 6:
            devices.append({
                "name": tokens[0], "type": "MOS", "model": tokens[5],
                "nets": {"D": tokens[1], "G": tokens[2], "S": tokens[3], "B": tokens[4]},
                "parameters": tokens[6:],
            })
        elif kind in {"R", "C"} and len(tokens) >= 4:
            devices.append({
                "name": tokens[0], "type": "RES" if kind == "R" else "CAP",
                "nets": {"P": tokens[1], "N": tokens[2]}, "parameters": tokens[3:],
            })
    return {"top_cell": top_cell, "pins": pins, "devices": devices}


def _shared_net_count(left: dict, right: dict) -> int:
    return len(set(left.get("nets", {}).values()) & set(right.get("nets", {}).values()))


def _connectivity_order(devices: list[dict]) -> list[str]:
    if not devices:
        return []
    remaining = list(devices)
    degree = {
        item["name"]: sum(_shared_net_count(item, other) for other in devices if other is not item)
        for item in devices
    }
    current = max(remaining, key=lambda item: (degree[item["name"]], item["name"]))
    order = [current["name"]]
    remaining.remove(current)
    while remaining:
        current = max(
            remaining,
            key=lambda item: (
                max(_shared_net_count(item, placed) for placed in devices if placed["name"] in order),
                degree[item["name"]], item["name"],
            ),
        )
        order.append(current["name"])
        remaining.remove(current)
    return order


def _local_order(strategy_id: str, devices: list[dict]) -> list[str]:
    original = [item["name"] for item in devices]
    if strategy_id == "WIRELENGTH":
        return _connectivity_order(devices)
    if strategy_id == "AREA":
        return [item["name"] for item in sorted(devices, key=lambda d: (d["type"], d.get("model", ""), d["name"]))]
    if strategy_id == "ROUTABILITY":
        connected = _connectivity_order(devices)
        return connected[::2] + list(reversed(connected[1::2]))
    if strategy_id == "ANALOG":
        return [item["name"] for item in sorted(
            devices,
            key=lambda d: (d["type"] != "MOS", d.get("model", ""), d.get("nets", {}).get("B", ""), d.get("nets", {}).get("G", ""), d["name"]),
        )]
    return original


def _base_plan(strategy: dict, devices: list[dict], source: str) -> dict:
    plan = {
        "name": f"{source}_{strategy['id']}",
        "display_name": f"{'本地' if source == 'LOCAL' else 'AI'}·{strategy['title']}",
        "pair_id": strategy["id"],
        "strategy_family": strategy["title"],
        "strategy_source": source,
        "objective": strategy["objective"],
        "device_order": _local_order(strategy["id"], devices),
        "device_spacing_um": strategy["spacing"],
        "passive_region_gap_um": strategy["gap"],
        "outer_margin_um": strategy["margin"],
        "passive_side": strategy["side"],
        "channel_scale": strategy["channel"],
    }
    plan.update(COMMON_PLAN)
    return plan


def _complete_order(requested: object, names: list[str]) -> list[str]:
    result: list[str] = []
    if isinstance(requested, list):
        for item in requested:
            name = str(item)
            if name in names and name not in result:
                result.append(name)
    result.extend(name for name in names if name not in result)
    return result


def _bounded(value: object, default: float, low: float, high: float) -> float:
    try:
        return min(high, max(low, float(value)))
    except (TypeError, ValueError):
        return default


def _normalize_ai_plan(raw: dict, strategy: dict, local: dict, names: list[str]) -> dict:
    plan = dict(local)
    plan.update({
        "name": f"AI_{strategy['id']}",
        "display_name": f"AI·{strategy['title']}",
        "strategy_source": "AI",
        "device_order": _complete_order(raw.get("device_order"), names),
        "device_spacing_um": _bounded(raw.get("device_spacing_um"), strategy["spacing"], 0.8, 3.0),
        "passive_region_gap_um": _bounded(raw.get("passive_region_gap_um"), strategy["gap"], 5.0, 10.0),
        "outer_margin_um": _bounded(raw.get("outer_margin_um"), strategy["margin"], 1.5, 5.0),
        "passive_side": "LEFT" if str(raw.get("passive_side", strategy["side"])).upper() == "LEFT" else "RIGHT",
        "channel_scale": _bounded(raw.get("channel_scale"), strategy["channel"], 0.75, 1.40),
        "ai_rationale": str(raw.get("rationale", ""))[:500],
    })
    plan.update(COMMON_PLAN)
    return plan


def _fallback_plan(strategy: dict, local: dict, names: list[str]) -> dict:
    plan = dict(local)
    plan.update({
        "name": f"AI_FALLBACK_{strategy['id']}",
        "display_name": f"AI回退·{strategy['title']}",
        "strategy_source": "AI_FALLBACK",
        "device_order": list(reversed(local["device_order"])) if len(names) > 1 else list(names),
        "passive_side": "LEFT" if local["passive_side"] == "RIGHT" else "RIGHT",
        "ai_rationale": "在线规划不可用，采用透明标记的确定性变体，不计作AI结果。",
    })
    return plan


class AIPlanningError(RuntimeError):
    def __init__(
        self, stage: str, message: str, http_status: int | None = None,
        usage: dict[str, int] | None = None,
    ):
        super().__init__(message)
        self.stage = stage
        self.http_status = http_status
        self.usage = usage or {}


def _write_diagnostic(directory: Path | None, name: str, value: object) -> None:
    if directory is None:
        return
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(
        json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _chat_endpoint(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/v1"):
        return base + "/chat/completions"
    return base + "/chat/completions"


def _parse_model_json(text: str) -> dict:
    value = text.strip()
    if value.startswith("```"):
        lines = value.splitlines()
        if lines and lines[0].strip().lower() in {"```", "```json"}:
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        value = "\n".join(lines).strip()
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise AIPlanningError(
            "CONTENT_JSON", f"模型内容不是有效JSON：{exc}"
        ) from exc
    if not isinstance(parsed, dict):
        raise AIPlanningError("CONTENT_JSON", "模型内容JSON顶层必须是对象")
    return parsed


def _token_usage(payload: dict) -> dict[str, int]:
    raw = payload.get("usage", {})
    return {
        "prompt_tokens": int(raw.get("prompt_tokens", 0)),
        "completion_tokens": int(raw.get("completion_tokens", 0)),
        "total_tokens": int(raw.get("total_tokens", 0)),
    }


def _request_ai_plan(
    config: Config, circuit: dict, strategy: dict, local: dict, key: str,
    diagnostic_dir: Path | None, attempt: int,
) -> tuple[dict, dict[str, object]]:
    compact_circuit = {
        "top_cell": circuit.get("top_cell"), "pins": circuit.get("pins", []),
        "devices": [{
            "name": item["name"], "type": item["type"],
            "model": item.get("model"), "nets": item.get("nets", {}),
        } for item in circuit.get("devices", [])],
    }
    example_names = [item["name"] for item in compact_circuit["devices"][:3]]
    output_example = {
        "plan": {
            "strategy_id": strategy["id"], "device_order": example_names,
            "device_spacing_um": strategy["spacing"],
            "passive_region_gap_um": strategy["gap"],
            "outer_margin_um": strategy["margin"],
            "passive_side": strategy["side"],
            "channel_scale": strategy["channel"],
            "rationale": "one short sentence",
        }
    }
    request_data = {
        "model": config.api_model,
        "messages": [
            {"role": "system", "content": (
                "You are an analog IC floorplan planner. Return one compact JSON object only, with no analysis or markdown. "
                "Use connectivity to optimize the supplied objective. Never generate or edit GDS. "
                "The local program enforces PCell DRC and LVS after your parameter plan."
            )},
            {"role": "user", "content": json.dumps({
                "circuit": compact_circuit,
                "engineer_prompt": config.engineer_prompt,
                "strategy": {"strategy_id": strategy["id"], "objective": strategy["objective"]},
                "local_baseline": {key: local[key] for key in (
                    "device_order", "device_spacing_um", "passive_region_gap_um",
                    "outer_margin_um", "passive_side", "channel_scale",
                )},
                "required_output": {"plan": {
                    "strategy_id": strategy["id"],
                    "device_order": "complete permutation of every circuit device name",
                    "device_spacing_um": "0.8..3.0",
                    "passive_region_gap_um": "5.0..10.0",
                    "outer_margin_um": "1.5..5.0",
                    "passive_side": "LEFT or RIGHT",
                    "channel_scale": "0.75..1.40",
                    "rationale": "maximum 20 words",
                }},
                "example_json_shape": output_example,
            }, ensure_ascii=False)},
        ],
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "max_tokens": 2048 if attempt == 1 else 3072,
        "thinking": {"type": "disabled"},
    }
    endpoint = _chat_endpoint(config.api_url)
    _write_diagnostic(diagnostic_dir, "ai_request_summary.json", {
        "endpoint": endpoint,
        "model": config.api_model,
        "api_key_environment_variable": config.api_key_env,
        "api_key_present": bool(key),
        "api_key_value_saved": False,
        "timeout_seconds": config.api_timeout,
        "top_cell": circuit.get("top_cell"),
        "device_count": len(circuit.get("devices", [])),
        "strategy_id": strategy["id"], "strategy_title": strategy["title"],
        "attempt": attempt, "thinking": "disabled",
        "engineer_prompt_present": bool(config.engineer_prompt),
        "engineer_prompt_length": len(config.engineer_prompt),
        "request_bytes": len(json.dumps(request_data, ensure_ascii=False).encode("utf-8")),
    })
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(request_data).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    try:
        response = urllib.request.urlopen(request, timeout=config.api_timeout)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:4000]
        raise AIPlanningError(
            "HTTP_REQUEST", f"HTTP {exc.code}: {body or exc.reason}", exc.code
        ) from exc
    except urllib.error.URLError as exc:
        raise AIPlanningError("HTTP_REQUEST", f"网络连接失败：{exc.reason}") from exc
    except (TimeoutError, socket.timeout) as exc:
        raise AIPlanningError("HTTP_REQUEST", f"连接超时：{exc}") from exc

    try:
        with response:
            raw_bytes = response.read()
    except (TimeoutError, socket.timeout) as exc:
        raise AIPlanningError("RESPONSE_READ", f"响应读取超时：{exc}") from exc
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        _write_diagnostic(diagnostic_dir, "ai_response_raw.txt", raw_text)
        raise AIPlanningError("API_PAYLOAD", f"API外层响应不是有效JSON：{exc}") from exc
    _write_diagnostic(diagnostic_dir, "ai_response_raw.json", payload)
    usage = _token_usage(payload)
    try:
        choice = payload["choices"][0]
        model_text = choice["message"]["content"]
        finish_reason = choice.get("finish_reason")
    except (KeyError, IndexError, TypeError) as exc:
        raise AIPlanningError(
            "API_PAYLOAD", "API响应缺少choices[0].message.content", usage=usage
        ) from exc
    if not str(model_text or "").strip():
        stage = "OUTPUT_TOKEN_EXHAUSTED" if finish_reason == "length" else "EMPTY_CONTENT"
        raise AIPlanningError(
            stage, f"模型最终content为空，finish_reason={finish_reason}", usage=usage
        )
    try:
        content = _parse_model_json(str(model_text))
    except AIPlanningError as exc:
        exc.usage = usage
        raise
    raw_plan = content.get("plan", content)
    if not isinstance(raw_plan, dict):
        raise AIPlanningError("PLAN_VALIDATION", "返回JSON缺少plan对象", usage=usage)
    returned_id = str(raw_plan.get("strategy_id", "")).upper()
    if returned_id != strategy["id"]:
        raise AIPlanningError(
            "PLAN_VALIDATION",
            f"策略ID不匹配：期望{strategy['id']}，实际{returned_id or 'EMPTY'}",
            usage=usage,
        )
    call_usage: dict[str, object] = {
        **usage, "successful_calls": 1, "http_successful_calls": 1,
        "http_status": int(getattr(response, "status", 200)),
        "request_seconds": round(time.perf_counter() - started, 2),
        "finish_reason": finish_reason,
    }
    return raw_plan, call_usage


def _accumulate_usage(total: dict[str, object], current: dict[str, object]) -> None:
    for key in (
        "prompt_tokens", "completion_tokens", "total_tokens",
        "successful_calls", "http_successful_calls", "api_attempts",
    ):
        total[key] = int(total.get(key, 0)) + int(current.get(key, 0))


def _retryable(exc: Exception) -> bool:
    status = getattr(exc, "http_status", None)
    if status in {401, 402, 422}:
        return False
    return getattr(exc, "stage", "UNKNOWN") in {
        "HTTP_REQUEST", "RESPONSE_READ", "API_PAYLOAD", "CONTENT_JSON",
        "PLAN_VALIDATION", "OUTPUT_TOKEN_EXHAUSTED", "EMPTY_CONTENT",
    }


def generate_plans(
    config: Config, diagnostic_dir: Path | None = None,
) -> tuple[list[dict], dict[str, object]]:
    circuit = _structured_circuit(config.source_netlist)
    devices = circuit["devices"]
    names = [item["name"] for item in devices]
    local_plans = [_base_plan(strategy, devices, "LOCAL") for strategy in STRATEGIES]
    usage: dict[str, object] = {
        "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
        "successful_calls": 0, "http_successful_calls": 0, "api_attempts": 0,
        "planning_status": "LOCAL_ONLY",
        "valid_ai_plans": 0, "fallback_plans": 5,
        "ai_error_stage": None, "ai_error_message": None,
        "strategy_results": [],
    }
    key = os.environ.get(config.api_key_env, "").strip()
    raw_by_id: dict[str, dict] = {}
    if not config.api_enabled:
        usage.update({
            "planning_status": "AI_DISABLED", "ai_error_stage": "KEY_CHECK",
            "ai_error_message": "配置中DeepSeek调用已禁用",
        })
    elif not key:
        usage.update({
            "planning_status": "FALLBACK", "ai_error_stage": "KEY_CHECK",
            "ai_error_message": f"未读取到环境变量 {config.api_key_env}",
        })
    else:
        fatal = False
        for index, (strategy, local) in enumerate(zip(STRATEGIES, local_plans), 1):
            result = {"strategy_id": strategy["id"], "title": strategy["title"], "status": "FALLBACK", "attempts": []}
            if fatal:
                result["error"] = "前序认证、余额或参数错误，停止后续API调用"
                usage["strategy_results"].append(result)
                emit_progress(
                    "AI_STRATEGY_COMPLETE", current=index, total=5,
                    strategy=strategy["title"], status="FALLBACK",
                    attempts=0, total_tokens=0,
                )
                continue
            emit_progress("AI_STRATEGY_STARTED", current=index, total=5, strategy=strategy["title"])
            for attempt in (1, 2):
                attempt_dir = diagnostic_dir / f"{index:02d}_{strategy['id']}" / f"attempt_{attempt:02d}" if diagnostic_dir else None
                if attempt == 2:
                    emit_progress("AI_STRATEGY_RETRY", current=index, total=5, strategy=strategy["title"], attempt=attempt)
                try:
                    raw, call_usage = _request_ai_plan(
                        config, circuit, strategy, local, key, attempt_dir, attempt
                    )
                    _accumulate_usage(usage, {**call_usage, "api_attempts": 1})
                    raw_by_id[strategy["id"]] = raw
                    result.update({"status": "AI", "attempt": attempt, "usage": call_usage})
                    result["attempts"].append({
                        "attempt": attempt, "status": "SUCCESS", "usage": call_usage
                    })
                    break
                except Exception as exc:
                    error_usage = getattr(exc, "usage", {})
                    _accumulate_usage(usage, {**error_usage, "http_successful_calls": 1 if error_usage else 0, "api_attempts": 1})
                    stage = getattr(exc, "stage", "UNKNOWN")
                    message = str(exc) or repr(exc)
                    attempt_result = {"attempt": attempt, "status": "FAILED", "stage": stage, "message": message, "http_status": getattr(exc, "http_status", None), "usage": error_usage}
                    result["attempts"].append(attempt_result)
                    _write_diagnostic(attempt_dir, "ai_error.json", attempt_result)
                    usage["ai_error_stage"] = stage
                    usage["ai_error_message"] = f"{strategy['id']}: {message}"[:1000]
                    if getattr(exc, "http_status", None) in {401, 402, 422}:
                        fatal = True
                    if attempt == 2 or not _retryable(exc):
                        result["error"] = message
                        break
            usage["strategy_results"].append(result)
            emit_progress(
                "AI_STRATEGY_COMPLETE", current=index, total=5,
                strategy=strategy["title"], status=result["status"],
                attempts=len(result["attempts"]),
                total_tokens=sum(int(x.get("usage", {}).get("total_tokens", 0)) for x in result["attempts"]),
            )

        valid = len(raw_by_id)
        usage.update({
            "valid_ai_plans": valid, "fallback_plans": 5 - valid,
            "planning_status": "SUCCESS" if valid == 5 else ("PARTIAL_FALLBACK" if valid else "FALLBACK"),
        })

    ai_plans: list[dict] = []
    for strategy, local in zip(STRATEGIES, local_plans):
        raw = raw_by_id.get(strategy["id"])
        ai_plans.append(
            _normalize_ai_plan(raw, strategy, local, names)
            if raw is not None else _fallback_plan(strategy, local, names)
        )

    plans: list[dict] = []
    for local, ai in zip(local_plans, ai_plans):
        plans.extend((local, ai))
    _write_diagnostic(diagnostic_dir, "ai_planning_result.json", {
        "planning_status": usage["planning_status"],
        "valid_ai_plans": usage["valid_ai_plans"],
        "fallback_plans": usage["fallback_plans"],
        "ai_error_stage": usage["ai_error_stage"],
        "ai_error_message": usage["ai_error_message"],
        "api_attempts": usage["api_attempts"],
        "http_successful_calls": usage["http_successful_calls"],
        "successful_calls": usage["successful_calls"],
        "total_tokens": usage["total_tokens"],
        "strategy_results": usage["strategy_results"],
        "strategy_sources": [plan["strategy_source"] for plan in ai_plans],
    })
    return plans[: config.candidate_count], usage
