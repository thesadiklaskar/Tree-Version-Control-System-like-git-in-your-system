"""Full .gitignore-compatible .treeignore pattern engine and Git exclude sync."""

from dataclasses import dataclass
import os
import re

from .crypto import normalize_rel_path
from .lock import write_atomic

ALWAYS_IGNORED_NAMES = {".tree", ".git"}

DEFAULT_TREEIGNORE_CONTENT = (
    "# TreeVCS Ignore File (.treeignore)\n"
    "# Syntax matches .gitignore: comments (#), negations (!), directories (/), globs (*, **)\n"
    ".tree/\n"
    "__pycache__/\n"
    "*.pyc\n"
    "*.pyo\n"
    "*.pyd\n"
    "*.spec\n"
    ".venv/\n"
    "venv/\n"
    "node_modules/\n"
    "*.log\n"
    "build/\n"
    "dist/\n"
    "releases/\n"
    "tree_installer*.exe\n"
    ".DS_Store\n"
    "Thumbs.db\n"
)


@dataclass(frozen=True)
class IgnoreRule:
    source: str
    line_no: int
    raw: str
    base_dir: str  # "" for repo root, or "sub/dir"
    negated: bool
    dir_only: bool
    anchored: bool
    regex: re.Pattern


def _strip_unescaped_trailing_spaces(line: str) -> str:
    i = len(line)
    while i > 0 and line[i - 1] == " ":
        # Count preceding backslashes
        bs = 0
        j = i - 2
        while j >= 0 and line[j] == "\\":
            bs += 1
            j -= 1
        if bs % 2 == 1:
            break
        i -= 1
    return line[:i]


def _unescape_prefix(pattern: str) -> str:
    if pattern.startswith(r"\#") or pattern.startswith(r"\!"):
        return pattern[1:]
    return pattern


def _glob_to_regex(pattern: str, anchored: bool) -> re.Pattern:
    """Convert a gitignore-style glob pattern into a compiled regex over POSIX paths."""
    i = 0
    n = len(pattern)
    parts: list[str] = []

    if anchored:
        parts.append("^")
    else:
        parts.append("(?:^|/)")

    while i < n:
        ch = pattern[i]
        if ch == "\\":
            if i + 1 < n:
                parts.append(re.escape(pattern[i + 1]))
                i += 2
            else:
                parts.append(r"\\")
                i += 1
        elif ch == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                # Double-star **
                prev_is_slash = i == 0 or pattern[i - 1] == "/"
                next_is_slash = i + 2 < n and pattern[i + 2] == "/"
                if prev_is_slash and next_is_slash:
                    # **/ matches zero or more directories
                    parts.append("(?:.+/)?")
                    i += 3
                elif i + 2 == n and prev_is_slash:
                    # trailing /** matches everything inside
                    parts.append(".*")
                    i += 2
                else:
                    parts.append(".*")
                    i += 2
            else:
                parts.append("[^/]*")
                i += 1
        elif ch == "?":
            parts.append("[^/]")
            i += 1
        elif ch == "[":
            end = pattern.find("]", i + 1)
            if end == -1:
                parts.append(r"\[")
                i += 1
            else:
                content = pattern[i + 1 : end]
                if content.startswith("!") or content.startswith("^"):
                    content = "^" + content[1:]
                parts.append(f"[{content}]")
                i = end + 1
        else:
            parts.append(re.escape(ch))
            i += 1

    parts.append("$")
    return re.compile("".join(parts))


def parse_ignore_lines(lines: list[str], source: str, base_dir: str = "") -> list[IgnoreRule]:
    rules: list[IgnoreRule] = []
    for idx, raw_line in enumerate(lines, start=1):
        line = raw_line.rstrip("\r\n")
        if idx == 1:
            line = line.lstrip("\ufeff")
        line = _strip_unescaped_trailing_spaces(line)
        if not line or line.startswith("#"):
            continue

        negated = False
        if line.startswith("!"):
            negated = True
            line = line[1:]
        line = _unescape_prefix(line)
        if not line:
            continue

        dir_only = line.endswith("/")
        if dir_only:
            line = line.rstrip("/")
        if not line:
            continue

        anchored = line.startswith("/") or ("/" in line)
        if line.startswith("/"):
            line = line.lstrip("/")

        if not line:
            continue

        regex = _glob_to_regex(line, anchored=anchored)
        rules.append(
            IgnoreRule(
                source=source,
                line_no=idx,
                raw=raw_line.rstrip("\r\n"),
                base_dir=base_dir,
                negated=negated,
                dir_only=dir_only,
                anchored=anchored,
                regex=regex,
            )
        )
    return rules


class IgnoreMatcher:
    """Evaluates .treeignore and .tree/info/exclude rules accurately like Git."""

    def __init__(self, repo_root: str):
        self.repo_root = os.path.abspath(repo_root)
        self.rules: list[IgnoreRule] = []
        self._load_all()

    def _load_file(self, path: str, base_dir: str = "") -> None:
        if not os.path.isfile(path):
            return
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
                lines = f.readlines()
            rel_src = os.path.relpath(path, self.repo_root).replace("\\", "/")
            self.rules.extend(parse_ignore_lines(lines, source=rel_src, base_dir=base_dir))
        except OSError:
            pass

    def _load_all(self) -> None:
        # 1. Root .treeignore
        self._load_file(os.path.join(self.repo_root, ".treeignore"), base_dir="")
        # 2. Nested .treeignore files (walk excluding .tree/.git)
        for cur_root, dirs, files in os.walk(self.repo_root):
            dirs[:] = sorted(d for d in dirs if d not in ALWAYS_IGNORED_NAMES)
            if cur_root == self.repo_root:
                continue
            if ".treeignore" in files:
                rel_dir = os.path.relpath(cur_root, self.repo_root).replace("\\", "/")
                self._load_file(os.path.join(cur_root, ".treeignore"), base_dir=rel_dir)
        # 3. Repo-local exclude (.tree/info/exclude)
        self._load_file(os.path.join(self.repo_root, ".tree", "info", "exclude"), base_dir="")

    def match_rule(self, rel_path: str, is_dir: bool = False) -> IgnoreRule | None:
        """Return the deciding IgnoreRule if rel_path is ignored, else None."""
        norm = normalize_rel_path(rel_path)
        if not norm:
            return None

        parts = norm.split("/")
        if any(p in ALWAYS_IGNORED_NAMES for p in parts):
            return IgnoreRule(
                source="built-in",
                line_no=0,
                raw=".tree/.git",
                base_dir="",
                negated=False,
                dir_only=True,
                anchored=False,
                regex=re.compile(r""),
            )

        # Evaluate parent directories first (if a parent directory is ignored, descendants are ignored)
        if len(parts) > 1:
            for i in range(1, len(parts)):
                parent_rel = "/".join(parts[:i])
                parent_rule = self._eval_path(parent_rel, is_dir=True)
                if parent_rule is not None and not parent_rule.negated:
                    return parent_rule

        deciding = self._eval_path(norm, is_dir=is_dir)
        if deciding is not None and not deciding.negated:
            return deciding
        return None

    def _eval_path(self, norm_path: str, is_dir: bool) -> IgnoreRule | None:
        deciding: IgnoreRule | None = None
        for rule in self.rules:
            if rule.dir_only and not is_dir:
                continue
            if rule.base_dir:
                prefix = rule.base_dir + "/"
                if not norm_path.startswith(prefix):
                    continue
                target = norm_path[len(prefix) :]
            else:
                target = norm_path

            if rule.regex.search(target):
                deciding = rule
        return deciding

    def is_ignored(self, rel_path: str, is_dir: bool = False) -> bool:
        return self.match_rule(rel_path, is_dir=is_dir) is not None


def export_git_excludes(repo_root: str) -> None:
    """Sync .treeignore patterns and .tree/ into .git/info/exclude so GitHub pushes honor .treeignore."""
    git_info_dir = os.path.join(repo_root, ".git", "info")
    if not os.path.isdir(os.path.join(repo_root, ".git")):
        return
    os.makedirs(git_info_dir, exist_ok=True)
    exclude_path = os.path.join(git_info_dir, "exclude")

    lines = [
        "# Auto-managed by TreeVCS from .treeignore (do not edit manually)",
        ".tree/",
    ]
    treeignore = os.path.join(repo_root, ".treeignore")
    if os.path.isfile(treeignore):
        try:
            with open(treeignore, "r", encoding="utf-8-sig", errors="replace") as f:
                for raw in f:
                    s = raw.rstrip("\r\n")
                    if s.strip() and not s.strip().startswith("#"):
                        lines.append(s)
        except OSError:
            pass
    local_exclude = os.path.join(repo_root, ".tree", "info", "exclude")
    if os.path.isfile(local_exclude):
        try:
            with open(local_exclude, "r", encoding="utf-8-sig", errors="replace") as f:
                for raw in f:
                    s = raw.rstrip("\r\n")
                    if s.strip() and not s.strip().startswith("#"):
                        lines.append(s)
        except OSError:
            pass

    write_atomic(exclude_path, "\n".join(lines) + "\n", mode="w")
