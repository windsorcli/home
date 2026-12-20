"""Each filter that an app grants to `automations` is one of its MQTTUser exports."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
INSTALL = ROOT / "kustomize" / "home" / "install"
COMPONENTS = sorted(INSTALL.glob("*/automations/kustomization.yaml"))


def _borrowers(component: Path) -> list[dict]:
    found = []
    for patch in yaml.safe_load(component.read_text()).get("patches", []):
        for op in yaml.safe_load(patch["patch"]):
            value = op.get("value")
            if isinstance(value, dict) and "borrowers" in value:
                found.extend(value["borrowers"])
            elif isinstance(value, dict) and "namespace" in value:
                found.append(value)
    return found


def _exports(app: Path) -> dict | None:
    for doc in yaml.safe_load_all((app / "mqtt-user.yaml").read_text()):
        if doc and doc.get("kind") == "MQTTUser" and "exports" in doc["spec"]:
            return doc["spec"]["exports"]
    return None


@pytest.mark.parametrize("component", COMPONENTS, ids=lambda p: p.parent.parent.name)
def test_borrower_filters_are_exported(component: Path) -> None:
    exports = _exports(component.parent.parent)
    if exports is None:
        pytest.skip("the app declares its exports elsewhere")
    for borrower in _borrowers(component):
        for kind in ("subscribe", "publish"):
            missing = set(borrower.get(kind, [])) - set(exports.get(kind, []))
            assert not missing, f"{kind} filters not exported: {sorted(missing)}"


def test_zwave_routine_contract_matches_exports() -> None:
    exports = _exports(INSTALL / "zwave")
    assert exports is not None
    doc = (ROOT / "docs" / "zwave.md").read_text()
    block = re.search(r"```yaml\n(subscribe:.*?)```", doc, re.S)
    assert block, "docs/zwave.md has no routine contract block"
    contract = yaml.safe_load(block.group(1))
    assert set(contract["publish"]) <= set(exports["publish"])
    assert set(contract["subscribe"]) <= set(exports["subscribe"])
