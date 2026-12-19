"""Dashboards: the built-in default and the projects in the drop-in directory.

A project is a directory `<custom_dir>/<name>/` with a `dashboard.yaml` and static files.
The manifest has `name` (display name) and optional `entry` (default `index.html`).
"""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
BUILTIN = Path(__file__).parent / "builtin" / "default"


@dataclass(frozen=True)
class Dashboard:
    id: str
    title: str
    root: Path
    entry: str


def _read(root: Path, dashboard_id: str) -> Dashboard | None:
    try:
        doc = yaml.safe_load((root / "dashboard.yaml").read_text()) or {}
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(doc, dict):
        return None
    entry = str(doc.get("entry", "index.html"))
    if "/" in entry or entry.startswith(".") or not (root / entry).is_file():
        return None
    return Dashboard(dashboard_id, str(doc.get("name") or dashboard_id), root.resolve(), entry)


def discover(custom_dir: str, builtin: Path = BUILTIN) -> dict[str, Dashboard]:
    """Return the dashboards by id. The default is always present; a project cannot replace it."""
    found: dict[str, Dashboard] = {}
    base = _read(builtin, "default")
    if base is not None:
        found["default"] = base
    root = Path(custom_dir)
    if root.is_dir():
        for child in sorted(root.iterdir()):
            if child.is_dir() and NAME.fullmatch(child.name) and child.name != "default":
                dashboard = _read(child, child.name)
                if dashboard is not None:
                    found[child.name] = dashboard
    return found


def resolve(dashboard: Dashboard, relative: str) -> Path | None:
    """Return the file at `relative` inside the dashboard, or None if it is outside or missing.

    Dotfiles and the manifest are not served.
    """
    parts = [p for p in relative.split("/") if p]
    if any(p.startswith(".") for p in parts) or parts == ["dashboard.yaml"]:
        return None
    target = dashboard.root.joinpath(*parts) if parts else dashboard.root / dashboard.entry
    try:
        resolved = target.resolve()
    except OSError:
        return None
    if not resolved.is_relative_to(dashboard.root) or not resolved.is_file():
        return None
    return resolved
