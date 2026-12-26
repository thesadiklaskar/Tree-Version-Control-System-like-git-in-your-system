"""Seamless Git & GitHub bridge (zero API keys required; uses native Git Credential Manager / SSH)."""

import os
import shutil
import subprocess

from .config import get_author_identity, get_config_value, set_config_value
from .crypto import normalize_rel_path
from .ignore import DEFAULT_TREEIGNORE_CONTENT, IgnoreMatcher, export_git_excludes
from .lock import write_atomic
from .objects import (
    create_commit_object,
    get_head_state,
    init_repository,
    list_branches,
    load_index,
    save_index,
    set_head_symbolic,
    stage_disk_file,
    walk_working_tree,
    write_ref_file,
)


def git_binary() -> str | None:
    return shutil.which("git")


def _run_git(
    args: list[str],
    cwd: str,
    capture: bool = True,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=capture,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def has_git_repo(repo_root: str) -> bool:
    return os.path.isdir(os.path.join(repo_root, ".git"))


def ensure_git_shadow(repo_root: str) -> bool:
    """Initialize .git if missing, sync .treeignore -> .git/info/exclude and author config."""
    if not git_binary():
        return False
    branch, _, _ = get_head_state(repo_root)
    if not has_git_repo(repo_root):
        res = _run_git(["init", "-b", branch or "main"], cwd=repo_root)
        if res.returncode != 0:
            _run_git(["init"], cwd=repo_root)
            if branch:
                _run_git(["symbolic-ref", "HEAD", f"refs/heads/{branch}"], cwd=repo_root)

    export_git_excludes(repo_root)
    name, email = get_author_identity(repo_root)
    _run_git(["config", "user.name", name], cwd=repo_root)
    _run_git(["config", "user.email", email], cwd=repo_root)
    return True


def sync_git_index(repo_root: str, paths: list[str] | None = None, stage_all: bool = False) -> None:
    """Safely mirror TreeVCS staging into .git so VS Code UI & GitHub pushes match .tree."""
    try:
        if not git_binary():
            return
        if not has_git_repo(repo_root):
            ensure_git_shadow(repo_root)
        else:
            export_git_excludes(repo_root)

        if stage_all:
            _run_git(["add", "-A"], cwd=repo_root)
            return

        if paths:
            clean = [normalize_rel_path(p) for p in paths if normalize_rel_path(p)]
            if clean:
                _run_git(["add", "--", *clean], cwd=repo_root)
    except Exception:
        pass


def sync_git_rm(repo_root: str, paths: list[str], cached: bool = False) -> None:
    try:
        if not git_binary() or not has_git_repo(repo_root):
            return
        args = ["rm", "-r", "--ignore-unmatch"]
        if cached:
            args.append("--cached")
        args.append("--")
        args.extend(paths)
        _run_git(args, cwd=repo_root)
    except Exception:
        pass


def sync_git_commit(
    repo_root: str,
    message: str,
    amend: bool = False,
    allow_empty: bool = False,
) -> None:
    try:
        if not git_binary():
            return
        ensure_git_shadow(repo_root)
        # Ensure .git index matches TreeVCS index
        index = load_index(repo_root)
        if index:
            _run_git(["reset", "--mixed", "-q"], cwd=repo_root)
            batch = list(index.keys())
            for i in range(0, len(batch), 200):
                _run_git(["add", "--", *batch[i : i + 200]], cwd=repo_root)

        name, email = get_author_identity(repo_root)
        _run_git(["config", "user.name", name], cwd=repo_root)
        _run_git(["config", "user.email", email], cwd=repo_root)

        args = ["commit", "-m", message]
        if amend:
            args.append("--amend")
        if allow_empty:
            args.append("--allow-empty")
        _run_git(args, cwd=repo_root)
    except Exception:
        pass


def sync_git_branch(repo_root: str, action: str, name: str, new_name: str | None = None) -> None:
    try:
        if not git_binary() or not has_git_repo(repo_root):
            return
        if action == "create":
            _run_git(["branch", name], cwd=repo_root)
        elif action == "delete":
            _run_git(["branch", "-D", name], cwd=repo_root)
        elif action == "rename" and new_name:
            _run_git(["branch", "-m", name, new_name], cwd=repo_root)
    except Exception:
        pass


def sync_git_checkout(repo_root: str, target: str, create_branch: bool = False) -> None:
    try:
        if not git_binary() or not has_git_repo(repo_root):
            return
        if create_branch:
            _run_git(["checkout", "-b", target], cwd=repo_root)
        else:
            _run_git(["checkout", target], cwd=repo_root)
    except Exception:
        pass


def sync_git_tag(repo_root: str, name: str, delete: bool = False, message: str | None = None) -> None:
    try:
        if not git_binary() or not has_git_repo(repo_root):
            return
        if delete:
            _run_git(["tag", "-d", name], cwd=repo_root)
        elif message:
            _run_git(["tag", "-a", name, "-m", message], cwd=repo_root)
        else:
            _run_git(["tag", name], cwd=repo_root)
    except Exception:
        pass


def sync_git_remote(repo_root: str, action: str, name: str, url: str | None = None) -> tuple[bool, str]:
    if not git_binary():
        return False, "git executable not found on PATH."
    ensure_git_shadow(repo_root)
    if action == "add" and url:
        res = _run_git(["remote", "add", name, url], cwd=repo_root)
    elif action == "set-url" and url:
        res = _run_git(["remote", "set-url", name, url], cwd=repo_root)
    elif action == "remove":
        res = _run_git(["remote", "remove", name], cwd=repo_root)
    else:
        return False, "Invalid remote operation."
    if res.returncode != 0:
        return False, (res.stderr or res.stdout).strip()
    return True, ""


def list_remotes(repo_root: str) -> dict[str, str]:
    """Return {remote_name: url} merged from .tree/config.json and .git/config."""
    remotes: dict[str, str] = {}
    if git_binary() and has_git_repo(repo_root):
        res = _run_git(["remote", "-v"], cwd=repo_root)
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    remotes[parts[0]] = parts[1]
    # Overlay any remotes stored in .tree/config.json
    import json

    cfg_path = os.path.join(repo_root, ".tree", "config.json")
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            for k, v in cfg.get("remote", {}).items():
                if isinstance(v, dict) and v.get("url"):
                    remotes[k] = v["url"]
        except Exception:
            pass
    return dict(sorted(remotes.items()))


def import_workspace_into_tree(repo_root: str, commit_message: str | None = None) -> None:
    """Import current working files and git metadata/remotes into .tree/ cleanly."""
    init_repository(repo_root)
    export_git_excludes(repo_root)

    # Import git branch name & remote origin if present
    if git_binary() and has_git_repo(repo_root):
        b_res = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root)
        if b_res.returncode == 0:
            bname = b_res.stdout.strip()
            if bname and bname != "HEAD":
                set_head_symbolic(repo_root, bname)
        r_res = _run_git(["remote", "-v"], cwd=repo_root)
        if r_res.returncode == 0:
            seen = set()
            for line in r_res.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0] not in seen:
                    seen.add(parts[0])
                    set_config_value(f"remote.{parts[0]}.url", parts[1], repo_root=repo_root, scope="local")

    matcher = IgnoreMatcher(repo_root)
    working_files, _ = walk_working_tree(repo_root, matcher)
    index: dict[str, dict] = {}
    for rel in sorted(working_files):
        stage_disk_file(repo_root, index, rel)
    save_index(repo_root, index)

    branch, cur_head, _ = get_head_state(repo_root)
    if index and not cur_head:
        tree_map = {k: v["hash"] for k, v in index.items()}
        msg = commit_message or "Sync snapshot from Git/GitHub"
        chash = create_commit_object(repo_root, tree_map, msg, parents=[])
        if branch:
            write_ref_file(repo_root, f"refs/heads/{branch}", chash)


def run_interactive_git_transport(args: list[str], cwd: str) -> int:
    """Execute git push/pull/fetch/clone interactively so Git Credential Manager handles auth."""
    if not git_binary():
        print("fatal: Git is required for remote GitHub transport (clone/push/pull/fetch).")
        print("Install Git for Windows (https://git-scm.com/download/win) and retry.")
        return 128
    res = subprocess.run(["git", *args], cwd=cwd)
    return res.returncode


def ensure_tree_synced_before_push(repo_root: str) -> None:
    """Guarantee .git has current TreeVCS branch, .treeignore exclusions, and latest snapshot."""
    ensure_git_shadow(repo_root)
    branch, head_commit, _ = get_head_state(repo_root)
    if not head_commit:
        return

    # Ensure Git branch matches TreeVCS branch and has a commit if TreeVCS has commits
    git_head = _run_git(["rev-parse", "--verify", "HEAD"], cwd=repo_root)
    index = load_index(repo_root)
    if git_head.returncode != 0 and index:
        _run_git(["add", "-A"], cwd=repo_root)
        _run_git(["commit", "-m", "TreeVCS snapshot"], cwd=repo_root)
    elif branch:
        # Ensure branch exists in Git
        br_check = _run_git(["rev-parse", "--verify", f"refs/heads/{branch}"], cwd=repo_root)
        if br_check.returncode != 0:
            _run_git(["checkout", "-b", branch], cwd=repo_root)
        else:
            cur_git_br = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root)
            if cur_git_br.returncode == 0 and cur_git_br.stdout.strip() != branch:
                _run_git(["checkout", branch], cwd=repo_root)

    # Check if working tree differs from Git HEAD due to TreeVCS-only commits
    st_res = _run_git(["status", "--porcelain"], cwd=repo_root)
    if st_res.returncode == 0 and st_res.stdout.strip():
        # Stage ignored-respecting tracked files and commit if TreeVCS working tree is clean
        from .objects import get_repo_status, get_commit

        t_status = get_repo_status(repo_root)
        if not t_status.staged and not t_status.unstaged and not t_status.untracked:
            c = get_commit(repo_root, head_commit)
            _run_git(["add", "-A"], cwd=repo_root)
            _run_git(["commit", "-m", c.get("message", "TreeVCS sync")], cwd=repo_root)
