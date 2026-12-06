"""File-backed model registry: lifecycle, gates, champion, history, rollback.

DEVELOPMENT -> CANDIDATE -> VALIDATED -> APPROVED -> CHAMPION -> ARCHIVED (or REJECTED).
One registry file entry per environment, so only one champion exists per family/environment.
"""
import json
import os
import shutil
import sys
import time
from contextlib import contextmanager
from pathlib import Path


class RegistryError(RuntimeError):
    pass


@contextmanager
def _file_lock(path: str):
    """Exclusive lock between processes, on Windows (msvcrt) and Linux/macOS (fcntl)."""
    with open(path, "a+") as handle:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)  # gives up after about 10 s
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX)  # released when the file is closed
            yield


def check_gates(candidate: dict, champion: dict | None, cfg: dict, k=10) -> list[str]:
    """Return the list of failed gates (empty means pass). Missing evidence fails."""
    m = candidate.get("metrics") or {}
    failed = []
    needed = [f"recall_at_{k}", f"ndcg_at_{k}", "coverage"]
    if any(n not in m for n in needed):
        return [f"missing metrics: {[n for n in needed if n not in m]}"]
    if champion:
        c = champion["metrics"]
        if m[f"recall_at_{k}"] - c[f"recall_at_{k}"] <= cfg["recall_min_improvement"]:
            failed.append("recall does not improve over champion")
        if c[f"ndcg_at_{k}"] - m[f"ndcg_at_{k}"] > cfg["ndcg_max_regression"]:
            failed.append("ndcg regressed beyond tolerance")
        if candidate.get("dataset_version") != champion.get("dataset_version"):
            failed.append("champion was evaluated on a different dataset version; re-evaluate it")
    if m["coverage"] < cfg["min_coverage"]:
        failed.append("coverage below minimum")
    latency = candidate.get("p95_latency_ms")
    if latency is None or latency > cfg["max_p95_latency_ms"]:
        failed.append("p95 latency above threshold or not measured")
    if candidate.get("error_rate", 0.0) > cfg["max_error_rate"]:
        failed.append("error rate above threshold")
    if cfg.get("require_data_quality") and not candidate.get("data_quality_passed"):
        failed.append("data quality did not pass")
    return failed


class Registry:
    def __init__(self, path: Path, env="dev", family="recommender"):
        self.path = Path(path)
        self.key = f"{family}/{env}"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _read(self) -> dict:
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    @contextmanager
    def _txn(self):
        with _file_lock(f"{self.path}.lock"):
            data = self._read()
            state = data.setdefault(self.key, {"versions": {}, "champion": None,
                                               "previous": [], "history": []})
            yield state
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2))
            os.replace(tmp, self.path)

    def state(self) -> dict:
        return self._read().get(self.key, {"versions": {}, "champion": None,
                                           "previous": [], "history": []})

    def champion(self) -> dict | None:
        s = self.state()
        return s["versions"].get(s["champion"]) if s["champion"] else None

    @staticmethod
    def _log(state, event, version, **extra):
        state["history"].append({"event": event, "version": version, "at": time.time(), **extra})

    def evaluate_and_register(self, bundle: Path, gates: dict, container_image="unbuilt",
                              reevaluate=None) -> dict:
        """reevaluate(champion_record) -> (metrics, dataset_version) on the current data."""
        meta = json.loads((Path(bundle) / "meta.json").read_text())
        version = meta["model_version"]
        with self._txn() as s:
            if version in s["versions"]:
                return s["versions"][version]
            stored = self.path.parent / "models" / version
            shutil.copytree(bundle, stored, dirs_exist_ok=True)
            champion = s["versions"].get(s["champion"]) if s["champion"] else None
            record = {**meta, "architecture": meta["model_name"], "artifact": str(stored),
                      "container_image": container_image, "deployment_status": "not_deployed"}
            if champion and reevaluate and champion["dataset_version"] != record["dataset_version"]:
                metrics, dataset_version = reevaluate(champion)
                champion = {**champion, "metrics": metrics, "dataset_version": dataset_version}
                record["champion_reevaluated"] = metrics
            failed = check_gates(record, champion, gates)
            record["approval_status"] = "pending" if not failed else "rejected"
            record["stage"] = "VALIDATED" if not failed else "REJECTED"
            record["failed_gates"] = failed
            s["versions"][version] = record
            self._log(s, "registered", version)
            self._log(s, "validated" if not failed else "rejected", version, failed=failed)
        return record

    def approve(self, version: str, by: str) -> dict:
        with self._txn() as s:
            rec = s["versions"].get(version)
            if not rec or rec["stage"] != "VALIDATED":
                raise RegistryError("only a VALIDATED version can be approved")
            rec.update(stage="APPROVED", approval_status="approved", approved_by=by)
            self._log(s, "approved", version, by=by)
        return rec

    def _activate(self, s, version):
        """Verify the artefact exists before switching the champion pointer."""
        rec = s["versions"][version]
        required = ["model.pt", "arrays.npz", "meta.json", "histories.json"]
        if not all((Path(rec["artifact"]) / f).exists() for f in required):
            raise RegistryError(f"artifact of {version} is incomplete; champion unchanged")
        old = s["champion"]
        if old:
            s["versions"][old].update(stage="ARCHIVED", deployment_status="standby")
        rec.update(stage="CHAMPION", deployment_status="active")
        s["champion"] = version
        return old

    def promote(self, version: str, by: str) -> dict:
        with self._txn() as s:
            rec = s["versions"].get(version)
            if not rec or rec["stage"] != "APPROVED":
                raise RegistryError("promotion needs an APPROVED version (explicit business approval)")
            old = self._activate(s, version)
            if old:
                s["previous"].append(old)
            self._log(s, "promoted", version, by=by, replaced=old)
        return rec

    def rollback(self, by: str) -> dict:
        with self._txn() as s:
            if not s["previous"]:
                raise RegistryError("no previous champion to roll back to")
            target = s["previous"][-1]
            old = self._activate(s, target)
            s["previous"].pop()
            self._log(s, "rollback", target, by=by, replaced=old)
        return s["versions"][target]
