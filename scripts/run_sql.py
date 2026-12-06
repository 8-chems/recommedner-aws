"""Run a file from analytics/sql/ locally with DuckDB.

usage: python scripts/run_sql.py business_kpis   (after: python -m recsys.cli analytics)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from recsys import config  # noqa: E402
from recsys.analytics.build import run_sql  # noqa: E402

folder = config.ROOT / "analytics" / "sql"
names = sorted(p.stem for p in folder.glob("*.sql"))
if len(sys.argv) != 2 or sys.argv[1] not in names:
    sys.exit(f"usage: python scripts/run_sql.py <{' | '.join(names)}>")
if not (config.lake() / "analytics").exists():
    sys.exit("no analytics tables yet: run  python -m recsys.cli analytics")
print(run_sql(config.lake(), folder / f"{sys.argv[1]}.sql").to_string(index=False))