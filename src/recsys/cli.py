"""Command line entry point: python -m recsys.cli <command>."""
import argparse
import json
import logging
from pathlib import Path

from . import config
from .data.ingest import ingest
from .features.build import build


def latest_bundle() -> Path:
    latest = json.loads((config.artifacts() / "latest.json").read_text())
    return Path(latest["run"]) / "bundle"


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    p = argparse.ArgumentParser(prog="recsys")
    p.add_argument("command", choices=["ingest", "features", "train", "register", "approve",
                                       "promote", "rollback", "status", "analytics", "monitor"])
    p.add_argument("--bundle", type=Path)
    p.add_argument("--version")
    p.add_argument("--by", help="person giving business approval")
    p.add_argument("--env", default="dev")
    a = p.parse_args(argv)
    cfg = config.load()
    if a.command == "ingest":
        out = ingest(config.lake(cfg), cfg)
    elif a.command == "features":
        out = build(config.lake(cfg), cfg)
    elif a.command == "train":
        from .training.pipeline import run
        rep = run(cfg)
        out = {"run_id": rep["run_id"], "bundle": rep["bundle"],
               "test": {n: {m: round(v, 4) for m, v in r["test"].items()}
                        for n, r in rep["models"].items()}}
    elif a.command == "analytics":
        from .analytics.build import build_tables
        out = build_tables(config.lake(cfg))
    elif a.command == "monitor":
        from .monitoring.drift import monitor
        out = monitor(config.lake(cfg))
    else:
        from .registry.local import Registry
        reg = Registry(config.artifacts() / "registry.json", a.env)
        if a.command == "register":
            from .pipelines import register_bundle
            out = register_bundle(a.bundle or latest_bundle(), a.env)
        elif a.command == "status":
            out = reg.state()
        elif a.command == "rollback":
            out = reg.rollback(a.by or p.error("--by is required"))
        else:
            if not (a.version and a.by):
                p.error("--version and --by are required")
            out = getattr(reg, a.command)(a.version, a.by)
    print(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()
