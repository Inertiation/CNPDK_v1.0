from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from cnpdk_ai_layout.config import load_config
from cnpdk_ai_layout.controller import run_layout


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("check", "run"))
    parser.add_argument("--config", default="config.json")
    args = parser.parse_args()
    try:
        cfg = load_config(args.config)
        checks = {
            "KLayout": cfg.klayout.is_file(), "DRC deck": cfg.drc_deck.is_file(),
            "LVS deck": cfg.lvs_deck.is_file(), "PCell directory": cfg.pcell_directory.is_dir(),
            "Source netlist": cfg.source_netlist.is_file(),
            "TOP_reference.cir": cfg.lvs_reference.is_file(),
        }
        for name, passed in checks.items():
            print("[{}] {}".format("PASS" if passed else "FAIL", name), flush=True)
        if not all(checks.values()):
            return 2
        if args.command == "check":
            return 0
        directory = run_layout(cfg)
        print("Layout run finished: {}".format(directory), flush=True)
        return 0
    except Exception as error:
        print("ERROR: {}".format(error), file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
