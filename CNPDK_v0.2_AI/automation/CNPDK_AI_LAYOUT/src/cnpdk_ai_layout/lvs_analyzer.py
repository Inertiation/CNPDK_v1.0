"""Compare flat CNPDK reference/extracted SPICE netlists for opens and shorts."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Device:
    name: str
    model: str
    nets: tuple[str, ...]


@dataclass(frozen=True)
class FlatNetlist:
    top: str
    pins: tuple[str, ...]
    devices: tuple[Device, ...]


def _logical_lines(path: Path) -> list[str]:
    lines: list[str] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = raw.strip()
        if stripped.startswith("+") and lines:
            lines[-1] += " " + stripped[1:].strip()
        else:
            lines.append(raw)
    return lines


def parse_flat_netlist(path: str | Path) -> FlatNetlist:
    top = ""
    pins: tuple[str, ...] = ()
    devices: list[Device] = []
    inside = False
    for raw in _logical_lines(Path(path)):
        line = raw.strip()
        if not line or line.startswith("*"):
            continue
        tokens = line.split()
        if tokens[0].upper() == ".SUBCKT":
            top = tokens[1]
            pins = tuple(tokens[2:])
            inside = True
            continue
        if tokens[0].upper() == ".ENDS":
            inside = False
            continue
        if not inside or tokens[0].startswith("."):
            continue
        prefix = tokens[0][0].upper()
        model_index = next(
            (index for index, token in enumerate(tokens) if token.upper().startswith("CNPDK_")),
            None,
        )
        if model_index is None or prefix not in {"M", "R", "C"}:
            continue
        if prefix == "M":
            terminal_nets = tuple(tokens[1:5])
        else:
            terminal_nets = tuple(tokens[1:3])
        devices.append(Device(tokens[0], tokens[model_index].upper(), terminal_nets))
    if not top:
        raise ValueError(f"No .SUBCKT found in {path}")
    return FlatNetlist(top, pins, tuple(devices))


def _group_by_model(netlist: FlatNetlist) -> dict[str, list[Device]]:
    grouped: dict[str, list[Device]] = defaultdict(list)
    for device in netlist.devices:
        grouped[device.model].append(device)
    return grouped


def analyze_lvs_mismatch(reference: str | Path, extracted: str | Path) -> dict:
    """Return machine-readable short/open diagnostics.

    CNPDK v0.4 supports a flat subcircuit. Devices are paired within each model
    group in netlist order; this is deterministic for the current PCell set.
    KLayout remains the signoff authority.
    """
    ref = parse_flat_netlist(reference)
    ext = parse_flat_netlist(extracted)
    layout_to_reference: dict[str, set[str]] = defaultdict(set)
    reference_to_layout: dict[str, set[str]] = defaultdict(set)

    for extracted_pin in ext.pins:
        for reference_pin in extracted_pin.split("|"):
            if reference_pin in ref.pins:
                layout_to_reference[extracted_pin].add(reference_pin)
                reference_to_layout[reference_pin].add(extracted_pin)

    ref_groups = _group_by_model(ref)
    ext_groups = _group_by_model(ext)
    device_count_mismatch: dict[str, dict[str, int]] = {}
    for model in sorted(set(ref_groups) | set(ext_groups)):
        reference_devices = ref_groups.get(model, [])
        extracted_devices = ext_groups.get(model, [])
        if len(reference_devices) != len(extracted_devices):
            device_count_mismatch[model] = {
                "reference": len(reference_devices),
                "extracted": len(extracted_devices),
            }
        for reference_device, extracted_device in zip(reference_devices, extracted_devices):
            for reference_net, layout_net in zip(reference_device.nets, extracted_device.nets):
                layout_to_reference[layout_net].add(reference_net)
                reference_to_layout[reference_net].add(layout_net)

    shorts = [
        {"layout_net": layout_net, "reference_nets": sorted(reference_nets)}
        for layout_net, reference_nets in sorted(layout_to_reference.items())
        if len(reference_nets) > 1
    ]
    opens = [
        {"reference_net": reference_net, "layout_nets": sorted(layout_nets)}
        for reference_net, layout_nets in sorted(reference_to_layout.items())
        if len(layout_nets) > 1
    ]
    mapped_reference_nets = set(reference_to_layout)
    expected_reference_nets = set(ref.pins)
    for device in ref.devices:
        expected_reference_nets.update(device.nets)
    missing_nets = sorted(expected_reference_nets - mapped_reference_nets)
    return {
        "classification": (
            "DEVICE_MISMATCH" if device_count_mismatch else
            "SHORT_AND_OPEN" if shorts and (opens or missing_nets) else
            "SHORT" if shorts else
            "OPEN" if opens or missing_nets else
            "UNRESOLVED_PARAMETER_OR_PORT_MISMATCH"
        ),
        "shorts": shorts,
        "opens": opens,
        "missing_reference_nets": missing_nets,
        "device_count_mismatch": device_count_mismatch,
        "topology_error_count": len(shorts) + len(opens) + len(missing_nets),
    }
