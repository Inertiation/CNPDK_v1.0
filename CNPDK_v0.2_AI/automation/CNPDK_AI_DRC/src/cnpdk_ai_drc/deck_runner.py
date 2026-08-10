"""Create I/O wrappers around immutable CNPDK DRC/LVS rule decks."""

from __future__ import annotations

import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

from .marker_parser import count_markers
from .models import ProcessResult
from .process import run_process


class VerificationError(RuntimeError):
    pass


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _write(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8", newline="\n")


def _read_deck(path: Path) -> tuple[str, ET.ElementTree | None, ET.Element | None]:
    """Return executable body while preserving KLayout macro XML wrappers."""
    raw = _text(path)
    if not raw.lstrip().startswith("<?xml") and not raw.lstrip().startswith("<klayout-macro"):
        return raw, None, None
    tree = ET.parse(path)
    node = tree.getroot().find("text")
    if node is None:
        raise VerificationError(f"KLayout macro has no <text> body: {path}")
    return node.text or "", tree, node


def _write_deck(
    path: Path,
    body: str,
    tree: ET.ElementTree | None,
    node: ET.Element | None,
) -> None:
    if tree is None or node is None:
        _write(path, body)
        return
    node.text = body
    tree.write(path, encoding="utf-8", xml_declaration=True)


def _deck_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace('"', '\\"')


def make_drc_wrapper(original: Path, gds: Path, report: Path, generated: Path) -> None:
    text, tree, node = _read_deck(original)
    text = re.sub(r"(?m)^\s*source\s*\([^\n]*\)\s*$", "", text, count=1)
    pattern = re.compile(r'report\s*\(\s*"([^"]*)"\s*\)', re.MULTILINE)
    replacement = 'report("\\1", "{}")'.format(_deck_path(report))
    text, count = pattern.subn(replacement, text, count=1)
    if count != 1:
        raise VerificationError("DRC deck must contain one report(\"...\") call")
    _write_deck(
        generated,
        f'source("{_deck_path(gds)}")\n\n{text}',
        tree,
        node,
    )


def make_lvs_wrapper(original: Path, gds: Path, status: Path, generated: Path) -> None:
    text, tree, node = _read_deck(original)
    if "lvs_success = compare" not in text:
        raise VerificationError("LVS deck does not expose lvs_success = compare")

    # Include the final port-label check in the machine-readable status.
    text = re.sub(
        r"(?m)^\s*lvs_success\s*&&\s*flag_missing_ports\s*$",
        "lvs_success = lvs_success && flag_missing_ports",
        text,
        count=1,
    )
    suffix = """

# CNPDK AI DRC machine-readable status hook
File.open("{status}", "w") do |stream|
  stream.write(lvs_success ? "PASS" : "FAIL")
end
""".format(status=_deck_path(status))
    _write_deck(
        generated,
        f'source("{_deck_path(gds)}")\n\n{text}{suffix}',
        tree,
        node,
    )


def run_drc(
    klayout: Path,
    deck: Path,
    gds: Path,
    directory: Path,
    timeout: int,
) -> tuple[int, Path, ProcessResult]:
    directory.mkdir(parents=True, exist_ok=True)
    report = directory / "DRC.lyrdb"
    wrapper = directory / "_run_drc.lydrc"
    make_drc_wrapper(deck, gds, report, wrapper)
    process = run_process(
        [str(klayout), "-b", "-r", str(wrapper)], directory, timeout
    )
    (directory / "drc_process.log").write_text(process.output, encoding="utf-8")
    if process.returncode != 0:
        raise VerificationError(f"KLayout DRC failed with code {process.returncode}")
    if not report.is_file():
        raise VerificationError("KLayout did not create the DRC report database")
    return count_markers(report), report, process


def run_lvs(
    klayout: Path,
    deck: Path,
    gds: Path,
    reference: Path,
    directory: Path,
    timeout: int,
) -> tuple[str, Path | None, ProcessResult]:
    directory.mkdir(parents=True, exist_ok=True)
    # CNPDK_LVS.lylvs currently treats TOP_reference.cir as its canonical
    # lookup path; candidate GDS stems change every iteration and must not
    # change the reference filename.
    local_reference = directory / "TOP_reference.cir"
    if reference.resolve() != local_reference.resolve():
        shutil.copy2(reference, local_reference)
    status = directory / "LVS.status"
    wrapper = directory / "_run_lvs.lylvs"
    make_lvs_wrapper(deck, gds, status, wrapper)
    process = run_process(
        [str(klayout), "-b", "-r", str(wrapper)], directory, timeout
    )
    (directory / "lvs_process.log").write_text(process.output, encoding="utf-8")
    if process.returncode != 0:
        raise VerificationError(f"KLayout LVS failed with code {process.returncode}")
    if not status.is_file():
        raise VerificationError("KLayout did not create an LVS status file")
    value = status.read_text(encoding="utf-8").strip().upper()
    if value not in {"PASS", "FAIL"}:
        raise VerificationError(f"Unexpected LVS status: {value}")
    reports = sorted(directory.glob("*_LVS.lvsdb"))
    return value, (reports[0] if reports else None), process
