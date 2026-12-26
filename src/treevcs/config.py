"""Hierarchical TreeVCS configuration (~/.treeconfig and .tree/config.json)."""

import json
import os
import subprocess

from .lock import write_atomic

DEFAULT_CONFIG = {
    "init": {"defaultBranch": "main"},
    "color": {"ui": "auto"},
}


def global_config_path() -> str:
    override = os.environ.get("TREE_CONFIG_GLOBAL")
    if override:
        return override
    return os.path.join(os.path.expanduser("~"), ".treeconfig")


def local_config_path(repo_root: str) -> str:
    return os.path.join(repo_root, ".tree", "config.json")


def _read_json(path: str) -> dict:
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_json(path: str, data: dict) -> None:
    write_atomic(path, json.dumps(data, indent=2, sort_keys=True) + "\n", mode="w")


def _get_nested(data: dict, key: str):
    cur = data
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _set_nested(data: dict, key: str, value) -> None:
    parts = key.split(".")
    cur = data
    for part in parts[:-1]:
        if part not in cur or not isinstance(cur[part], dict):
            cur[part] = {}
        cur = cur[part]
    cur[parts[-1]] = value


def _unset_nested(data: dict, key: str) -> bool:
    parts = key.split(".")
    cur = data
    for part in parts[:-1]:
        if not isinstance(cur, dict) or part not in cur:
            return False
        cur = cur[part]
    if isinstance(cur, dict) and parts[-1] in cur:
        del cur[parts[-1]]
        return True
    return False


def _flatten_dict(data: dict, prefix: str = "") -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for k in sorted(data.keys()):
        v = data[k]
        full_key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            items.extend(_flatten_dict(v, full_key))
        else:
            items.append((full_key, str(v)))
    return items


def _read_git_fallback(key: str, repo_root: str | None = None) -> str | None:
    """Fallback to existing Git config for user.name/user.email if Tree config isn't set."""
    if key not in ("user.name", "user.email"):
        return None
    try:
        res = subprocess.run(
            ["git", "config", "--get", key],
            cwd=repo_root or os.getcwd(),
            capture_output=True,
            text=True,
            timeout=3,
        )
        val = res.stdout.strip()
        if res.returncode == 0 and val:
            return val
    except Exception:
        pass
    return None


def get_config_value(key: str, repo_root: str | None = None, scope: str | None = None) -> str | None:
    if scope == "global":
        val = _get_nested(_read_json(global_config_path()), key)
        return str(val) if val is not None else None
    if scope == "local":
        if not repo_root:
            return None
        val = _get_nested(_read_json(local_config_path(repo_root)), key)
        return str(val) if val is not None else None

    if repo_root:
        local_val = _get_nested(_read_json(local_config_path(repo_root)), key)
        if local_val is not None:
            return str(local_val)
    global_val = _get_nested(_read_json(global_config_path()), key)
    if global_val is not None:
        return str(global_val)
    default_val = _get_nested(DEFAULT_CONFIG, key)
    if default_val is not None:
        return str(default_val)
    return _read_git_fallback(key, repo_root)


def set_config_value(key: str, value: str, repo_root: str | None = None, scope: str = "local") -> None:
    if scope == "global":
        path = global_config_path()
    else:
        if not repo_root:
            raise RuntimeError("Cannot write local config outside a Tree repository.")
        path = local_config_path(repo_root)
    data = _read_json(path)
    _set_nested(data, key, value)
    _write_json(path, data)


def unset_config_value(key: str, repo_root: str | None = None, scope: str = "local") -> bool:
    if scope == "global":
        path = global_config_path()
    else:
        if not repo_root:
            raise RuntimeError("Cannot modify local config outside a Tree repository.")
        path = local_config_path(repo_root)
    data = _read_json(path)
    removed = _unset_nested(data, key)
    if removed:
        _write_json(path, data)
    return removed


def list_config(repo_root: str | None = None, scope: str | None = None) -> list[tuple[str, str]]:
    merged: dict = {}
    if scope != "local":
        g = _read_json(global_config_path())
        for k, v in _flatten_dict(g):
            _set_nested(merged, k, v)
    if scope != "global" and repo_root:
        l = _read_json(local_config_path(repo_root))
        for k, v in _flatten_dict(l):
            _set_nested(merged, k, v)
    return _flatten_dict(merged)


def get_author_identity(repo_root: str | None = None) -> tuple[str, str]:
    name = get_config_value("user.name", repo_root=repo_root) or os.environ.get("USERNAME") or "TreeVCS User"
    email = get_config_value("user.email", repo_root=repo_root) or "user@treevcs.local"
    return name, email
