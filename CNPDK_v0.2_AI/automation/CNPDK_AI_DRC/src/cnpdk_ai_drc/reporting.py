"""Human-readable automatic/manual repair handoff reports."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

from .marker_parser import parse_lyrdb


def _manual_reason(messages: list[str]) -> tuple[str, str]:
    text = " ".join(messages)
    if "not a unique Path endpoint" in text:
        return "复杂分支连接", "手工重排T形/多分支走线，并重新运行DRC/LVS。"
    if "No top-level sub-minimum-width Path" in text:
        return "非顶层Path或器件内部金属", "检查Box/Polygon/PCell内部金属，手工加宽可编辑外部金属。"
    if "No editable top-level Via" in text:
        return "层次化Via或固定阵列", "检查Via/Contact PCell；不要自动修改器件内部阵列。"
    if "Nearest Path edge" in text:
        return "DRC边界无法唯一映射到走线", "在marker处手工选择走线并向空白方向移动。"
    if "opposite-metal Path" in text:
        return "跨层连接关系不完整", "检查Via上下层金属连接并手工调整。"
    return "没有安全且改善DRC的候选", "在KLayout中打开remaining_DRC.lyrdb后人工处理。"


def build_handoff_report(run_dir: Path, history: dict, report: Path) -> Path:
    markers = parse_lyrdb(report) if report.is_file() else []
    counts = Counter(marker.category for marker in markers)
    failures: dict[str, list[str]] = defaultdict(list)
    repaired = Counter()
    for iteration in history.get("iterations", []):
        category = iteration.get("group", {}).get("category", "UNKNOWN")
        for candidate in iteration.get("candidates", []):
            if candidate.get("status") == "ACCEPTED":
                repaired[category] += max(
                    0,
                    int(candidate.get("metadata", {}).get("target_category_before", 0))
                    - int(candidate.get("metadata", {}).get("target_category_after", 0)),
                )
            message = candidate.get("message", "")
            if message:
                failures[category].append(message)
    manual = []
    for category, count in sorted(counts.items()):
        reason, suggestion = _manual_reason(failures.get(category, []))
        related = [item for item in markers if item.category == category]
        coordinates = [
            [item.first.start.x, item.first.start.y, item.second.start.x, item.second.start.y]
            for item in related
        ]
        manual.append({
            "category": category, "count": count, "reason": reason,
            "suggestion": suggestion, "coordinates_um": coordinates,
        })
    payload = {
        "status": history.get("status"),
        "baseline_drc": history.get("baseline", {}).get("drc_count"),
        "remaining_drc": len(markers),
        "lvs": "PASS" if history.get("baseline", {}).get("lvs") == "PASS" else "UNKNOWN",
        "iterations": len(history.get("iterations", [])),
        "api_usage": history.get("api_usage", {}),
        "automatically_repaired": dict(sorted(repaired.items())),
        "manual_required": manual,
    }
    json_path = run_dir / "repair_report.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return json_path
