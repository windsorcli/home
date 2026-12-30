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


def _covers(export: str, filter_: str) -> bool:
    """True when each topic that `filter_` matches also matches `export`."""
    e, f = export.split("/"), filter_.split("/")
    for i, part in enumerate(e):
        if part == "#":
            return True
        if i >= len(f) or f[i] == "#" or (part != "+" and part != f[i]):
            return False
    return len(e) == len(f)


@pytest.mark.parametrize("component", COMPONENTS, ids=lambda p: p.parent.parent.name)
def test_borrower_filters_are_exported(component: Path) -> None:
    exports = _exports(component.parent.parent)
    if exports is None:
        pytest.skip("the app declares its exports elsewhere")
    for borrower in _borrowers(component):
        for kind in ("subscribe", "publish"):
            missing = [
                f for f in borrower.get(kind, []) if not any(_covers(e, f) for e in exports.get(kind, []))
            ]
            assert not missing, f"{kind} filters not exported: {sorted(missing)}"


def test_zwave_routine_contract_matches_exports() -> None:
    exports = _exports(INSTALL / "zwave")
    assert exports is not None
    doc = (ROOT / "docs" / "zwave.md").read_text()
    block = re.search(r"```yaml\n(subscribe:.*?)```", doc, re.S)
    assert block, "docs/zwave.md has no routine contract block"
    contract = yaml.safe_load(block.group(1))
    for kind in ("publish", "subscribe"):
        for f in contract[kind]:
            assert any(_covers(e, f) for e in exports[kind]), f"{kind} filter not exported: {f}"


ZWAVE_API_PREFIX = "zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/api/"
ZWAVE_ALLOWED_API = ZWAVE_API_PREFIX + "getNodes/set"


def test_zwave_publish_exports_stay_in_the_home_zone() -> None:
    exports = _exports(INSTALL / "zwave")
    assert exports is not None
    for topic in exports["publish"]:
        if topic.startswith(ZWAVE_API_PREFIX):
            assert topic == ZWAVE_ALLOWED_API, f"driver call exported: {topic}"
            continue
        parts = topic.split("/")
        assert parts[:2] == ["zwave", "home"], f"not in the home zone: {topic}"
        assert parts[-1] == "set", topic
        assert "#" not in parts, topic
