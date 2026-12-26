"""TreeVCS CLI entry point.

Created and licensed by Sadik Laskar.
"""

import os
import sys

# Ensure src/ is importable when executed directly as `python src/tree.py`
_SRC_DIR = os.path.dirname(os.path.abspath(__file__))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from treevcs.commands import dispatch, run_shell  # noqa: E402


def main() -> int:
    args = sys.argv[1:]
    if not args:
        return run_shell()
    return dispatch(args)


if __name__ == "__main__":
    sys.exit(main())
