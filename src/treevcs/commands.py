"""Complete Git-compatible CLI command implementations for TreeVCS."""

import json
import os
import re
import shlex
import shutil
import sys

from . import __APP_NAME__, __AUTHOR__, __LICENSE__, __URL__, __VERSION__
from .config import (
    get_author_identity,
    get_config_value,
    list_config,
    set_config_value,
    unset_config_value,
)
from .crypto import (
    normalize_rel_path,
    object_exists,
    read_json_object,
    read_object,
    safe_repo_path,
    verify_object_store,
    write_blob_from_file,
    write_json_object,
    write_object,
)
from .diff_merge import (
    compute_diff_stats,
    find_merge_base,
    is_ancestor,
    render_unified_diff,
    three_way_merge_trees,
)
from .github_bridge import (
    ensure_git_shadow,
    ensure_tree_synced_before_push,
    import_workspace_into_tree,
    list_remotes,
    run_interactive_git_transport,
    sync_git_branch,
    sync_git_checkout,
    sync_git_commit,
    sync_git_index,
    sync_git_remote,
    sync_git_rm,
    sync_git_tag,
)
from .ignore import IgnoreMatcher, export_git_excludes
from .lock import RepoLock, write_atomic
from .objects import (
    RepoNotFoundError,
    append_reflog,
    create_commit_object,
    delete_ref_file,
    find_repo_root,
    get_commit,
    get_commit_tree,
    get_head_state,
    get_repo_status,
    init_repository,
    list_branches,
    list_tags,
    load_conflicts,
    load_index,
    materialize_tree,
    read_ref_file,
    read_reflog,
    resolve_ref,
    save_conflicts,
    save_index,
    set_head_detached,
    set_head_symbolic,
    stage_disk_file,
    update_head_and_branch,
    walk_working_tree,
    write_ref_file,
)
from .ui import Color, render_directory_tree, should_use_color


def _color_for(repo_root: str | None = None) -> Color:
    setting = get_config_value("color.ui", repo_root=repo_root) or "auto"
    return Color(should_use_color(setting))


def _to_repo_rel(repo_root: str, user_path: str) -> str:
    """Convert a user-provided path (relative to cwd) into a normalized repo-relative POSIX path."""
    if os.path.isabs(user_path):
        abs_p = os.path.abspath(user_path)
    else:
        abs_p = os.path.abspath(os.path.join(os.getcwd(), user_path))
    root_real = os.path.realpath(repo_root)
    cand_real = os.path.realpath(abs_p)
    if cand_real == root_real:
        return ""
    if not cand_real.startswith(root_real + os.sep):
        raise ValueError(f"Path '{user_path}' is outside repository '{repo_root}'")
    return os.path.relpath(cand_real, root_real).replace("\\", "/")


def _matches_pathspec(rel_path: str, specs: list[str]) -> bool:
    if not specs:
        return True
    for s in specs:
        if s == "" or s == ".":
            return True
        if rel_path == s or rel_path.startswith(s + "/"):
            return True
    return False


# ---------------------------------------------------------------------------
# Basic / Setup Commands
# ---------------------------------------------------------------------------


def cmd_version() -> int:
    print(f"tree version {__VERSION__} ({__APP_NAME__} by {__AUTHOR__})")
    return 0


def cmd_help() -> int:
    print(f"{__APP_NAME__} v{__VERSION__} — Built and licensed by {__AUTHOR__}")
    print(f"Website: {__URL__}\n")
    print("usage: tree [--version] [--help] <command> [<args>]\n")
    print("Start a working area:")
    print("  init        Create an empty Tree repository or reinitialize an existing one")
    print("  clone       Clone a GitHub/Git repository into a new Tree-tracked directory")
    print("\nWork on the current change:")
    print("  add         Add file contents to the staging index (supports -A, -u, -f, -n)")
    print("  mv          Move or rename a file or directory")
    print("  restore     Restore working tree files or unstage (--staged)")
    print("  rm          Remove files from the working tree and/or index (--cached)")
    print("  clean       Remove untracked files from the working tree (-n, -f, -d, -x)")
    print("\nExamine history and state:")
    print("  status      Show working tree status (-s, -b, --ignored, --json)")
    print("  diff        Show changes between commits, index, and working tree (--staged, --stat)")
    print("  log         Show commit logs (-n, --oneline, --stat, --all)")
    print("  show        Show commit details, diff, or object at <rev>:<path>")
    print("  grep        Search tracked files matching a pattern (-n, -i)")
    print("  ls-files    List tracked, untracked, or ignored files")
    print("  check-ignore Debug .treeignore rules (-v)")
    print("  tree / view Display visual directory tree with file status badges")
    print("\nGrow, mark, and tweak history:")
    print("  branch      List, create, rename, or delete branches")
    print("  checkout    Switch branches or restore working tree files (-b)")
    print("  switch      Switch branches (-c)")
    print("  commit      Record changes to the repository (-m, -a, --amend, --allow-empty)")
    print("  merge       Join development histories together (--no-ff, --abort, --continue)")
    print("  cherry-pick Apply changes from an existing commit")
    print("  reset       Reset HEAD, index, or working tree (--soft, --mixed, --hard)")
    print("  stash       Stash dirty working directory changes (push, pop, apply, list, drop)")
    print("  tag         Create, list, or delete tags (-a, -m, -d)")
    print("  reflog      Show history of HEAD movements")
    print("\nCollaborate (GitHub / Git Transport — No API Key Required):")
    print("  remote      Manage remote repositories (add, remove, set-url, -v)")
    print("  fetch       Download objects and refs from remote repository")
    print("  pull        Fetch from and integrate with remote repository")
    print("  push        Upload local branch commits and tags to GitHub/remote (-u, -f, --tags)")
    print("\nConfiguration, Integrity & Shell:")
    print("  config      Get and set repository or global options (--global, --local, --list)")
    print("  rev-parse   Resolve repository root, branch names, and commit hashes")
    print("  verify/fsck Verify SHA-256 cryptographic integrity of all repository objects")
    print("  audit       Full repository health, SHA-256 Merkle & lockfile audit (--json)")
    print("  checkpoint  Zero-pollution AI/dev workspace checkpoints (save, list, restore)")
    print("  shell       Launch interactive 'tree>' CLI shell")
    return 0


def cmd_init(args: list[str]) -> int:
    target = "."
    default_branch = None
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-b", "--initial-branch") and i + 1 < len(args):
            default_branch = args[i + 1]
            i += 2
        elif a.startswith("--initial-branch="):
            default_branch = a.split("=", 1)[1]
            i += 1
        elif not a.startswith("-"):
            target = a
            i += 1
        else:
            print(f"error: unknown option '{a}'")
            return 1

    repo_root, reinit = init_repository(target, default_branch=default_branch)
    # Only initialize .git if it doesn't exist yet; otherwise preserve existing .git and sync excludes
    ensure_git_shadow(repo_root)
    tree_path = os.path.join(repo_root, ".tree")
    if reinit:
        print(f"Reinitialized existing Tree repository in {tree_path}")
    else:
        print(f"Initialized empty Tree repository in {tree_path}")
    return 0


def cmd_clone(args: list[str]) -> int:
    if not args or args[0] in ("-h", "--help"):
        print("usage: tree clone <repository-url> [<directory>]")
        return 1 if not args else 0

    url = args[0]
    target_dir = args[1] if len(args) > 1 and not args[1].startswith("-") else None
    git_args = ["clone", *args]
    rc = run_interactive_git_transport(git_args, cwd=os.getcwd())
    if rc != 0:
        return rc

    if not target_dir:
        base = url.rstrip("/").rsplit("/", 1)[-1]
        if base.endswith(".git"):
            base = base[:-4]
        target_dir = base or "repo"

    dest = os.path.abspath(target_dir)
    if os.path.isdir(dest):
        import_workspace_into_tree(dest, commit_message=f"Cloned from {url}")
        print(f"TreeVCS initialized in {os.path.join(dest, '.tree')}")
    return 0


def cmd_config(args: list[str]) -> int:
    scope = None
    do_list = False
    do_unset = False
    do_get = False
    positional: list[str] = []

    for a in args:
        if a == "--global":
            scope = "global"
        elif a == "--local":
            scope = "local"
        elif a in ("--list", "-l"):
            do_list = True
        elif a == "--unset":
            do_unset = True
        elif a == "--get":
            do_get = True
        elif a in ("-h", "--help"):
            print("usage: tree config [--global | --local] [--list | --unset] [<key> [<value>]]")
            return 0
        else:
            positional.append(a)

    repo_root = None
    try:
        repo_root = find_repo_root()
    except RepoNotFoundError:
        pass

    if do_list:
        for k, v in list_config(repo_root=repo_root, scope=scope):
            print(f"{k}={v}")
        return 0

    if not positional:
        print("usage: tree config [--global | --local] [--list | --unset] [<key> [<value>]]")
        return 1

    key = positional[0]
    if do_unset:
        target_scope = scope or ("local" if repo_root else "global")
        ok = unset_config_value(key, repo_root=repo_root, scope=target_scope)
        return 0 if ok else 1

    if len(positional) == 1 or do_get:
        val = get_config_value(key, repo_root=repo_root, scope=scope)
        if val is None:
            return 1
        print(val)
        return 0

    value = positional[1]
    target_scope = scope or ("local" if repo_root else "global")
    try:
        set_config_value(key, value, repo_root=repo_root, scope=target_scope)
    except RuntimeError as exc:
        print(f"fatal: {exc}")
        return 128

    if repo_root and key in ("user.name", "user.email"):
        ensure_git_shadow(repo_root)
    return 0


# ---------------------------------------------------------------------------
# Status, Add, Rm, Mv, Restore, Reset, Clean
# ---------------------------------------------------------------------------


def cmd_status(args: list[str]) -> int:
    short = False
    show_branch = False
    include_ignored = False
    as_json = False
    for a in args:
        if a in ("-s", "--short", "--porcelain"):
            short = True
        elif a in ("-b", "--branch"):
            show_branch = True
        elif a == "--ignored":
            include_ignored = True
        elif a == "--json":
            as_json = True
        elif a in ("-h", "--help"):
            print("usage: tree status [-s | --short] [-b | --branch] [--ignored] [--json]")
            return 0
        else:
            print(f"error: unknown option '{a}'")
            return 1

    repo_root = find_repo_root()
    st = get_repo_status(repo_root, include_ignored=include_ignored)
    c = _color_for(repo_root)

    if as_json:
        print(
            json.dumps(
                {
                    "branch": st.branch,
                    "head": st.head_commit,
                    "detached": st.detached,
                    "staged": st.staged,
                    "unstaged": st.unstaged,
                    "untracked": st.untracked,
                    "conflicts": st.conflicts,
                    "ignored": st.ignored,
                },
                indent=2,
            )
        )
        return 0

    if short:
        if show_branch:
            lbl = f"HEAD detached at {st.branch}" if st.detached else st.branch
            print(f"## {lbl}")
        all_paths = sorted(set(st.staged) | set(st.unstaged) | set(st.conflicts))
        code_map = {"new file": "A", "modified": "M", "deleted": "D"}
        for p in all_paths:
            if p in st.conflicts:
                print(f"{c.red('UU')} {p}")
                continue
            x = code_map.get(st.staged.get(p, ""), " ")
            y = code_map.get(st.unstaged.get(p, ""), " ")
            print(f"{c.green(x)}{c.red(y)} {p}")
        for p in st.untracked:
            print(f"{c.red('??')} {p}")
        if include_ignored:
            for p in st.ignored:
                print(f"{c.dim('!!')} {p}")
        return 0

    if st.detached:
        print(f"HEAD detached at {c.cyan(st.branch)}")
    else:
        print(f"On branch {c.cyan(st.branch)}")
    if not st.head_commit:
        print("\nNo commits yet")

    if st.conflicts:
        print("\nUnmerged paths:")
        print('  (use "tree add <file>..." to mark resolution)')
        for p in st.conflicts:
            print(f"\t{c.red('both modified:   ' + p)}")

    if st.staged:
        print("\nChanges to be committed:")
        print('  (use "tree restore --staged <file>..." to unstage)')
        for p, kind in st.staged.items():
            label = f"{kind + ':':<13}{p}"
            print(f"\t{c.green(label)}")

    if st.unstaged:
        print("\nChanges not staged for commit:")
        print('  (use "tree add <file>..." to update what will be committed)')
        print('  (use "tree restore <file>..." to discard changes)')
        for p, kind in st.unstaged.items():
            label = f"{kind + ':':<13}{p}"
            print(f"\t{c.red(label)}")

    if st.untracked:
        print("\nUntracked files:")
        print('  (use "tree add <file>..." to include in what will be committed)')
        for p in st.untracked:
            print(f"\t{c.red(p)}")

    if include_ignored and st.ignored:
        print("\nIgnored files:")
        for p in st.ignored:
            print(f"\t{c.dim(p)}")

    if not st.conflicts and not st.staged and not st.unstaged and not st.untracked:
        print("\nnothing to commit, working tree clean")
    return 0


def cmd_add(args: list[str]) -> int:
    stage_all = False
    update_only = False
    force = False
    dry_run = False
    targets: list[str] = []

    for a in args:
        if a in ("-A", "--all"):
            stage_all = True
        elif a in ("-u", "--update"):
            update_only = True
        elif a in ("-f", "--force"):
            force = True
        elif a in ("-n", "--dry-run"):
            dry_run = True
        elif a in ("-h", "--help"):
            print("usage: tree add [-A | --all] [-u | --update] [-f | --force] [-n | --dry-run] [<pathspec>...]")
            return 0
        else:
            targets.append(a)

    if not targets and not stage_all and not update_only:
        print("Nothing specified, nothing added.\nMaybe you wanted to say 'tree add .'?")
        return 1

    repo_root = find_repo_root()
    matcher = IgnoreMatcher(repo_root)
    working_files, _ = walk_working_tree(repo_root, matcher)

    with RepoLock(repo_root):
        index = load_index(repo_root)
        conflicts = set(load_conflicts(repo_root))
        to_stage: list[str] = []
        to_remove: list[str] = []

        if stage_all or (targets == ["."]):
            # Stage all non-ignored files on disk + remove tracked files deleted from disk
            rel_cwd = _to_repo_rel(repo_root, ".")
            scope_specs = [] if stage_all or not rel_cwd else [rel_cwd]
            for rel in sorted(working_files):
                if _matches_pathspec(rel, scope_specs):
                    to_stage.append(rel)
            for rel in sorted(list(index.keys())):
                if _matches_pathspec(rel, scope_specs):
                    full = os.path.join(repo_root, *rel.split("/"))
                    if not os.path.isfile(full):
                        to_remove.append(rel)
        elif update_only:
            rel_specs = [_to_repo_rel(repo_root, t) for t in targets] if targets else []
            for rel in sorted(list(index.keys())):
                if _matches_pathspec(rel, rel_specs):
                    full = os.path.join(repo_root, *rel.split("/"))
                    if os.path.isfile(full):
                        to_stage.append(rel)
                    else:
                        to_remove.append(rel)
        else:
            for t in targets:
                try:
                    rel = _to_repo_rel(repo_root, t)
                except ValueError as exc:
                    print(f"fatal: {exc}")
                    return 128

                if rel == "":
                    to_stage.extend(sorted(working_files.keys()))
                    for idx_rel in sorted(index.keys()):
                        if not os.path.isfile(os.path.join(repo_root, *idx_rel.split("/"))):
                            to_remove.append(idx_rel)
                    continue

                abs_t = os.path.join(repo_root, *rel.split("/"))
                if os.path.isdir(abs_t):
                    for wf in sorted(working_files):
                        if wf.startswith(rel + "/"):
                            to_stage.append(wf)
                    for idx_rel in sorted(index.keys()):
                        if idx_rel.startswith(rel + "/") and not os.path.isfile(
                            os.path.join(repo_root, *idx_rel.split("/"))
                        ):
                            to_remove.append(idx_rel)
                elif os.path.isfile(abs_t):
                    if matcher.is_ignored(rel, is_dir=False) and not force and rel not in index:
                        print(f"The following path is ignored by .treeignore:\n{rel}")
                        print("Use -f if you really want to add it.")
                        return 1
                    to_stage.append(rel)
                elif rel in index:
                    to_remove.append(rel)
                else:
                    # Try glob match against working files
                    import fnmatch

                    matched = [wf for wf in sorted(working_files) if fnmatch.fnmatch(wf, rel)]
                    if matched:
                        to_stage.extend(matched)
                    else:
                        print(f"fatal: pathspec '{t}' did not match any files")
                        return 128

        to_stage = sorted(set(to_stage))
        to_remove = sorted(set(to_remove))

        if dry_run:
            for p in to_stage:
                print(f"add '{p}'")
            for p in to_remove:
                print(f"remove '{p}'")
            return 0

        for p in to_stage:
            stage_disk_file(repo_root, index, p)
            conflicts.discard(p)
        for p in to_remove:
            index.pop(p, None)
            conflicts.discard(p)

        save_index(repo_root, index)
        save_conflicts(repo_root, sorted(conflicts))

    if stage_all or targets == ["."]:
        sync_git_index(repo_root, stage_all=True)
    else:
        if to_stage:
            sync_git_index(repo_root, paths=to_stage)
        if to_remove:
            sync_git_rm(repo_root, to_remove, cached=True)
    return 0


def cmd_rm(args: list[str]) -> int:
    cached = False
    recursive = False
    force = False
    paths: list[str] = []
    for a in args:
        if a == "--cached":
            cached = True
        elif a == "-r":
            recursive = True
        elif a in ("-f", "--force"):
            force = True
        elif a in ("-h", "--help"):
            print("usage: tree rm [--cached] [-r] [-f] <file>...")
            return 0
        else:
            paths.append(a)

    if not paths:
        print("usage: tree rm [--cached] [-r] [-f] <file>...")
        return 1

    repo_root = find_repo_root()
    with RepoLock(repo_root):
        index = load_index(repo_root)
        to_remove: list[str] = []
        for t in paths:
            rel = _to_repo_rel(repo_root, t)
            abs_p = safe_repo_path(repo_root, rel)
            if os.path.isdir(abs_p) and not recursive:
                print(f"fatal: not removing '{t}' recursively without -r")
                return 128
            matched = [p for p in index if p == rel or (recursive and p.startswith(rel + "/"))]
            if not matched:
                print(f"fatal: pathspec '{t}' did not match any files")
                return 128
            to_remove.extend(matched)

        to_remove = sorted(set(to_remove))
        if not cached and not force:
            st = get_repo_status(repo_root)
            for p in to_remove:
                if p in st.staged or p in st.unstaged:
                    print(f"error: the following file has local changes:\n    {p}\n(use --cached or -f)")
                    return 1

        for p in to_remove:
            index.pop(p, None)
            if not cached:
                full = safe_repo_path(repo_root, p)
                if os.path.isfile(full):
                    os.remove(full)
                    print(f"rm '{p}'")
            else:
                print(f"rm '{p}' (cached)")
        save_index(repo_root, index)

    sync_git_rm(repo_root, to_remove, cached=cached)
    return 0


def cmd_mv(args: list[str]) -> int:
    force = False
    pos: list[str] = []
    for a in args:
        if a in ("-f", "--force"):
            force = True
        elif a in ("-h", "--help"):
            print("usage: tree mv [-f] <source> <destination>")
            return 0
        else:
            pos.append(a)

    if len(pos) != 2:
        print("usage: tree mv [-f] <source> <destination>")
        return 1

    repo_root = find_repo_root()
    src_rel = _to_repo_rel(repo_root, pos[0])
    dst_rel = _to_repo_rel(repo_root, pos[1])
    src_abs = safe_repo_path(repo_root, src_rel)
    dst_abs = safe_repo_path(repo_root, dst_rel)

    if not os.path.exists(src_abs):
        print(f"fatal: bad source, source={pos[0]}, destination={pos[1]}")
        return 128
    if os.path.isdir(dst_abs):
        dst_rel = normalize_rel_path(dst_rel + "/" + os.path.basename(src_rel))
        dst_abs = safe_repo_path(repo_root, dst_rel)
    if os.path.exists(dst_abs) and not force:
        print(f"fatal: destination exists, source={pos[0]}, destination={pos[1]}")
        return 128

    with RepoLock(repo_root):
        index = load_index(repo_root)
        os.makedirs(os.path.dirname(dst_abs), exist_ok=True)
        shutil.move(src_abs, dst_abs)

        if os.path.isdir(dst_abs):
            old_prefix = src_rel + "/"
            moved = [p for p in list(index.keys()) if p.startswith(old_prefix)]
            for old_p in moved:
                new_p = dst_rel + "/" + old_p[len(old_prefix) :]
                entry = index.pop(old_p)
                index[new_p] = entry
        else:
            if src_rel in index:
                index.pop(src_rel)
            stage_disk_file(repo_root, index, dst_rel)
        save_index(repo_root, index)

    sync_git_index(repo_root, stage_all=True)
    return 0


def cmd_restore(args: list[str]) -> int:
    staged = False
    source_ref = None
    paths: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-S", "--staged"):
            staged = True
        elif a.startswith("--source="):
            source_ref = a.split("=", 1)[1]
        elif a == "--source" and i + 1 < len(args):
            source_ref = args[i + 1]
            i += 1
        elif a == "--":
            paths.extend(args[i + 1 :])
            break
        elif a in ("-h", "--help"):
            print("usage: tree restore [--staged] [--source=<commit>] <file>...")
            return 0
        else:
            paths.append(a)
        i += 1

    if not paths:
        print("fatal: you must specify path(s) to restore")
        return 128

    repo_root = find_repo_root()
    _, head_commit, _ = get_head_state(repo_root)
    src_commit = resolve_ref(repo_root, source_ref) if source_ref else head_commit
    if source_ref and not src_commit:
        print(f"fatal: invalid reference: {source_ref}")
        return 128
    src_tree = get_commit_tree(repo_root, src_commit)

    with RepoLock(repo_root):
        index = load_index(repo_root)
        specs = [_to_repo_rel(repo_root, p) for p in paths]
        if staged:
            candidates = sorted(set(index.keys()) | set(src_tree.keys()))
            matched = [p for p in candidates if _matches_pathspec(p, specs)]
            if not matched:
                print(f"error: pathspec did not match any file(s) known to tree")
                return 1
            for p in matched:
                if p in src_tree:
                    index[p] = {"hash": src_tree[p], "size": -1, "mtime_ns": 0, "mode": "100644"}
                else:
                    index.pop(p, None)
            save_index(repo_root, index)
        else:
            pool = src_tree if source_ref else {k: v["hash"] for k, v in index.items()}
            matched = [p for p in sorted(pool.keys()) if _matches_pathspec(p, specs)]
            if not matched:
                print(f"error: pathspec did not match any file(s) known to tree")
                return 1
            for p in matched:
                full = safe_repo_path(repo_root, p)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                _, content = read_object(repo_root, pool[p])
                write_atomic(full, content, mode="wb")
    return 0


def cmd_reset(args: list[str]) -> int:
    mode = "mixed"
    target = None
    paths: list[str] = []
    seen_sep = False

    for a in args:
        if seen_sep:
            paths.append(a)
        elif a == "--":
            seen_sep = True
        elif a == "--soft":
            mode = "soft"
        elif a == "--mixed":
            mode = "mixed"
        elif a == "--hard":
            mode = "hard"
        elif a in ("-h", "--help"):
            print("usage: tree reset [--soft | --mixed | --hard] [<commit>]")
            print("   or: tree reset [--] <file>...")
            return 0
        elif not a.startswith("-") and target is None:
            # Distinguish between ref and path
            paths.append(a)
        else:
            paths.append(a)

    repo_root = find_repo_root()
    if len(paths) == 1 and not seen_sep:
        cand = resolve_ref(repo_root, paths[0])
        if cand:
            target = cand
            paths = []
    elif not paths:
        _, head_commit, _ = get_head_state(repo_root)
        target = head_commit

    if paths:
        return cmd_restore(["--staged", "--", *paths])

    if not target:
        print("fatal: failed to resolve reset target")
        return 128

    branch, old_commit, detached = get_head_state(repo_root)
    target_tree = get_commit_tree(repo_root, target)

    with RepoLock(repo_root):
        if detached or not branch:
            set_head_detached(repo_root, target)
        else:
            write_ref_file(repo_root, f"refs/heads/{branch}", target)
            append_reflog(repo_root, f"refs/heads/{branch}", old_commit, target, f"reset: moving to {target[:7]}")
        append_reflog(repo_root, "HEAD", old_commit, target, f"reset: moving to {target[:7]}")

        if mode == "mixed":
            new_idx = {
                k: {"hash": v, "size": -1, "mtime_ns": 0, "mode": "100644"}
                for k, v in target_tree.items()
            }
            save_index(repo_root, new_idx)
        elif mode == "hard":
            old_idx = load_index(repo_root)
            # Release lock before materialize_tree acquires lock
            pass

    if mode == "hard":
        old_idx = load_index(repo_root)
        materialize_tree(repo_root, target_tree, set(old_idx.keys()))
        save_conflicts(repo_root, [])

    c = get_commit(repo_root, target)
    first_line = c.get("message", "").splitlines()[0] if c.get("message") else ""
    print(f"HEAD is now at {target[:7]} {first_line}")
    return 0


def cmd_clean(args: list[str]) -> int:
    dry_run = False
    force = False
    dirs = False
    include_ignored = False
    for a in args:
        if "n" in a[1:] and a.startswith("-") and not a.startswith("--"):
            dry_run = True
        if "f" in a[1:] and a.startswith("-") and not a.startswith("--"):
            force = True
        if "d" in a[1:] and a.startswith("-") and not a.startswith("--"):
            dirs = True
        if "x" in a[1:] and a.startswith("-") and not a.startswith("--"):
            include_ignored = True
        if a in ("--dry-run",):
            dry_run = True
        elif a in ("--force",):
            force = True
        elif a in ("-h", "--help"):
            print("usage: tree clean [-n] [-f] [-d] [-x]")
            return 0

    if not dry_run and not force:
        print("fatal: clean refuses to delete untracked files without -f (or -n for dry-run)")
        return 128

    repo_root = find_repo_root()
    st = get_repo_status(repo_root, include_ignored=include_ignored)
    targets = list(st.untracked)
    if include_ignored:
        targets.extend(p for p in st.ignored if not p.endswith("/"))

    for rel in sorted(set(targets)):
        if rel == ".treeignore":
            continue
        full = safe_repo_path(repo_root, rel)
        if os.path.isfile(full):
            if dry_run:
                print(f"Would remove {rel}")
            else:
                os.remove(full)
                print(f"Removing {rel}")

    if dirs and not dry_run:
        for cur_root, subdirs, files in os.walk(repo_root, topdown=False):
            if ".tree" in cur_root.split(os.sep) or ".git" in cur_root.split(os.sep):
                continue
            if cur_root != repo_root and not os.listdir(cur_root):
                os.rmdir(cur_root)
    return 0


# ---------------------------------------------------------------------------
# Commit, Log, Show, Diff, Reflog
# ---------------------------------------------------------------------------


def cmd_commit(args: list[str]) -> int:
    messages: list[str] = []
    stage_tracked = False
    amend = False
    allow_empty = False

    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-m", "--message") and i + 1 < len(args):
            messages.append(args[i + 1])
            i += 2
        elif a.startswith("--message="):
            messages.append(a.split("=", 1)[1])
            i += 1
        elif a in ("-a", "--all"):
            stage_tracked = True
            i += 1
        elif a == "--amend":
            amend = True
            i += 1
        elif a == "--allow-empty":
            allow_empty = True
            i += 1
        elif a in ("-am", "-ma") and i + 1 < len(args):
            stage_tracked = True
            messages.append(args[i + 1])
            i += 2
        elif a in ("-h", "--help"):
            print('usage: tree commit [-a] [--amend] [--allow-empty] -m "<message>"')
            return 0
        elif not a.startswith("-") and not messages:
            messages.append(a)
            i += 1
        else:
            print(f"error: unknown or incomplete option '{a}'")
            return 1

    repo_root = find_repo_root()
    conflicts = load_conflicts(repo_root)
    if conflicts:
        print("error: Committing is not possible because you have unmerged files:")
        for cf in conflicts:
            print(f"  hint: fix conflicts in {cf} and run 'tree add {cf}'")
        return 1

    if stage_tracked:
        cmd_add(["-u"])

    with RepoLock(repo_root):
        branch, head_commit, detached = get_head_state(repo_root)
        index = load_index(repo_root)
        tree_map = {k: v["hash"] for k, v in index.items()}

        merge_head_path = os.path.join(repo_root, ".tree", "MERGE_HEAD")
        merge_msg_path = os.path.join(repo_root, ".tree", "MERGE_MSG")
        merge_parent = None
        if os.path.isfile(merge_head_path):
            with open(merge_head_path, "r", encoding="utf-8") as f:
                merge_parent = f.read().strip() or None
        if not messages and os.path.isfile(merge_msg_path):
            with open(merge_msg_path, "r", encoding="utf-8") as f:
                messages.append(f.read().strip())

        if not messages and amend and head_commit:
            prev = get_commit(repo_root, head_commit)
            messages.append(prev.get("message", ""))

        if not messages or not messages[0].strip():
            print('Aborting commit due to empty commit message. Use -m "<message>".')
            return 1

        full_msg = "\n\n".join(m.strip() for m in messages if m.strip())

        head_tree = get_commit_tree(repo_root, head_commit)
        if not allow_empty and not amend and not merge_parent and tree_map == head_tree:
            print("nothing to commit, working tree clean")
            return 1

        if amend and head_commit:
            prev_c = get_commit(repo_root, head_commit)
            parents = prev_c.get("parents") or ([prev_c["parent"]] if prev_c.get("parent") else [])
        else:
            parents = [p for p in (head_commit, merge_parent) if p]

        commit_hash = create_commit_object(repo_root, tree_map, full_msg, parents=parents)
        reflog_prefix = "commit (amend)" if amend else ("commit (initial)" if not head_commit else "commit")
        update_head_and_branch(repo_root, commit_hash, f"{reflog_prefix}: {full_msg.splitlines()[0]}")

        for tmp_p in (merge_head_path, merge_msg_path):
            if os.path.isfile(tmp_p):
                os.remove(tmp_p)

    sync_git_commit(repo_root, full_msg, amend=amend, allow_empty=allow_empty)
    branch_label = f"detached HEAD" if detached else (branch or "main")
    first_line = full_msg.splitlines()[0]
    root_tag = " (root-commit)" if not parents else ""
    print(f"[{branch_label}{root_tag} {commit_hash[:7]}] {first_line}")
    return 0


def _decorations_map(repo_root: str) -> dict[str, list[str]]:
    decs: dict[str, list[str]] = {}
    branch, head_commit, detached = get_head_state(repo_root)
    if head_commit:
        if detached:
            decs.setdefault(head_commit, []).append("HEAD")
        elif branch:
            decs.setdefault(head_commit, []).append(f"HEAD -> {branch}")
    for b in list_branches(repo_root):
        h = read_ref_file(repo_root, f"refs/heads/{b}")
        if h and (detached or b != branch):
            decs.setdefault(h, []).append(b)
    for t in list_tags(repo_root):
        h = resolve_ref(repo_root, f"refs/tags/{t}")
        if h:
            decs.setdefault(h, []).append(f"tag: {t}")
    return decs


def cmd_log(args: list[str]) -> int:
    limit = None
    oneline = False
    stat = False
    show_all = False
    rev = "HEAD"

    i = 0
    while i < len(args):
        a = args[i]
        if a == "-n" and i + 1 < len(args):
            limit = int(args[i + 1])
            i += 2
        elif a.startswith("-n") and a[2:].isdigit():
            limit = int(a[2:])
            i += 1
        elif a == "--oneline":
            oneline = True
            i += 1
        elif a == "--stat":
            stat = True
            i += 1
        elif a == "--all":
            show_all = True
            i += 1
        elif a in ("-h", "--help"):
            print("usage: tree log [-n <number>] [--oneline] [--stat] [--all] [<revision>]")
            return 0
        elif not a.startswith("-"):
            rev = a
            i += 1
        else:
            print(f"error: unknown option '{a}'")
            return 1

    repo_root = find_repo_root()
    c = _color_for(repo_root)
    decs = _decorations_map(repo_root)

    seeds: list[str] = []
    if show_all:
        for b in list_branches(repo_root):
            h = read_ref_file(repo_root, f"refs/heads/{b}")
            if h:
                seeds.append(h)
        _, hh, _ = get_head_state(repo_root)
        if hh:
            seeds.append(hh)
    else:
        resolved = resolve_ref(repo_root, rev)
        if not resolved:
            if rev == "HEAD":
                print("fatal: your current branch does not have any commits yet")
            else:
                print(f"fatal: bad revision '{rev}'")
            return 128
        seeds.append(resolved)

    # Collect reachable commits and order by timestamp descending (BFS/topo)
    visited: dict[str, dict] = {}
    queue = list(dict.fromkeys(seeds))
    while queue:
        cur = queue.pop(0)
        if cur in visited:
            continue
        try:
            data = get_commit(repo_root, cur)
        except Exception:
            continue
        visited[cur] = data
        parents = data.get("parents") or ([data["parent"]] if data.get("parent") else [])
        for p in parents:
            if p and p not in visited:
                queue.append(p)

    ordered = sorted(visited.items(), key=lambda kv: kv[1].get("timestamp", ""), reverse=True)
    if limit is not None:
        ordered = ordered[:limit]

    for chash, cdata in ordered:
        dec_list = decs.get(chash, [])
        dec_str = f" {c.cyan('(' + ', '.join(dec_list) + ')')}" if dec_list else ""
        msg = cdata.get("message", "")
        first_line = msg.splitlines()[0] if msg else ""

        if oneline:
            print(f"{c.yellow(chash[:7])}{dec_str} {first_line}")
        else:
            print(f"{c.yellow('commit ' + chash)}{dec_str}")
            author = cdata.get("author", "Unknown")
            email = cdata.get("email", "")
            if email:
                print(f"Author: {author} <{email}>")
            else:
                print(f"Author: {author}")
            print(f"Date:   {cdata.get('timestamp', '')}\n")
            for ln in msg.splitlines():
                print(f"    {ln}")
            print()

        if stat:
            parents = cdata.get("parents") or ([cdata["parent"]] if cdata.get("parent") else [])
            ptree = get_commit_tree(repo_root, parents[0]) if parents else {}
            ctree = cdata.get("tree", {})
            _print_diff_stat(repo_root, ptree, ctree, color=c)
            print()

    return 0


def _read_tree_blob(repo_root: str, tree_map: dict[str, str], rel: str) -> bytes | None:
    h = tree_map.get(rel)
    if not h:
        return None
    _, data = read_object(repo_root, h)
    return data


def _print_diff_stat(
    repo_root: str, old_tree: dict[str, str], new_tree: dict[str, str], color: Color
) -> None:
    all_paths = sorted(set(old_tree) | set(new_tree))
    changed = 0
    total_ins = 0
    total_dels = 0
    for p in all_paths:
        if old_tree.get(p) == new_tree.get(p):
            continue
        ob = _read_tree_blob(repo_root, old_tree, p)
        nb = _read_tree_blob(repo_root, new_tree, p)
        ins, dels, is_bin = compute_diff_stats(ob, nb)
        changed += 1
        total_ins += ins
        total_dels += dels
        if is_bin:
            print(f" {p} | Bin")
        else:
            plus = color.green("+" * min(ins, 30))
            minus = color.red("-" * min(dels, 30))
            print(f" {p:<35} | {ins + dels:4d} {plus}{minus}")
    print(f" {changed} file(s) changed, {total_ins} insertions(+), {total_dels} deletions(-)")


def cmd_diff(args: list[str]) -> int:
    staged = False
    stat_only = False
    name_only = False
    name_status = False
    revs: list[str] = []
    pathspecs: list[str] = []
    after_sep = False

    for a in args:
        if after_sep:
            pathspecs.append(a)
        elif a == "--":
            after_sep = True
        elif a in ("--staged", "--cached"):
            staged = True
        elif a == "--stat":
            stat_only = True
        elif a == "--name-only":
            name_only = True
        elif a == "--name-status":
            name_status = True
        elif a in ("-h", "--help"):
            print("usage: tree diff [--staged] [--stat] [--name-only] [<commit> [<commit>]] [-- <path>...]")
            return 0
        elif ".." in a and not a.startswith("-"):
            left, right = a.split("..", 1)
            revs.extend([left or "HEAD", right or "HEAD"])
        elif not a.startswith("-"):
            revs.append(a)
        else:
            print(f"error: unknown option '{a}'")
            return 1

    repo_root = find_repo_root()
    c = _color_for(repo_root)
    specs = [_to_repo_rel(repo_root, p) for p in pathspecs]

    # Determine left and right snapshots (bytes provider)
    if staged:
        _, head_commit, _ = get_head_state(repo_root)
        left_tree = get_commit_tree(repo_root, head_commit)
        right_tree = {k: v["hash"] for k, v in load_index(repo_root).items()}
        left_fn = lambda p: _read_tree_blob(repo_root, left_tree, p)
        right_fn = lambda p: _read_tree_blob(repo_root, right_tree, p)
        all_paths = sorted(set(left_tree) | set(right_tree))
    elif len(revs) >= 2:
        c1 = resolve_ref(repo_root, revs[0])
        c2 = resolve_ref(repo_root, revs[1])
        if not c1 or not c2:
            print("fatal: bad revision")
            return 128
        left_tree = get_commit_tree(repo_root, c1)
        right_tree = get_commit_tree(repo_root, c2)
        left_fn = lambda p: _read_tree_blob(repo_root, left_tree, p)
        right_fn = lambda p: _read_tree_blob(repo_root, right_tree, p)
        all_paths = sorted(set(left_tree) | set(right_tree))
    elif len(revs) == 1:
        c1 = resolve_ref(repo_root, revs[0])
        if not c1:
            # Could be a pathspec
            specs.append(_to_repo_rel(repo_root, revs[0]))
            index = load_index(repo_root)
            left_tree = {k: v["hash"] for k, v in index.items()}
            left_fn = lambda p: _read_tree_blob(repo_root, left_tree, p)
            right_fn = lambda p: _read_disk_bytes(repo_root, p)
            all_paths = sorted(left_tree.keys())
        else:
            left_tree = get_commit_tree(repo_root, c1)
            index = load_index(repo_root)
            left_fn = lambda p: _read_tree_blob(repo_root, left_tree, p)
            right_fn = lambda p: _read_disk_bytes(repo_root, p)
            all_paths = sorted(set(left_tree) | set(index.keys()))
    else:
        index = load_index(repo_root)
        left_tree = {k: v["hash"] for k, v in index.items()}
        left_fn = lambda p: _read_tree_blob(repo_root, left_tree, p)
        right_fn = lambda p: _read_disk_bytes(repo_root, p)
        all_paths = sorted(left_tree.keys())

    changed_paths = [p for p in all_paths if _matches_pathspec(p, specs) and left_fn(p) != right_fn(p)]

    if name_only:
        for p in changed_paths:
            print(p)
        return 0
    if name_status:
        for p in changed_paths:
            ob, nb = left_fn(p), right_fn(p)
            tag = "A" if ob is None else ("D" if nb is None else "M")
            print(f"{tag}\t{p}")
        return 0
    if stat_only:
        total_ins = total_dels = 0
        for p in changed_paths:
            ins, dels, is_bin = compute_diff_stats(left_fn(p), right_fn(p))
            total_ins += ins
            total_dels += dels
            if is_bin:
                print(f" {p} | Bin")
            else:
                print(f" {p:<35} | {ins + dels:4d} {c.green('+' * min(ins, 30))}{c.red('-' * min(dels, 30))}")
        print(f" {len(changed_paths)} file(s) changed, {total_ins} insertions(+), {total_dels} deletions(-)")
        return 0

    for p in changed_paths:
        for line in render_unified_diff(p, left_fn(p), right_fn(p), color=c):
            print(line)
    return 0


def _read_disk_bytes(repo_root: str, rel: str) -> bytes | None:
    full = os.path.join(repo_root, *rel.split("/"))
    if not os.path.isfile(full):
        return None
    with open(full, "rb") as f:
        return f.read()


def cmd_show(args: list[str]) -> int:
    stat_only = False
    spec = "HEAD"
    for a in args:
        if a == "--stat":
            stat_only = True
        elif a in ("-h", "--help"):
            print("usage: tree show [--stat] [<commit> | <commit>:<path>]")
            return 0
        elif not a.startswith("-"):
            spec = a

    repo_root = find_repo_root()
    c = _color_for(repo_root)

    if ":" in spec:
        rev_part, path_part = spec.split(":", 1)
        chash = resolve_ref(repo_root, rev_part or "HEAD")
        if not chash:
            print(f"fatal: bad revision '{rev_part}'")
            return 128
        ctree = get_commit_tree(repo_root, chash)
        rel = normalize_rel_path(path_part)
        if rel not in ctree:
            print(f"fatal: path '{rel}' does not exist in '{rev_part}'")
            return 128
        _, data = read_object(repo_root, ctree[rel])
        sys.stdout.write(data.decode("utf-8", errors="replace"))
        return 0

    chash = resolve_ref(repo_root, spec)
    if not chash:
        print(f"fatal: bad object '{spec}'")
        return 128
    cdata = get_commit(repo_root, chash)
    print(f"{c.yellow('commit ' + chash)}")
    print(f"Author: {cdata.get('author', 'Unknown')} <{cdata.get('email', '')}>")
    print(f"Date:   {cdata.get('timestamp', '')}\n")
    for ln in cdata.get("message", "").splitlines():
        print(f"    {ln}")
    print()

    parents = cdata.get("parents") or ([cdata["parent"]] if cdata.get("parent") else [])
    ptree = get_commit_tree(repo_root, parents[0]) if parents else {}
    ctree = cdata.get("tree", {})
    if stat_only:
        _print_diff_stat(repo_root, ptree, ctree, color=c)
    else:
        for p in sorted(set(ptree) | set(ctree)):
            if ptree.get(p) != ctree.get(p):
                ob = _read_tree_blob(repo_root, ptree, p)
                nb = _read_tree_blob(repo_root, ctree, p)
                for line in render_unified_diff(p, ob, nb, color=c):
                    print(line)
    return 0


def cmd_reflog(args: list[str]) -> int:
    limit = 20
    if "-n" in args:
        idx = args.index("-n")
        if idx + 1 < len(args):
            limit = int(args[idx + 1])
    repo_root = find_repo_root()
    c = _color_for(repo_root)
    entries = read_reflog(repo_root, "HEAD", limit=limit)
    for i, ln in enumerate(entries):
        parts = ln.split("\t", 1)
        meta = parts[0].split(" ")
        new_h = meta[1][:7] if len(meta) > 1 else "0000000"
        msg = parts[1] if len(parts) > 1 else ""
        print(f"{c.yellow(new_h)} HEAD@{{{i}}}: {msg}")
    return 0


# ---------------------------------------------------------------------------
# Branch, Checkout, Switch, Merge, Cherry-Pick, Tag, Stash
# ---------------------------------------------------------------------------


def cmd_branch(args: list[str]) -> int:
    delete_mode = None
    rename_mode = False
    pos: list[str] = []
    for a in args:
        if a == "-d":
            delete_mode = "safe"
        elif a == "-D":
            delete_mode = "force"
        elif a in ("-m", "-M"):
            rename_mode = True
        elif a in ("-a", "--all", "-l", "--list"):
            pass
        elif a in ("-h", "--help"):
            print("usage: tree branch [-d | -D <name>] [-m <old> <new>] [<name> [<start-point>]]")
            return 0
        else:
            pos.append(a)

    repo_root = find_repo_root()
    c = _color_for(repo_root)
    cur_branch, head_commit, detached = get_head_state(repo_root)

    if delete_mode:
        if not pos:
            print("fatal: branch name required")
            return 128
        for name in pos:
            if not detached and name == cur_branch:
                print(f"error: Cannot delete branch '{name}' checked out at '{repo_root}'")
                return 1
            bhash = read_ref_file(repo_root, f"refs/heads/{name}")
            if not bhash:
                print(f"error: branch '{name}' not found.")
                return 1
            if delete_mode == "safe" and head_commit and not is_ancestor(repo_root, bhash, head_commit):
                print(f"error: The branch '{name}' is not fully merged.\nIf you are sure, run 'tree branch -D {name}'.")
                return 1
            delete_ref_file(repo_root, f"refs/heads/{name}")
            sync_git_branch(repo_root, "delete", name)
            print(f"Deleted branch {name} (was {bhash[:7]}).")
        return 0

    if rename_mode:
        if len(pos) == 1 and cur_branch:
            old_name, new_name = cur_branch, pos[0]
        elif len(pos) == 2:
            old_name, new_name = pos[0], pos[1]
        else:
            print("usage: tree branch -m [<old>] <new>")
            return 1
        old_hash = read_ref_file(repo_root, f"refs/heads/{old_name}")
        if old_hash:
            write_ref_file(repo_root, f"refs/heads/{new_name}", old_hash)
            delete_ref_file(repo_root, f"refs/heads/{old_name}")
        if cur_branch == old_name and not detached:
            set_head_symbolic(repo_root, new_name)
        sync_git_branch(repo_root, "rename", old_name, new_name)
        return 0

    if not pos:
        branches = list_branches(repo_root)
        if not branches and cur_branch and not detached:
            branches = [cur_branch]
        for b in branches:
            if not detached and b == cur_branch:
                print(f"* {c.green(b)}")
            else:
                print(f"  {b}")
        return 0

    new_branch = pos[0]
    start_spec = pos[1] if len(pos) > 1 else "HEAD"
    start_hash = resolve_ref(repo_root, start_spec)
    if not start_hash:
        print(f"fatal: not a valid object name: '{start_spec}'")
        return 128
    if read_ref_file(repo_root, f"refs/heads/{new_branch}"):
        print(f"fatal: a branch named '{new_branch}' already exists")
        return 128

    write_ref_file(repo_root, f"refs/heads/{new_branch}", start_hash)
    sync_git_branch(repo_root, "create", new_branch)
    return 0


def _switch_to_target(repo_root: str, target: str, create_branch: bool = False) -> int:
    cur_branch, head_commit, detached = get_head_state(repo_root)

    if create_branch:
        if not head_commit:
            set_head_symbolic(repo_root, target)
            sync_git_checkout(repo_root, target, create_branch=True)
            print(f"Switched to a new branch '{target}'")
            return 0
        if read_ref_file(repo_root, f"refs/heads/{target}"):
            print(f"fatal: a branch named '{target}' already exists")
            return 128
        write_ref_file(repo_root, f"refs/heads/{target}", head_commit)
        set_head_symbolic(repo_root, target)
        sync_git_checkout(repo_root, target, create_branch=True)
        print(f"Switched to a new branch '{target}'")
        return 0

    # Check if target is a branch or commit/tag
    is_branch = read_ref_file(repo_root, f"refs/heads/{target}") is not None
    target_commit = resolve_ref(repo_root, target)
    if not target_commit:
        print(f"error: pathspec '{target}' did not match any branch or commit known to tree")
        return 1

    if not detached and is_branch and target == cur_branch:
        print(f"Already on '{target}'")
        return 0

    # Safety check: prevent overwriting uncommitted changes to files that differ
    st = get_repo_status(repo_root)
    target_tree = get_commit_tree(repo_root, target_commit)
    head_tree = get_commit_tree(repo_root, head_commit)
    dirty_paths = set(st.staged.keys()) | set(st.unstaged.keys())
    blocked = [p for p in dirty_paths if target_tree.get(p) != head_tree.get(p)]
    if blocked:
        print("error: Your local changes to the following files would be overwritten by checkout:")
        for p in sorted(blocked):
            print(f"\t{p}")
        print("Please commit your changes or stash them before you switch branches.")
        return 1

    current_idx = load_index(repo_root)
    materialize_tree(repo_root, target_tree, set(current_idx.keys()))

    if is_branch:
        set_head_symbolic(repo_root, target)
        append_reflog(repo_root, "HEAD", head_commit, target_commit, f"checkout: moving to {target}")
        sync_git_checkout(repo_root, target)
        print(f"Switched to branch '{target}'")
    else:
        set_head_detached(repo_root, target_commit)
        append_reflog(repo_root, "HEAD", head_commit, target_commit, f"checkout: moving to {target_commit[:7]}")
        sync_git_checkout(repo_root, target_commit)
        print(f"HEAD is now at {target_commit[:7]}")
    return 0


def cmd_checkout(args: list[str]) -> int:
    if not args or args[0] in ("-h", "--help"):
        print("usage: tree checkout [-b <new-branch>] <branch|commit> | tree checkout -- <file>...")
        return 1 if not args else 0

    if "--" in args:
        idx = args.index("--")
        return cmd_restore(args[idx + 1 :])

    if args[0] == "-b":
        if len(args) < 2:
            print("fatal: -b requires a branch name")
            return 128
        return _switch_to_target(find_repo_root(), args[1], create_branch=True)

    return _switch_to_target(find_repo_root(), args[0], create_branch=False)


def cmd_switch(args: list[str]) -> int:
    if not args or args[0] in ("-h", "--help"):
        print("usage: tree switch [-c <new-branch>] <branch>")
        return 1 if not args else 0
    if args[0] in ("-c", "--create"):
        if len(args) < 2:
            print("fatal: -c requires a branch name")
            return 128
        return _switch_to_target(find_repo_root(), args[1], create_branch=True)
    return _switch_to_target(find_repo_root(), args[0], create_branch=False)


def cmd_merge(args: list[str]) -> int:
    no_ff = False
    abort = False
    cont = False
    msg = None
    target = None

    i = 0
    while i < len(args):
        a = args[i]
        if a == "--no-ff":
            no_ff = True
        elif a == "--abort":
            abort = True
        elif a == "--continue":
            cont = True
        elif a == "-m" and i + 1 < len(args):
            msg = args[i + 1]
            i += 1
        elif a in ("-h", "--help"):
            print("usage: tree merge [--no-ff] [--abort] [--continue] [-m <msg>] <branch>")
            return 0
        elif not a.startswith("-"):
            target = a
        i += 1

    repo_root = find_repo_root()
    merge_head_path = os.path.join(repo_root, ".tree", "MERGE_HEAD")
    merge_msg_path = os.path.join(repo_root, ".tree", "MERGE_MSG")

    if abort:
        if not os.path.isfile(merge_head_path):
            print("fatal: There is no merge to abort (MERGE_HEAD missing).")
            return 128
        os.remove(merge_head_path)
        if os.path.isfile(merge_msg_path):
            os.remove(merge_msg_path)
        save_conflicts(repo_root, [])
        return cmd_reset(["--hard", "HEAD"])

    if cont:
        if not os.path.isfile(merge_head_path):
            print("fatal: There is no merge in progress.")
            return 128
        return cmd_commit([])

    if not target:
        print("usage: tree merge <branch>")
        return 1

    if os.path.isfile(merge_head_path) or load_conflicts(repo_root):
        print("error: Merging is not possible because you have unmerged files or an active merge.")
        return 128

    branch, ours_commit, detached = get_head_state(repo_root)
    theirs_commit = resolve_ref(repo_root, target)
    if not theirs_commit:
        print(f"merge: {target} - not something we can merge")
        return 1

    if not ours_commit:
        # Unborn branch fast-forward
        theirs_tree = get_commit_tree(repo_root, theirs_commit)
        materialize_tree(repo_root, theirs_tree, set(load_index(repo_root).keys()))
        update_head_and_branch(repo_root, theirs_commit, f"merge {target}: Fast-forward")
        print(f"Fast-forward to {theirs_commit[:7]}")
        return 0

    if ours_commit == theirs_commit or is_ancestor(repo_root, theirs_commit, ours_commit):
        print("Already up to date.")
        return 0

    st = get_repo_status(repo_root)
    if st.staged or st.unstaged or st.conflicts:
        print("error: Your local changes would be overwritten by merge. Commit or stash them first.")
        return 1

    # Fast-forward if ours is an ancestor of theirs
    if not no_ff and is_ancestor(repo_root, ours_commit, theirs_commit):
        theirs_tree = get_commit_tree(repo_root, theirs_commit)
        materialize_tree(repo_root, theirs_tree, set(load_index(repo_root).keys()))
        update_head_and_branch(repo_root, theirs_commit, f"merge {target}: Fast-forward")
        print(f"Updating {ours_commit[:7]}..{theirs_commit[:7]}\nFast-forward")
        return 0

    base_commit = find_merge_base(repo_root, ours_commit, theirs_commit)
    base_tree = get_commit_tree(repo_root, base_commit) if base_commit else {}
    ours_tree = get_commit_tree(repo_root, ours_commit)
    theirs_tree = get_commit_tree(repo_root, theirs_commit)

    merged_tree, conflicts = three_way_merge_trees(
        repo_root,
        base_tree,
        ours_tree,
        theirs_tree,
        ours_label=branch or "HEAD",
        theirs_label=target,
    )
    materialize_tree(repo_root, merged_tree, set(load_index(repo_root).keys()))

    merge_msg = msg or f"Merge branch '{target}' into {branch or 'HEAD'}"
    if conflicts:
        write_atomic(merge_head_path, theirs_commit + "\n", mode="w")
        write_atomic(merge_msg_path, merge_msg + "\n", mode="w")
        save_conflicts(repo_root, conflicts)
        for cf in conflicts:
            print(f"CONFLICT (content): Merge conflict in {cf}")
        print("Automatic merge failed; fix conflicts and then commit the result.")
        return 1

    commit_hash = create_commit_object(repo_root, merged_tree, merge_msg, parents=[ours_commit, theirs_commit])
    update_head_and_branch(repo_root, commit_hash, f"merge {target}: Merge made")
    sync_git_commit(repo_root, merge_msg)
    print(f"Merge made by the 'ort' strategy. [{commit_hash[:7]}]")
    return 0


def cmd_cherry_pick(args: list[str]) -> int:
    if not args or args[0] in ("-h", "--help"):
        print("usage: tree cherry-pick <commit>")
        return 1 if not args else 0

    repo_root = find_repo_root()
    target_hash = resolve_ref(repo_root, args[0])
    if not target_hash:
        print(f"fatal: bad revision '{args[0]}'")
        return 128

    branch, ours_commit, _ = get_head_state(repo_root)
    if not ours_commit:
        print("fatal: cannot cherry-pick onto an unborn branch")
        return 128

    target_commit = get_commit(repo_root, target_hash)
    parents = target_commit.get("parents") or (
        [target_commit["parent"]] if target_commit.get("parent") else []
    )
    base_tree = get_commit_tree(repo_root, parents[0]) if parents else {}
    ours_tree = get_commit_tree(repo_root, ours_commit)
    theirs_tree = target_commit.get("tree", {})

    merged_tree, conflicts = three_way_merge_trees(
        repo_root, base_tree, ours_tree, theirs_tree, ours_label=branch or "HEAD", theirs_label=target_hash[:7]
    )
    materialize_tree(repo_root, merged_tree, set(load_index(repo_root).keys()))
    if conflicts:
        save_conflicts(repo_root, conflicts)
        for cf in conflicts:
            print(f"CONFLICT: cherry-pick conflict in {cf}")
        return 1

    new_hash = create_commit_object(
        repo_root, merged_tree, target_commit.get("message", f"cherry-pick {target_hash[:7]}"), parents=[ours_commit]
    )
    update_head_and_branch(repo_root, new_hash, f"cherry-pick: {target_hash[:7]}")
    sync_git_commit(repo_root, target_commit.get("message", f"cherry-pick {target_hash[:7]}"))
    print(f"[{branch or 'HEAD'} {new_hash[:7]}] {target_commit.get('message', '').splitlines()[0]}")
    return 0


def cmd_tag(args: list[str]) -> int:
    delete = False
    annotated = False
    message = None
    pos: list[str] = []

    i = 0
    while i < len(args):
        a = args[i]
        if a == "-d":
            delete = True
        elif a == "-a":
            annotated = True
        elif a == "-m" and i + 1 < len(args):
            message = args[i + 1]
            annotated = True
            i += 1
        elif a in ("-h", "--help"):
            print("usage: tree tag [-a <tagname> -m <msg>] [-d <tagname>] [<tagname> [<commit>]]")
            return 0
        else:
            pos.append(a)
        i += 1

    repo_root = find_repo_root()
    if delete:
        if not pos:
            print("fatal: tag name required")
            return 1
        for name in pos:
            if delete_ref_file(repo_root, f"refs/tags/{name}"):
                sync_git_tag(repo_root, name, delete=True)
                print(f"Deleted tag '{name}'")
            else:
                print(f"error: tag '{name}' not found.")
                return 1
        return 0

    if not pos:
        for t in list_tags(repo_root):
            print(t)
        return 0

    tag_name = pos[0]
    target_spec = pos[1] if len(pos) > 1 else "HEAD"
    target_hash = resolve_ref(repo_root, target_spec)
    if not target_hash:
        print(f"fatal: Failed to resolve '{target_spec}' as a valid ref.")
        return 128

    if annotated:
        if not message:
            message = f"Tag {tag_name}"
        name, email = get_author_identity(repo_root)
        tag_hash = write_json_object(
            repo_root,
            "tag",
            {"tag": tag_name, "target": target_hash, "tagger": name, "email": email, "message": message},
        )
        write_ref_file(repo_root, f"refs/tags/{tag_name}", tag_hash)
        sync_git_tag(repo_root, tag_name, message=message)
    else:
        write_ref_file(repo_root, f"refs/tags/{tag_name}", target_hash)
        sync_git_tag(repo_root, tag_name)
    return 0


def cmd_stash(args: list[str]) -> int:
    sub = args[0] if args else "push"
    repo_root = find_repo_root()
    stash_path = os.path.join(repo_root, ".tree", "stash.json")

    def load_stashes() -> list[dict]:
        if not os.path.isfile(stash_path):
            return []
        with open(stash_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_stashes(items: list[dict]) -> None:
        write_atomic(stash_path, json.dumps(items, indent=2) + "\n", mode="w")

    if sub in ("push", "save"):
        msg = None
        if "-m" in args:
            idx = args.index("-m")
            if idx + 1 < len(args):
                msg = args[idx + 1]
        st = get_repo_status(repo_root)
        if not st.staged and not st.unstaged and not st.untracked:
            print("No local changes to save")
            return 0
        branch, head_commit, _ = get_head_state(repo_root)
        matcher = IgnoreMatcher(repo_root)
        working_files, _ = walk_working_tree(repo_root, matcher)
        wip_tree: dict[str, str] = {}
        for rel, full in working_files.items():
            wip_tree[rel] = write_blob_from_file(repo_root, full)
        idx_tree = {k: v["hash"] for k, v in load_index(repo_root).items()}
        entry = {
            "branch": branch or "HEAD",
            "base_commit": head_commit,
            "message": msg or f"WIP on {branch or 'HEAD'}: {(head_commit or '')[:7]}",
            "index_tree": idx_tree,
            "work_tree": wip_tree,
        }
        items = load_stashes()
        items.insert(0, entry)
        save_stashes(items)
        # Restore working directory to HEAD
        if head_commit:
            head_tree = get_commit_tree(repo_root, head_commit)
            materialize_tree(repo_root, head_tree, set(working_files.keys()) | set(idx_tree.keys()))
        print(f"Saved working directory and index state {entry['message']}")
        return 0

    if sub == "list":
        for i, item in enumerate(load_stashes()):
            print(f"stash@{{{i}}}: {item.get('message', '')}")
        return 0

    if sub in ("apply", "pop"):
        items = load_stashes()
        if not items:
            print("error: No stash entries found.")
            return 1
        entry = items[0]
        cur_idx = load_index(repo_root)
        materialize_tree(repo_root, entry["work_tree"], set(cur_idx.keys()))
        with RepoLock(repo_root):
            restored_idx = {
                k: {"hash": v, "size": -1, "mtime_ns": 0, "mode": "100644"}
                for k, v in entry["index_tree"].items()
            }
            save_index(repo_root, restored_idx)
        if sub == "pop":
            items.pop(0)
            save_stashes(items)
            print("Dropped refs/stash@{0}")
        return 0

    if sub == "drop":
        items = load_stashes()
        if not items:
            print("error: No stash entries found.")
            return 1
        items.pop(0)
        save_stashes(items)
        print("Dropped stash@{0}")
        return 0

    if sub == "clear":
        save_stashes([])
        return 0

    print("usage: tree stash [push [-m <msg>] | pop | apply | list | drop | clear]")
    return 1


# ---------------------------------------------------------------------------
# GitHub / Remote Collaboration
# ---------------------------------------------------------------------------


def cmd_remote(args: list[str]) -> int:
    repo_root = find_repo_root()
    if not args or args == ["-v"] or args == ["--verbose"]:
        remotes = list_remotes(repo_root)
        for name, url in remotes.items():
            if args:
                print(f"{name}\t{url} (fetch)")
                print(f"{name}\t{url} (push)")
            else:
                print(name)
        return 0

    sub = args[0]
    if sub == "add" and len(args) >= 3:
        name, url = args[1], args[2]
        set_config_value(f"remote.{name}.url", url, repo_root=repo_root, scope="local")
        ok, err = sync_git_remote(repo_root, "add", name, url)
        if not ok and err and "already exists" not in err:
            print(f"warning: {err}")
        return 0
    if sub == "set-url" and len(args) >= 3:
        name, url = args[1], args[2]
        set_config_value(f"remote.{name}.url", url, repo_root=repo_root, scope="local")
        ok, err = sync_git_remote(repo_root, "set-url", name, url)
        if not ok and err:
            print(f"warning: {err}")
        return 0
    if sub in ("remove", "rm") and len(args) >= 2:
        name = args[1]
        unset_config_value(f"remote.{name}.url", repo_root=repo_root, scope="local")
        sync_git_remote(repo_root, "remove", name)
        return 0

    print("usage: tree remote [-v] | add <name> <url> | set-url <name> <url> | remove <name>")
    return 1


def cmd_push(args: list[str]) -> int:
    repo_root = find_repo_root()
    ensure_tree_synced_before_push(repo_root)
    push_args = ["push", *args]
    # Default to current branch if no remote/branch specified and no upstream configured
    branch, _, _ = get_head_state(repo_root)
    if not any(not a.startswith("-") for a in args) and branch:
        remotes = list_remotes(repo_root)
        if "origin" in remotes:
            push_args = ["push", *args, "origin", branch]
    return run_interactive_git_transport(push_args, cwd=repo_root)


def cmd_fetch(args: list[str]) -> int:
    repo_root = find_repo_root()
    ensure_git_shadow(repo_root)
    return run_interactive_git_transport(["fetch", *args], cwd=repo_root)


def cmd_pull(args: list[str]) -> int:
    repo_root = find_repo_root()
    ensure_git_shadow(repo_root)
    rc = run_interactive_git_transport(["pull", *args], cwd=repo_root)
    if rc == 0:
        import_workspace_into_tree(repo_root, commit_message="Pull updates from remote")
    return rc


# ---------------------------------------------------------------------------
# Plumbing, Search, Integrity & Visual Tree
# ---------------------------------------------------------------------------


def cmd_check_ignore(args: list[str]) -> int:
    verbose = False
    paths: list[str] = []
    for a in args:
        if a in ("-v", "--verbose"):
            verbose = True
        elif a in ("-h", "--help"):
            print("usage: tree check-ignore [-v] <pathname>...")
            return 0
        else:
            paths.append(a)

    if not paths:
        return 1
    repo_root = find_repo_root()
    matcher = IgnoreMatcher(repo_root)
    any_ignored = False
    for p in paths:
        rel = _to_repo_rel(repo_root, p)
        is_dir = os.path.isdir(os.path.join(repo_root, *rel.split("/"))) if rel else False
        rule = matcher.match_rule(rel, is_dir=is_dir)
        if rule:
            any_ignored = True
            if verbose:
                print(f"{rule.source}:{rule.line_no}:{rule.raw}\t{rel}")
            else:
                print(rel)
    return 0 if any_ignored else 1


def cmd_ls_files(args: list[str]) -> int:
    show_stage = "--stage" in args or "-s" in args
    show_others = "--others" in args or "-o" in args
    show_ignored = "--ignored" in args or "-i" in args
    repo_root = find_repo_root()

    if show_others or show_ignored:
        st = get_repo_status(repo_root, include_ignored=show_ignored)
        if show_ignored:
            for p in st.ignored:
                print(p)
        else:
            for p in st.untracked:
                print(p)
        return 0

    index = load_index(repo_root)
    for rel, entry in sorted(index.items()):
        if show_stage:
            print(f"{entry.get('mode', '100644')} {entry['hash']} 0\t{rel}")
        else:
            print(rel)
    return 0


def cmd_grep(args: list[str]) -> int:
    ignore_case = False
    line_nums = False
    pos: list[str] = []
    for a in args:
        if a == "-i":
            ignore_case = True
        elif a == "-n":
            line_nums = True
        elif a in ("-h", "--help"):
            print("usage: tree grep [-n] [-i] <pattern> [<path>...]")
            return 0
        else:
            pos.append(a)

    if not pos:
        print("fatal: no pattern given")
        return 128

    repo_root = find_repo_root()
    c = _color_for(repo_root)
    flags = re.IGNORECASE if ignore_case else 0
    pattern = re.compile(pos[0], flags)
    specs = [_to_repo_rel(repo_root, p) for p in pos[1:]]

    index = load_index(repo_root)
    found = False
    for rel in sorted(index.keys()):
        if not _matches_pathspec(rel, specs):
            continue
        full = os.path.join(repo_root, *rel.split("/"))
        if not os.path.isfile(full):
            continue
        try:
            with open(full, "rb") as f:
                raw = f.read()
            if b"\0" in raw[:8192]:
                continue
            for lineno, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), start=1):
                if pattern.search(line):
                    found = True
                    prefix = f"{c.magenta(rel)}:"
                    if line_nums:
                        prefix += f"{c.green(str(lineno))}:"
                    print(f"{prefix}{line}")
        except OSError:
            continue
    return 0 if found else 1


def cmd_rev_parse(args: list[str]) -> int:
    repo_root = find_repo_root()
    if "--show-toplevel" in args:
        print(repo_root.replace("\\", "/"))
        return 0
    if "--abbrev-ref" in args:
        branch, head_commit, detached = get_head_state(repo_root)
        print("HEAD" if detached else (branch or "HEAD"))
        return 0
    short = "--short" in args
    refs = [a for a in args if not a.startswith("-")] or ["HEAD"]
    for r in refs:
        h = resolve_ref(repo_root, r)
        if not h:
            print(f"fatal: ambiguous argument '{r}': unknown revision")
            return 128
        print(h[:7] if short else h)
    return 0


def cmd_verify(args: list[str]) -> int:
    as_json = "--json" in args
    repo_root = find_repo_root()
    count, errors = verify_object_store(repo_root)
    if as_json:
        print(json.dumps({"objects_checked": count, "ok": len(errors) == 0, "errors": errors}, indent=2))
    else:
        if errors:
            print(f"fsck failed: {len(errors)} error(s) across {count} objects:")
            for err in errors:
                print(f"  {err}")
        else:
            print(f"Verified {count} SHA-256 object(s): repository integrity OK.")
    return 0 if not errors else 1


def cmd_checkpoint(args: list[str]) -> int:
    """Instant non-polluting workspace checkpoints for safe AI agent & rapid dev rollbacks."""
    sub = args[0] if args else "list"
    repo_root = find_repo_root()
    cp_path = os.path.join(repo_root, ".tree", "checkpoints.json")

    def load_cps() -> list[dict]:
        if not os.path.isfile(cp_path):
            return []
        with open(cp_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_cps(items: list[dict]) -> None:
        write_atomic(cp_path, json.dumps(items, indent=2) + "\n", mode="w")

    if sub in ("save", "create"):
        label = " ".join(args[1:]).strip() if len(args) > 1 else "auto-checkpoint"
        branch, head_commit, _ = get_head_state(repo_root)
        matcher = IgnoreMatcher(repo_root)
        working_files, _ = walk_working_tree(repo_root, matcher)
        work_tree: dict[str, str] = {}
        for rel, full in working_files.items():
            work_tree[rel] = write_blob_from_file(repo_root, full)
        idx_tree = {k: v["hash"] for k, v in load_index(repo_root).items()}
        items = load_cps()
        cp_id = f"cp-{len(items) + 1:04d}"
        from datetime import datetime, timezone

        entry = {
            "id": cp_id,
            "label": label,
            "timestamp": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "branch": branch or "HEAD",
            "head": head_commit,
            "file_count": len(work_tree),
            "index_tree": idx_tree,
            "work_tree": work_tree,
        }
        items.insert(0, entry)
        save_cps(items)
        print(f"Saved checkpoint {cp_id} ({len(work_tree)} files): {label}")
        return 0

    if sub == "list":
        items = load_cps()
        if not items:
            print("No checkpoints saved yet. Use 'tree checkpoint save \"<label>\"'.")
            return 0
        for item in items:
            print(
                f"{item['id']}  [{item.get('branch', 'HEAD')}]  {item.get('timestamp', '')}  "
                f"({item.get('file_count', 0)} files)  {item.get('label', '')}"
            )
        return 0

    if sub == "restore":
        if len(args) < 2:
            print("usage: tree checkpoint restore <checkpoint-id>")
            return 1
        target_id = args[1]
        items = load_cps()
        match = next((it for it in items if it["id"] == target_id), None)
        if not match:
            print(f"error: checkpoint '{target_id}' not found")
            return 1
        matcher = IgnoreMatcher(repo_root)
        cur_work, _ = walk_working_tree(repo_root, matcher)
        cur_idx = load_index(repo_root)
        materialize_tree(repo_root, match["work_tree"], set(cur_work.keys()) | set(cur_idx.keys()))
        with RepoLock(repo_root):
            restored_idx = {
                k: {"hash": v, "size": -1, "mtime_ns": 0, "mode": "100644"}
                for k, v in match["index_tree"].items()
            }
            save_index(repo_root, restored_idx)
        print(f"Restored workspace to {match['id']}: {match.get('label', '')}")
        return 0

    if sub == "drop":
        if len(args) < 2:
            print("usage: tree checkpoint drop <checkpoint-id>")
            return 1
        target_id = args[1]
        items = load_cps()
        filtered = [it for it in items if it["id"] != target_id]
        if len(filtered) == len(items):
            print(f"error: checkpoint '{target_id}' not found")
            return 1
        save_cps(filtered)
        print(f"Dropped checkpoint {target_id}")
        return 0

    if sub == "clear":
        save_cps([])
        print("Cleared all checkpoints.")
        return 0

    print("usage: tree checkpoint [save <label> | list | restore <id> | drop <id> | clear]")
    return 1


def cmd_audit(args: list[str]) -> int:
    """Comprehensive SHA-256 integrity, lockfile, remote, and workspace audit report."""
    as_json = "--json" in args
    repo_root = find_repo_root()
    count, errors = verify_object_store(repo_root)
    st = get_repo_status(repo_root)
    branches = list_branches(repo_root)
    tags = list_tags(repo_root)
    remotes = list_remotes(repo_root)
    lock_exists = os.path.isfile(os.path.join(repo_root, ".tree", "index.lock"))
    ignore_exists = os.path.isfile(os.path.join(repo_root, ".treeignore"))

    report = {
        "engine": f"{__APP_NAME__} v{__VERSION__}",
        "author": __AUTHOR__,
        "hash_algorithm": "SHA-256",
        "branch": st.branch,
        "head_commit": st.head_commit,
        "branches_count": len(branches),
        "tags_count": len(tags),
        "remotes": remotes,
        "objects_checked": count,
        "integrity_ok": len(errors) == 0,
        "integrity_errors": errors,
        "treeignore_active": ignore_exists,
        "stale_lock_present": lock_exists,
        "working_tree_clean": not (st.staged or st.unstaged or st.untracked or st.conflicts),
        "conflicts": st.conflicts,
    }
    if as_json:
        print(json.dumps(report, indent=2))
        return 0 if not errors else 1

    c = _color_for(repo_root)
    print(c.bold(f"{__APP_NAME__} v{__VERSION__} Cryptographic & Workspace Audit"))
    print(f"  Hash Algorithm : SHA-256 (zlib fanout store)")
    print(f"  Objects Checked: {count} ({c.green('OK') if not errors else c.red('FAILED')})")
    print(f"  Active Branch  : {st.branch} ({len(branches)} branch(es), {len(tags)} tag(s))")
    print(f"  .treeignore    : {'Active' if ignore_exists else 'Missing'}")
    print(f"  Index Lock     : {'Active/Stale' if lock_exists else 'Clean'}")
    print(f"  Remotes        : {', '.join(remotes.keys()) if remotes else 'None configured'}")
    print(f"  Working Tree   : {'Clean' if report['working_tree_clean'] else 'Has local changes'}")
    if errors:
        for e in errors:
            print(f"  ERROR: {e}")
    return 0 if not errors else 1


def cmd_tree_view(args: list[str]) -> int:
    target = args[0] if args else "."
    abs_target = os.path.abspath(target)
    try:
        repo_root = find_repo_root(abs_target)
        matcher = IgnoreMatcher(repo_root)
        st = get_repo_status(repo_root)
        badges: dict[str, str] = {}
        for p in st.staged:
            badges[p] = "staged"
        for p in st.unstaged:
            badges[p] = "modified"
        for p in st.untracked:
            badges[p] = "untracked"
        for p in st.conflicts:
            badges[p] = "conflict"
        c = _color_for(repo_root)
        print(c.bold(abs_target))
        render_directory_tree(abs_target, matcher, status_badges=badges, repo_root=repo_root, color=c)
    except RepoNotFoundError:
        matcher = IgnoreMatcher(abs_target)
        c = _color_for(None)
        print(c.bold(abs_target))
        render_directory_tree(abs_target, matcher, status_badges={}, repo_root=abs_target, color=c)
    return 0


# ---------------------------------------------------------------------------
# Dispatcher & Interactive Shell
# ---------------------------------------------------------------------------


def dispatch(args: list[str]) -> int:
    if not args:
        return cmd_tree_view(["."])

    cmd = args[0]
    rest = args[1:]

    if cmd in ("--version", "-v", "version"):
        return cmd_version()
    if cmd in ("--help", "-h", "help"):
        return cmd_help()

    handlers = {
        "init": cmd_init,
        "clone": cmd_clone,
        "config": cmd_config,
        "status": cmd_status,
        "add": cmd_add,
        "rm": cmd_rm,
        "mv": cmd_mv,
        "restore": cmd_restore,
        "reset": cmd_reset,
        "clean": cmd_clean,
        "commit": cmd_commit,
        "log": cmd_log,
        "show": cmd_show,
        "diff": cmd_diff,
        "reflog": cmd_reflog,
        "branch": cmd_branch,
        "checkout": cmd_checkout,
        "switch": cmd_switch,
        "merge": cmd_merge,
        "cherry-pick": cmd_cherry_pick,
        "tag": cmd_tag,
        "stash": cmd_stash,
        "remote": cmd_remote,
        "push": cmd_push,
        "pull": cmd_pull,
        "fetch": cmd_fetch,
        "check-ignore": cmd_check_ignore,
        "ls-files": cmd_ls_files,
        "grep": cmd_grep,
        "rev-parse": cmd_rev_parse,
        "verify": cmd_verify,
        "fsck": cmd_verify,
        "audit": cmd_audit,
        "checkpoint": cmd_checkpoint,
        "tree": cmd_tree_view,
        "view": cmd_tree_view,
        "shell": lambda _a: run_shell(),
    }

    fn = handlers.get(cmd)
    if not fn:
        print(f"tree: '{cmd}' is not a tree command. See 'tree --help'.")
        return 1

    try:
        return fn(rest)
    except RepoNotFoundError as exc:
        print(str(exc))
        return 128
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 130
    except Exception as exc:
        print(f"fatal: {exc}")
        return 1


def run_shell() -> int:
    print("=" * 56)
    print(f"  {__APP_NAME__} v{__VERSION__} Interactive Shell | Author: {__AUTHOR__}")
    print("=" * 56)
    print("Type commands directly (e.g., 'init', 'status', 'add .', 'commit -m \"msg\"', 'help')")
    print("Type 'exit' or 'quit' to close.\n")
    cmd_tree_view(["."])
    print()

    while True:
        try:
            raw = input("tree> ").strip()
            if not raw:
                continue
            if raw.lower() in ("exit", "quit", "q"):
                print("Exiting TreeVCS...")
                break
            if raw.startswith("tree "):
                raw = raw[5:].strip()
            parsed = shlex.split(raw)
            dispatch(parsed)
            print()
        except KeyboardInterrupt:
            print("\nExiting TreeVCS...")
            break
        except Exception as exc:
            print(f"Error: {exc}\n")
    return 0
