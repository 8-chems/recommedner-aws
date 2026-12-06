"""Static checks only; they do not replace `terraform validate` or an IAM analyser."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
TF = {p: p.read_text() for p in (ROOT / "terraform").rglob("*.tf")}


def test_no_admin_policies_or_static_keys():
    for path, text in TF.items():
        assert not re.search(r'Action\s*=\s*\[?\s*"\*"', text), path
        assert not re.search(r"AKIA[0-9A-Z]{16}|AdministratorAccess|secret_access_key", text), path


def test_expensive_resources_are_opt_in():
    variables = (ROOT / "terraform/environments/variables.tf").read_text()
    for name in ("enable_streaming", "enable_mwaa", "enable_redshift", "enable_model_registry"):
        assert re.search(rf'variable "{name}" {{\s*type\s*=\s*bool\s*default\s*=\s*false', variables)


def test_module_sources_exist():
    main = ROOT / "terraform/environments/main.tf"
    for source in re.findall(r'source\s*=\s*"(\.\./modules/[a-z]+)"', main.read_text()):
        assert (main.parent / source / "main.tf").exists()


def test_yaml_files_parse():
    for path in [*ROOT.glob("configs/*.yaml"), *ROOT.glob(".github/workflows/*.yml")]:
        assert yaml.safe_load(path.read_text())
