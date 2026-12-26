"""Terminal ANSI colors and visual directory tree renderer."""

import os
import sys

_VT_ENABLED = False


def enable_windows_ansi() -> None:
    """Enable ANSI escape processing on Windows consoles when attached to a TTY."""
    global _VT_ENABLED
    if _VT_ENABLED or os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        for handle_id in (-11, -12):  # STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
            handle = kernel32.GetStdHandle(handle_id)
            mode = ctypes.c_ulong()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        _VT_ENABLED = True
    except Exception:
        pass


class Color:
    """Conditional ANSI color formatter."""

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        if enabled:
            enable_windows_ansi()

    def _wrap(self, code: str, text: str) -> str:
        if not self.enabled:
            return text
        return f"\033[{code}m{text}\033[0m"

    def red(self, text: str) -> str:
        return self._wrap("31", text)

    def green(self, text: str) -> str:
        return self._wrap("32", text)

    def yellow(self, text: str) -> str:
        return self._wrap("33", text)

    def blue(self, text: str) -> str:
        return self._wrap("34", text)

    def magenta(self, text: str) -> str:
        return self._wrap("35", text)

    def cyan(self, text: str) -> str:
        return self._wrap("36", text)

    def dim(self, text: str) -> str:
        return self._wrap("90", text)

    def bold(self, text: str) -> str:
        return self._wrap("1", text)


def should_use_color(color_setting: str = "auto") -> bool:
    if os.environ.get("NO_COLOR") is not None:
        return False
    setting = (color_setting or "auto").lower()
    if setting in ("never", "false", "0", "off"):
        return False
    if setting in ("always", "true", "1", "on"):
        return True
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def render_directory_tree(
    start_dir: str,
    ignore_matcher,
    status_badges: dict[str, str] | None = None,
    repo_root: str | None = None,
    color: Color | None = None,
    prefix: str = "",
) -> None:
    """Render an ASCII/Unicode visual tree with ignore filtering and Git-like status badges."""
    color = color or Color(False)
    status_badges = status_badges or {}
    base_root = repo_root or start_dir

    try:
        entries = sorted(
            os.listdir(start_dir),
            key=lambda name: (not os.path.isdir(os.path.join(start_dir, name)), name.lower()),
        )
    except PermissionError:
        return

    visible = []
    for entry in entries:
        full_path = os.path.join(start_dir, entry)
        is_dir = os.path.isdir(full_path)
        rel = os.path.relpath(full_path, base_root).replace("\\", "/")
        if rel == ".":
            continue
        if ignore_matcher.is_ignored(rel, is_dir=is_dir):
            continue
        visible.append((entry, full_path, is_dir, rel))

    total = len(visible)
    for idx, (entry, full_path, is_dir, rel) in enumerate(visible):
        is_last = idx == total - 1
        connector = "└── " if is_last else "├── "
        if is_dir:
            print(f"{prefix}{connector}{color.blue(entry + '/')}")
            ext = "    " if is_last else "│   "
            render_directory_tree(
                full_path,
                ignore_matcher,
                status_badges=status_badges,
                repo_root=base_root,
                color=color,
                prefix=prefix + ext,
            )
        else:
            badge = status_badges.get(rel, "")
            badge_str = ""
            if badge == "staged":
                badge_str = f"  {color.green('[staged]')}"
            elif badge == "modified":
                badge_str = f"  {color.red('[modified]')}"
            elif badge == "untracked":
                badge_str = f"  {color.yellow('[untracked]')}"
            elif badge == "conflict":
                badge_str = f"  {color.red('[conflict]')}"
            print(f"{prefix}{connector}{entry}{badge_str}")
