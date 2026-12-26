"""Unified diff engine, diffstat, merge-base LCA, and 3-way line merge."""

from collections import deque
import difflib

from .crypto import read_object, write_object
from .objects import get_commit


def is_binary_bytes(data: bytes) -> bool:
    if not data:
        return False
    return b"\0" in data[:8192]


def compute_diff_stats(old_bytes: bytes | None, new_bytes: bytes | None) -> tuple[int, int, bool]:
    """Return (insertions, deletions, is_binary)."""
    ob = old_bytes or b""
    nb = new_bytes or b""
    if is_binary_bytes(ob) or is_binary_bytes(nb):
        return (0, 0, True)
    old_lines = ob.decode("utf-8", errors="replace").splitlines()
    new_lines = nb.decode("utf-8", errors="replace").splitlines()
    sm = difflib.SequenceMatcher(None, old_lines, new_lines)
    ins = dels = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("replace", "delete"):
            dels += i2 - i1
        if tag in ("replace", "insert"):
            ins += j2 - j1
    return (ins, dels, False)


def render_unified_diff(
    rel_path: str,
    old_bytes: bytes | None,
    new_bytes: bytes | None,
    color=None,
) -> list[str]:
    """Produce Git-style unified diff lines for a single path."""
    ob = old_bytes if old_bytes is not None else b""
    nb = new_bytes if new_bytes is not None else b""

    header_a = "/dev/null" if old_bytes is None else f"a/{rel_path}"
    header_b = "/dev/null" if new_bytes is None else f"b/{rel_path}"

    out = [
        color.bold(f"diff --tree a/{rel_path} b/{rel_path}") if color else f"diff --tree a/{rel_path} b/{rel_path}",
    ]
    if old_bytes is None:
        out.append(color.bold("new file mode 100644") if color else "new file mode 100644")
    elif new_bytes is None:
        out.append(color.bold("deleted file mode 100644") if color else "deleted file mode 100644")

    if is_binary_bytes(ob) or is_binary_bytes(nb):
        out.append(f"Binary files {header_a} and {header_b} differ")
        return out

    old_lines = ob.decode("utf-8", errors="replace").splitlines(keepends=True)
    new_lines = nb.decode("utf-8", errors="replace").splitlines(keepends=True)
    diff_lines = list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=header_a,
            tofile=header_b,
            lineterm="\n",
        )
    )
    for ln in diff_lines:
        clean = ln.rstrip("\n")
        if color:
            if clean.startswith("+++") or clean.startswith("---"):
                out.append(color.bold(clean))
            elif clean.startswith("@@"):
                out.append(color.cyan(clean))
            elif clean.startswith("+"):
                out.append(color.green(clean))
            elif clean.startswith("-"):
                out.append(color.red(clean))
            else:
                out.append(clean)
        else:
            out.append(clean)
    return out


def _ancestors_with_distance(repo_root: str, start_commit: str) -> dict[str, int]:
    dist: dict[str, int] = {}
    q = deque([(start_commit, 0)])
    while q:
        cur, d = q.popleft()
        if cur in dist:
            continue
        dist[cur] = d
        try:
            c = get_commit(repo_root, cur)
        except Exception:
            continue
        parents = c.get("parents") or ([c["parent"]] if c.get("parent") else [])
        for p in parents:
            if p and p not in dist:
                q.append((p, d + 1))
    return dist


def find_merge_base(repo_root: str, commit_a: str, commit_b: str) -> str | None:
    """Find Lowest Common Ancestor (LCA) commit hash between commit_a and commit_b."""
    anc_a = _ancestors_with_distance(repo_root, commit_a)
    anc_b = _ancestors_with_distance(repo_root, commit_b)
    common = set(anc_a.keys()) & set(anc_b.keys())
    if not common:
        return None
    return min(common, key=lambda h: anc_a[h] + anc_b[h])


def is_ancestor(repo_root: str, candidate_ancestor: str, descendant: str) -> bool:
    if candidate_ancestor == descendant:
        return True
    anc = _ancestors_with_distance(repo_root, descendant)
    return candidate_ancestor in anc


def _merge_text_3way(
    base_text: str,
    ours_text: str,
    theirs_text: str,
    ours_label: str,
    theirs_label: str,
) -> tuple[str, bool]:
    """Line-level 3-way merge. Returns (merged_text, has_conflict)."""
    base_lines = base_text.splitlines(keepends=True)
    ours_lines = ours_text.splitlines(keepends=True)
    theirs_lines = theirs_text.splitlines(keepends=True)

    # Fast exact cases
    if ours_text == theirs_text:
        return ours_text, False
    if ours_text == base_text:
        return theirs_text, False
    if theirs_text == base_text:
        return ours_text, False

    sm_ours = difflib.SequenceMatcher(None, base_lines, ours_lines)
    sm_theirs = difflib.SequenceMatcher(None, base_lines, theirs_lines)

    ours_hunks = [op for op in sm_ours.get_opcodes() if op[0] != "equal"]
    theirs_hunks = [op for op in sm_theirs.get_opcodes() if op[0] != "equal"]

    # Walk base line indices and apply non-overlapping hunks; emit conflict on overlaps
    result: list[str] = []
    has_conflict = False
    i = 0
    oi = 0
    ti = 0
    n_base = len(base_lines)

    while i <= n_base:
        oh = ours_hunks[oi] if oi < len(ours_hunks) else None
        th = theirs_hunks[ti] if ti < len(theirs_hunks) else None

        next_o = oh[1] if oh else n_base + 1
        next_t = th[1] if th else n_base + 1
        next_pos = min(next_o, next_t, n_base)

        if i < next_pos:
            result.extend(base_lines[i:next_pos])
            i = next_pos

        if oh is None and th is None:
            break

        # Pure insertion at same point i
        o_active = oh is not None and oh[1] == i
        t_active = th is not None and th[1] == i

        if o_active and not t_active:
            o_end = oh[2]
            if th is not None and th[1] < o_end:
                # Overlapping span
                end_span = max(o_end, th[2])
                o_chunk = "".join(ours_lines[oh[3] : oh[4]])
                t_chunk = "".join(theirs_lines[th[3] : th[4]])
                if o_chunk == t_chunk:
                    result.append(o_chunk)
                else:
                    has_conflict = True
                    result.append(f"<<<<<<< {ours_label}\n")
                    result.append(o_chunk if o_chunk.endswith("\n") or not o_chunk else o_chunk + "\n")
                    result.append("=======\n")
                    result.append(t_chunk if t_chunk.endswith("\n") or not t_chunk else t_chunk + "\n")
                    result.append(f">>>>>>> {theirs_label}\n")
                i = end_span
                oi += 1
                ti += 1
            else:
                result.extend(ours_lines[oh[3] : oh[4]])
                i = o_end
                oi += 1
        elif t_active and not o_active:
            t_end = th[2]
            if oh is not None and oh[1] < t_end:
                end_span = max(oh[2], t_end)
                o_chunk = "".join(ours_lines[oh[3] : oh[4]])
                t_chunk = "".join(theirs_lines[th[3] : th[4]])
                if o_chunk == t_chunk:
                    result.append(o_chunk)
                else:
                    has_conflict = True
                    result.append(f"<<<<<<< {ours_label}\n")
                    result.append(o_chunk if o_chunk.endswith("\n") or not o_chunk else o_chunk + "\n")
                    result.append("=======\n")
                    result.append(t_chunk if t_chunk.endswith("\n") or not t_chunk else t_chunk + "\n")
                    result.append(f">>>>>>> {theirs_label}\n")
                i = end_span
                oi += 1
                ti += 1
            else:
                result.extend(theirs_lines[th[3] : th[4]])
                i = t_end
                ti += 1
        elif o_active and t_active:
            o_chunk = "".join(ours_lines[oh[3] : oh[4]])
            t_chunk = "".join(theirs_lines[th[3] : th[4]])
            end_span = max(oh[2], th[2])
            if oh[1] == oh[2] and th[1] == th[2]:
                # Both pure insertions at i
                if o_chunk == t_chunk:
                    result.append(o_chunk)
                else:
                    has_conflict = True
                    result.append(f"<<<<<<< {ours_label}\n")
                    result.append(o_chunk if o_chunk.endswith("\n") or not o_chunk else o_chunk + "\n")
                    result.append("=======\n")
                    result.append(t_chunk if t_chunk.endswith("\n") or not t_chunk else t_chunk + "\n")
                    result.append(f">>>>>>> {theirs_label}\n")
            elif o_chunk == t_chunk and oh[2] == th[2]:
                result.append(o_chunk)
            else:
                has_conflict = True
                result.append(f"<<<<<<< {ours_label}\n")
                result.append(o_chunk if o_chunk.endswith("\n") or not o_chunk else o_chunk + "\n")
                result.append("=======\n")
                result.append(t_chunk if t_chunk.endswith("\n") or not t_chunk else t_chunk + "\n")
                result.append(f">>>>>>> {theirs_label}\n")
            i = end_span
            oi += 1
            ti += 1
        else:
            break

    return "".join(result), has_conflict


def three_way_merge_trees(
    repo_root: str,
    base_tree: dict[str, str],
    ours_tree: dict[str, str],
    theirs_tree: dict[str, str],
    ours_label: str = "HEAD",
    theirs_label: str = "incoming",
) -> tuple[dict[str, str], list[str]]:
    """Merge three tree maps. Returns (resulting_tree, conflicted_paths)."""
    all_paths = sorted(set(base_tree) | set(ours_tree) | set(theirs_tree))
    merged_tree: dict[str, str] = {}
    conflicts: list[str] = []

    for path in all_paths:
        b_h = base_tree.get(path)
        o_h = ours_tree.get(path)
        t_h = theirs_tree.get(path)

        if o_h == t_h:
            if o_h is not None:
                merged_tree[path] = o_h
            continue
        if o_h == b_h:
            if t_h is not None:
                merged_tree[path] = t_h
            continue
        if t_h == b_h:
            if o_h is not None:
                merged_tree[path] = o_h
            continue

        # Both sides modified or added/deleted differently
        if o_h is None or t_h is None:
            # Modify/delete conflict: keep existing side and mark conflict
            conflicts.append(path)
            if o_h is not None:
                merged_tree[path] = o_h
            elif t_h is not None:
                merged_tree[path] = t_h
            continue

        _, o_bytes = read_object(repo_root, o_h)
        _, t_bytes = read_object(repo_root, t_h)
        b_bytes = read_object(repo_root, b_h)[1] if b_h else b""

        if is_binary_bytes(o_bytes) or is_binary_bytes(t_bytes) or is_binary_bytes(b_bytes):
            conflicts.append(path)
            merged_tree[path] = o_h
            continue

        merged_text, has_conflict = _merge_text_3way(
            b_bytes.decode("utf-8", errors="replace"),
            o_bytes.decode("utf-8", errors="replace"),
            t_bytes.decode("utf-8", errors="replace"),
            ours_label=ours_label,
            theirs_label=theirs_label,
        )
        new_hash = write_object(repo_root, "blob", merged_text.encode("utf-8"))
        merged_tree[path] = new_hash
        if has_conflict:
            conflicts.append(path)

    return merged_tree, conflicts
