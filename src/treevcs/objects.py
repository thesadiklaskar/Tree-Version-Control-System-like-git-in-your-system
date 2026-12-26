"""Repository discovery, refs, stat-cached index, commits, tags, and reflog."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
import re

from .config import get_author_identity, get_config_value
from .crypto import (
    hash_file_blob,
    normalize_rel_path,
    object_exists,
    read_json_object,
    read_object,
    safe_repo_path,
    write_blob_from_file,
    write_json_object,
    write_object,
)
from .ignore import DEFAULT_TREEIGNORE_CONTENT, IgnoreMatcher, export_git_excludes
from .lock import RepoLock, write_atomic


class RepoNotFoundError(RuntimeError):
    """Raised when no .tree repository exists in current or parent directories."""


@dataclass
class RepoStatus:
    branch: str
    head_commit: str | None
    detached: bool
    staged: dict[str, str]      # path -> "new file" | "modified" | "deleted"
    unstaged: dict[str, str]    # path -> "modified" | "deleted"
    untracked: list[str]
    ignored: list[str]
    conflicts: list[str]


def find_repo_root(start_dir: str = ".") -> str:
    """Walk upward from start_dir until .tree/ is found (just like Git)."""
    cur = os.path.abspath(start_dir)
    while True:
        if os.path.isdir(os.path.join(cur, ".tree")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            raise RepoNotFoundError(
                "fatal: not a tree repository (or any of the parent directories): .tree"
            )
        cur = parent


def _migrate_v1_if_needed(repo_root: str) -> None:
    """Seamlessly upgrade legacy v1.0.0 .tree/HEAD.json + flat index to v2 layout."""
    tree_dir = os.path.join(repo_root, ".tree")
    head_file = os.path.join(tree_dir, "HEAD")
    legacy_head = os.path.join(tree_dir, "HEAD.json")
    if os.path.exists(head_file) or not os.path.isfile(legacy_head):
        return

    with open(legacy_head, "r", encoding="utf-8") as f:
        old_head = json.load(f)

    os.makedirs(os.path.join(tree_dir, "refs", "heads"), exist_ok=True)
    os.makedirs(os.path.join(tree_dir, "refs", "tags"), exist_ok=True)
    os.makedirs(os.path.join(tree_dir, "refs", "remotes"), exist_ok=True)
    os.makedirs(os.path.join(tree_dir, "info"), exist_ok=True)
    os.makedirs(os.path.join(tree_dir, "logs", "refs", "heads"), exist_ok=True)

    cur_branch = old_head.get("current_branch", "main")
    for bname, chash in old_head.get("branches", {}).items():
        if chash:
            ref_path = os.path.join(tree_dir, "refs", "heads", bname)
            write_atomic(ref_path, chash + "\n", mode="w")

    write_atomic(head_file, f"ref: refs/heads/{cur_branch}\n", mode="w")

    # Convert legacy flat index {"path": "sha1"} -> v2 stat-cached index
    idx_path = os.path.join(tree_dir, "index.json")
    if os.path.isfile(idx_path):
        with open(idx_path, "r", encoding="utf-8") as f:
            raw_idx = json.load(f)
        if "entries" not in raw_idx:
            entries = {}
            for rel, h in raw_idx.items():
                entries[normalize_rel_path(rel)] = {
                    "hash": h,
                    "size": -1,
                    "mtime_ns": 0,
                    "mode": "100644",
                }
            write_atomic(idx_path, json.dumps({"version": 2, "entries": entries}, indent=2) + "\n", mode="w")


def init_repository(target_dir: str = ".", default_branch: str | None = None) -> tuple[str, bool]:
    """Initialize (or reinitialize) a TreeVCS repository. Returns (repo_root, reinitialized)."""
    repo_root = os.path.abspath(target_dir)
    os.makedirs(repo_root, exist_ok=True)
    tree_dir = os.path.join(repo_root, ".tree")
    reinitialized = os.path.isdir(tree_dir)

    if reinitialized:
        _migrate_v1_if_needed(repo_root)

    for sub in (
        "objects",
        os.path.join("refs", "heads"),
        os.path.join("refs", "tags"),
        os.path.join("refs", "remotes"),
        "info",
        os.path.join("logs", "refs", "heads"),
    ):
        os.makedirs(os.path.join(tree_dir, sub), exist_ok=True)

    head_path = os.path.join(tree_dir, "HEAD")
    if not os.path.isfile(head_path):
        branch = default_branch or get_config_value("init.defaultBranch") or "main"
        write_atomic(head_path, f"ref: refs/heads/{branch}\n", mode="w")

    idx_path = os.path.join(tree_dir, "index.json")
    if not os.path.isfile(idx_path):
        write_atomic(idx_path, json.dumps({"version": 2, "entries": {}}, indent=2) + "\n", mode="w")

    cfg_path = os.path.join(tree_dir, "config.json")
    if not os.path.isfile(cfg_path):
        write_atomic(cfg_path, "{}\n", mode="w")

    ignore_path = os.path.join(repo_root, ".treeignore")
    if not os.path.isfile(ignore_path):
        write_atomic(ignore_path, DEFAULT_TREEIGNORE_CONTENT, mode="w")

    export_git_excludes(repo_root)
    return repo_root, reinitialized


def read_head_raw(repo_root: str) -> str:
    _migrate_v1_if_needed(repo_root)
    head_path = os.path.join(repo_root, ".tree", "HEAD")
    if not os.path.isfile(head_path):
        return "ref: refs/heads/main"
    with open(head_path, "r", encoding="utf-8") as f:
        return f.read().strip()


def get_head_state(repo_root: str) -> tuple[str | None, str | None, bool]:
    """Return (branch_name_or_None, commit_hash_or_None, is_detached)."""
    raw = read_head_raw(repo_root)
    if raw.startswith("ref: "):
        ref = raw[5:].strip()
        branch = ref[len("refs/heads/") :] if ref.startswith("refs/heads/") else ref
        commit_hash = read_ref_file(repo_root, ref)
        return branch, commit_hash, False
    return None, raw or None, True


def set_head_symbolic(repo_root: str, branch: str) -> None:
    head_path = os.path.join(repo_root, ".tree", "HEAD")
    write_atomic(head_path, f"ref: refs/heads/{branch}\n", mode="w")


def set_head_detached(repo_root: str, commit_hash: str) -> None:
    head_path = os.path.join(repo_root, ".tree", "HEAD")
    write_atomic(head_path, commit_hash + "\n", mode="w")


def _ref_filepath(repo_root: str, ref: str) -> str:
    clean = ref.strip().replace("\\", "/").lstrip("/")
    if ".." in clean.split("/"):
        raise ValueError(f"Invalid ref name: {ref}")
    return os.path.join(repo_root, ".tree", *clean.split("/"))


def read_ref_file(repo_root: str, ref: str) -> str | None:
    path = _ref_filepath(repo_root, ref)
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        val = f.read().strip()
    return val or None


def write_ref_file(repo_root: str, ref: str, commit_hash: str) -> None:
    path = _ref_filepath(repo_root, ref)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomic(path, commit_hash + "\n", mode="w")


def delete_ref_file(repo_root: str, ref: str) -> bool:
    path = _ref_filepath(repo_root, ref)
    if os.path.isfile(path):
        os.remove(path)
        return True
    return False


def list_branches(repo_root: str) -> list[str]:
    heads_dir = os.path.join(repo_root, ".tree", "refs", "heads")
    if not os.path.isdir(heads_dir):
        return []
    branches = []
    for cur_root, _, files in os.walk(heads_dir):
        for fn in files:
            full = os.path.join(cur_root, fn)
            rel = os.path.relpath(full, heads_dir).replace("\\", "/")
            branches.append(rel)
    return sorted(branches)


def list_tags(repo_root: str) -> list[str]:
    tags_dir = os.path.join(repo_root, ".tree", "refs", "tags")
    if not os.path.isdir(tags_dir):
        return []
    tags = []
    for cur_root, _, files in os.walk(tags_dir):
        for fn in files:
            full = os.path.join(cur_root, fn)
            rel = os.path.relpath(full, tags_dir).replace("\\", "/")
            tags.append(rel)
    return sorted(tags)


def load_index(repo_root: str) -> dict[str, dict]:
    _migrate_v1_if_needed(repo_root)
    idx_path = os.path.join(repo_root, ".tree", "index.json")
    if not os.path.isfile(idx_path):
        return {}
    with open(idx_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if "entries" in data and isinstance(data["entries"], dict):
        return data["entries"]
    return {
        normalize_rel_path(k): {"hash": v, "size": -1, "mtime_ns": 0, "mode": "100644"}
        for k, v in data.items()
    }


def save_index(repo_root: str, entries: dict[str, dict]) -> None:
    idx_path = os.path.join(repo_root, ".tree", "index.json")
    payload = {"version": 2, "entries": dict(sorted(entries.items()))}
    write_atomic(idx_path, json.dumps(payload, indent=2) + "\n", mode="w")


def load_conflicts(repo_root: str) -> list[str]:
    p = os.path.join(repo_root, ".tree", "CONFLICTS.json")
    if not os.path.isfile(p):
        return []
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        return sorted(set(data)) if isinstance(data, list) else []
    except Exception:
        return []


def save_conflicts(repo_root: str, conflicts: list[str]) -> None:
    p = os.path.join(repo_root, ".tree", "CONFLICTS.json")
    if not conflicts:
        if os.path.isfile(p):
            os.remove(p)
    else:
        write_atomic(p, json.dumps(sorted(set(conflicts)), indent=2) + "\n", mode="w")


def get_commit(repo_root: str, commit_hash: str) -> dict:
    _, data = read_json_object(repo_root, commit_hash)
    return data


def get_commit_tree(repo_root: str, commit_hash: str | None) -> dict[str, str]:
    if not commit_hash:
        return {}
    commit = get_commit(repo_root, commit_hash)
    return dict(commit.get("tree", {}))


def resolve_ref(repo_root: str, spec: str) -> str | None:
    """Resolve HEAD, branch, tag, ~N, ^, or abbreviated commit hash to full hash."""
    if not spec:
        return None
    spec = spec.strip()

    # Handle ~N and ^ chains
    m = re.match(r"^(.+?)([~^].*)$", spec)
    base_spec = spec
    modifiers = ""
    if m and not spec.startswith("refs/"):
        base_spec, modifiers = m.group(1), m.group(2)

    resolved = _resolve_base_ref(repo_root, base_spec)
    if not resolved or not modifiers:
        return resolved

    cur = resolved
    idx = 0
    while idx < len(modifiers):
        ch = modifiers[idx]
        if ch == "^":
            num = 1
            j = idx + 1
            while j < len(modifiers) and modifiers[j].isdigit():
                j += 1
            if j > idx + 1:
                num = int(modifiers[idx + 1 : j])
            idx = j
            commit = get_commit(repo_root, cur)
            parents = commit.get("parents") or ([commit["parent"]] if commit.get("parent") else [])
            if num < 1 or num > len(parents):
                return None
            cur = parents[num - 1]
        elif ch == "~":
            num = 1
            j = idx + 1
            while j < len(modifiers) and modifiers[j].isdigit():
                j += 1
            if j > idx + 1:
                num = int(modifiers[idx + 1 : j])
            idx = j
            for _ in range(num):
                commit = get_commit(repo_root, cur)
                parents = commit.get("parents") or ([commit["parent"]] if commit.get("parent") else [])
                if not parents:
                    return None
                cur = parents[0]
        else:
            return None
    return cur


def _resolve_base_ref(repo_root: str, spec: str) -> str | None:
    if spec == "HEAD":
        _, h, _ = get_head_state(repo_root)
        return h

    for prefix in ("", "refs/", "refs/heads/", "refs/tags/", "refs/remotes/"):
        candidate = read_ref_file(repo_root, prefix + spec)
        if candidate:
            # Dereference annotated tag if needed
            if prefix == "refs/tags/" or (spec.startswith("refs/tags/")):
                try:
                    otype, obj = read_json_object(repo_root, candidate)
                    if otype == "tag" and "target" in obj:
                        return obj["target"]
                except Exception:
                    pass
            return candidate

    # Dereference annotated tag when matched directly
    if object_exists(repo_root, spec):
        return spec

    # Abbreviated hash lookup (4+ hex chars)
    if re.fullmatch(r"[0-9a-fA-F]{4,64}", spec):
        low = spec.lower()
        matches: list[str] = []
        fanout = os.path.join(repo_root, ".tree", "objects", low[:2])
        if os.path.isdir(fanout):
            for fn in os.listdir(fanout):
                full = low[:2] + fn
                if full.startswith(low):
                    matches.append(full)
        # Also check legacy flat objects
        obj_dir = os.path.join(repo_root, ".tree", "objects")
        if os.path.isdir(obj_dir):
            for fn in os.listdir(obj_dir):
                if len(fn) in (40, 64) and fn.startswith(low):
                    matches.append(fn)
        if len(matches) == 1:
            return matches[0]
    return None


def create_commit_object(
    repo_root: str,
    tree_map: dict[str, str],
    message: str,
    parents: list[str],
    author: str | None = None,
    email: str | None = None,
    timestamp: str | None = None,
) -> str:
    """Create and store a commit object, returning its SHA-256 hash."""
    if not author or not email:
        cfg_name, cfg_email = get_author_identity(repo_root)
        author = author or cfg_name
        email = email or cfg_email

    ts = timestamp or datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    payload = {
        "tree": dict(sorted(tree_map.items())),
        "parents": list(parents),
        "parent": parents[0] if parents else None,
        "author": author,
        "email": email,
        "timestamp": ts,
        "message": message,
    }
    return write_json_object(repo_root, "commit", payload)


def update_head_and_branch(repo_root: str, commit_hash: str, reflog_msg: str) -> None:
    """Advance current branch (or detached HEAD) to commit_hash and append reflog."""
    branch, old_hash, detached = get_head_state(repo_root)
    if detached or not branch:
        set_head_detached(repo_root, commit_hash)
    else:
        write_ref_file(repo_root, f"refs/heads/{branch}", commit_hash)
        append_reflog(repo_root, f"refs/heads/{branch}", old_hash, commit_hash, reflog_msg)
    append_reflog(repo_root, "HEAD", old_hash, commit_hash, reflog_msg)


def append_reflog(
    repo_root: str, ref: str, old_hash: str | None, new_hash: str, message: str
) -> None:
    log_path = os.path.join(repo_root, ".tree", "logs", *ref.split("/"))
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    name, email = get_author_identity(repo_root)
    ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    old_s = old_hash or ("0" * 64)
    line = f"{old_s} {new_hash} {name} <{email}> {ts}\t{message.replace(chr(10), ' ')}\n"
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(line)


def read_reflog(repo_root: str, ref: str = "HEAD", limit: int = 20) -> list[str]:
    log_path = os.path.join(repo_root, ".tree", "logs", *ref.split("/"))
    if not os.path.isfile(log_path):
        return []
    with open(log_path, "r", encoding="utf-8") as f:
        lines = [ln.rstrip("\n") for ln in f if ln.strip()]
    return list(reversed(lines[-limit:]))


def walk_working_tree(
    repo_root: str, matcher: IgnoreMatcher, include_ignored: bool = False
) -> tuple[dict[str, str], list[str]]:
    """Return ({rel_path: full_path}, ignored_rel_paths) from the working tree."""
    tracked_on_disk: dict[str, str] = {}
    ignored_paths: list[str] = []

    for cur_root, dirs, files in os.walk(repo_root):
        kept_dirs = []
        for d in sorted(dirs):
            full_d = os.path.join(cur_root, d)
            rel_d = os.path.relpath(full_d, repo_root).replace("\\", "/")
            if d in (".tree", ".git"):
                continue
            if matcher.is_ignored(rel_d, is_dir=True):
                if include_ignored:
                    ignored_paths.append(rel_d + "/")
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs

        for fn in sorted(files):
            full_f = os.path.join(cur_root, fn)
            rel_f = os.path.relpath(full_f, repo_root).replace("\\", "/")
            if matcher.is_ignored(rel_f, is_dir=False):
                if include_ignored:
                    ignored_paths.append(rel_f)
                continue
            tracked_on_disk[rel_f] = full_f

    return tracked_on_disk, ignored_paths


def compute_working_hash(filepath: str, index_entry: dict | None, use_legacy_sha1: bool = False) -> tuple[str, int, int]:
    """Use stat cache when possible; otherwise stream-hash file content."""
    st = os.stat(filepath)
    size = st.st_size
    mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000))
    if (
        index_entry
        and index_entry.get("size") == size
        and index_entry.get("mtime_ns") == mtime_ns
        and index_entry.get("hash")
    ):
        return index_entry["hash"], size, mtime_ns
    if use_legacy_sha1:
        import hashlib

        sha = hashlib.sha1()
        with open(filepath, "rb") as f:
            while chunk := f.read(65536):
                sha.update(chunk)
        return sha.hexdigest(), size, mtime_ns
    return hash_file_blob(filepath), size, mtime_ns


def get_repo_status(repo_root: str, include_ignored: bool = False) -> RepoStatus:
    """Compute complete Git-accurate working tree and index status."""
    branch, head_commit, detached = get_head_state(repo_root)
    head_tree = get_commit_tree(repo_root, head_commit)
    index = load_index(repo_root)
    conflicts = load_conflicts(repo_root)
    matcher = IgnoreMatcher(repo_root)

    working_files, ignored = walk_working_tree(repo_root, matcher, include_ignored=include_ignored)

    staged: dict[str, str] = {}
    for path, entry in index.items():
        if path not in head_tree:
            staged[path] = "new file"
        elif entry["hash"] != head_tree[path]:
            staged[path] = "modified"
    for path in head_tree:
        if path not in index:
            staged[path] = "deleted"

    unstaged: dict[str, str] = {}
    untracked: list[str] = []

    # Check tracked index entries against working tree
    for path, entry in index.items():
        full = os.path.join(repo_root, *path.split("/"))
        if not os.path.isfile(full):
            unstaged[path] = "deleted"
        else:
            is_legacy = len(entry.get("hash", "")) == 40
            w_hash, _, _ = compute_working_hash(full, entry, use_legacy_sha1=is_legacy)
            if w_hash != entry["hash"]:
                unstaged[path] = "modified"

    # Any non-ignored file on disk not in index is untracked
    for path in working_files:
        if path not in index:
            untracked.append(path)

    return RepoStatus(
        branch=branch or (head_commit[:7] if head_commit else "HEAD"),
        head_commit=head_commit,
        detached=detached,
        staged=dict(sorted(staged.items())),
        unstaged=dict(sorted(unstaged.items())),
        untracked=sorted(untracked),
        ignored=sorted(ignored),
        conflicts=conflicts,
    )


def stage_disk_file(repo_root: str, index: dict[str, dict], rel_path: str) -> None:
    """Hash, store blob, and update index entry with stat cache."""
    full_path = safe_repo_path(repo_root, rel_path)
    st = os.stat(full_path)
    mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000))
    blob_hash = write_blob_from_file(repo_root, full_path)
    index[rel_path] = {
        "hash": blob_hash,
        "size": st.st_size,
        "mtime_ns": mtime_ns,
        "mode": "100644",
    }


def materialize_tree(repo_root: str, target_tree: dict[str, str], current_tracked: set[str]) -> None:
    """Update working directory files to match target_tree, removing deleted tracked files."""
    # Remove files that were tracked in current state but absent in target_tree
    for rel in sorted(current_tracked - set(target_tree.keys())):
        full = safe_repo_path(repo_root, rel)
        if os.path.isfile(full):
            os.remove(full)
        # Clean empty parent directories up to repo_root
        parent = os.path.dirname(full)
        while parent != os.path.abspath(repo_root):
            try:
                if not os.listdir(parent):
                    os.rmdir(parent)
                    parent = os.path.dirname(parent)
                else:
                    break
            except OSError:
                break

    new_index: dict[str, dict] = {}
    for rel, blob_hash in sorted(target_tree.items()):
        full = safe_repo_path(repo_root, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        _, content = read_object(repo_root, blob_hash)
        write_atomic(full, content, mode="wb")
        st = os.stat(full)
        mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000))
        new_index[rel] = {
            "hash": blob_hash,
            "size": st.st_size,
            "mtime_ns": mtime_ns,
            "mode": "100644",
        }
    with RepoLock(repo_root):
        save_index(repo_root, new_index)
