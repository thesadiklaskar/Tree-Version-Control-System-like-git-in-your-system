<p align="center">
  <img src="docs/images/treevcs_banner.jpg" alt="TreeVCS — SHA-256 Local-First Version Control System" width="100%" />
</p>

# TreeVCS (`tree`) — High-Performance Git-Compatible Version Control System

**Built & Licensed by [Sadik Laskar](https://github.com/thesadiklaskar)**  
**Repository:** [https://github.com/thesadiklaskar/Tree-Version-Control-System-like-git-in-your-system](https://github.com/thesadiklaskar/Tree-Version-Control-System-like-git-in-your-system)

**TreeVCS** (`tree`) is a free, production-grade, local-first version control system engineered in Python and distributed as a standalone Windows executable (`tree.exe`) and automated setup installer (`tree_installer_v2.0.0.exe`). Designed as a fast, cryptographically verifiable alternative to Git, TreeVCS implements full A–Z version control workflows (`tree init`, `add`, `commit`, `status`, `diff`, `log`, `branch`, `checkout`, `switch`, `merge`, `stash`, `tag`, `reset`, `restore`, `cherry-pick`, `verify`, etc.), a full `.gitignore`-grade **`.treeignore`** engine, and **zero-API-key GitHub collaboration** (`clone`, `remote`, `push`, `pull`, `fetch`).

---

## Project Overview (For Engineers & Recruiters)

### What Problem Does TreeVCS Solve?
Modern repositories and autonomous AI coding agents require version control that is deterministic, concurrency-safe, cryptographically auditable, and effortless to install on Windows without configuration friction.

TreeVCS builds a complete content-addressed VCS engine from scratch while staying 100% compatible with developer muscle memory (`tree <command>` mirrors `git <command>`) and GitHub remote hosting — **without requiring users to create or paste API tokens**.

### Architectural & Engineering Highlights

| Capability | Engineering Implementation |
| --- | --- |
| **Cryptographic Object Store** | Content-addressed **SHA-256** hashing (`blob`, `commit`, `tag`) with `zlib` compression and 2-character fanout storage (`.tree/objects/xx/...`), stronger than Git's default SHA-1, plus `tree verify` / `tree audit` integrity auditing. |
| **AI-Agent Zero-Pollution Checkpoints** | Instant workspace snapshots (`tree checkpoint save` / `list` / `restore`) let AI agents and developers experiment safely and roll back in one command **without polluting commit history**. |
| **High-Speed Status Engine** | `.tree/index.json` v2 stores `(size, mtime_ns)` stat caches so `tree status` and `tree diff` skip unchanged files without re-hashing. |
| **Concurrency & AI-Agent Safety** | Exclusive `.tree/index.lock` file locking (`O_CREAT \| O_EXCL`) with stale-PID detection, atomic `os.replace` file writes, path-traversal protection (`safe_repo_path`), and `--json` / `--short` machine-readable outputs. |
| **3-Way Merge & Conflict Engine** | BFS Lowest Common Ancestor (`find_merge_base`), fast-forward detection, line-level 3-way auto-merge, Git-style conflict markers (`<<<<<<<`, `=======`, `>>>>>>>`), and `tree merge --abort` / `--continue`. |
| **Complete `.treeignore` Engine** | Regex-compiled matcher supporting `#` comments, `!` negations, `/anchored` rules, `dir/` directory rules, `**` double-star globs, nested `.treeignore` files, and `tree check-ignore -v` diagnostics. |
| **Zero-API-Key GitHub Bridge** | Syncs `.treeignore` rules + `.tree/` exclusions to `.git/info/exclude` (never uploading ignored files) and delegates `clone`/`push`/`pull`/`fetch` to native Git Credential Manager / browser OAuth / SSH. |
| **Production Windows Packaging** | Multi-resolution (16–256px) Git-style app icon & dedicated `.treeignore` file icon, PE metadata (`version.txt`), Inno Setup installer with EULA/Terms display, Explorer `.treeignore` icon registration, and System `PATH` prepending ahead of `System32\tree.com`. |

### How TreeVCS Innovates Beyond Traditional Git

| Feature | Traditional Git | TreeVCS (`tree`) |
| --- | --- | --- |
| **Default Hash Integrity** | SHA-1 (legacy default) | **SHA-256** typed objects + built-in `tree audit` |
| **AI Agent / Rapid Experimentation** | Pollutes history or requires manual `stash` juggling | **Named `tree checkpoint`** save/restore without touching branch history |
| **Machine-Readable Telemetry** | Porcelain text parsing | Native **`--json`** on `status`, `verify`, and `audit` |
| **Inline Directory Tree** | External `tree` tool (unaware of VCS state) | Built-in **`tree tree`** with live `[staged]`, `[modified]`, `[untracked]` badges |
| **GitHub Compatibility** | Requires Git | **100% compatible** via zero-API-key bridge + automatic `.treeignore` exclusion |

---

## System Architecture

```text
Working Directory
   │
   ├──► .treeignore Engine ──► Filters *.log, build/, secrets, .tree/, .git/
   │         │
   │         └──► Auto-synced to .git/info/exclude (never pushed to GitHub)
   │
   ├──► Stat-Cached Index (.tree/index.json v2, guarded by .tree/index.lock)
   │         │
   │         └──► SHA-256 + zlib Content-Addressed Store (.tree/objects/xx/...)
   │
   ├──► Refs & Reflog (.tree/HEAD, .tree/refs/heads/*, .tree/refs/tags/*, .tree/logs/)
   │
   └──► GitHub Transport Bridge (tree remote / push / pull / fetch / clone)
             └──► Native Git Credential Manager / SSH (Zero API Keys Required)
```

---

## Installation & Setup

### Option A: Windows Setup Installer (Recommended for End Users)

1. Download **`tree_installer_v2.0.0.exe`** (or standalone **`tree.exe`**) from the [Releases Page](https://github.com/thesadiklaskar/Tree-Version-Control-System-like-git-in-your-system/releases).
2. Run the setup wizard. You will see the **Terms, License & Privacy Policy** built and licensed by **Sadik Laskar**, and the installer will automatically:
   * Install `tree.exe`, `app_icon.ico`, and `treeignore_icon.ico`.
   * Prepend TreeVCS to System `PATH` so `tree` runs globally in PowerShell, Command Prompt, and Git Bash (taking precedence over Windows `System32\tree.com`).
   * Associate `.treeignore` files with their dedicated TreeVCS Ignore icon in Windows Explorer.
   * Add **"Open TreeVCS Shell here"** to the folder right-click context menu.
3. Open a **new** terminal and verify:
   ```powershell
   tree --version
   ```

### Option B: Build from Source (For Developers & Reviewers)

1. Clone the repository:
   ```powershell
   git clone https://github.com/thesadiklaskar/Tree-Version-Control-System-like-git-in-your-system.git
   cd Tree-Version-Control-System-like-git-in-your-system
   ```
2. Run the automated test suite:
   ```powershell
   python -m unittest discover -s tests -v
   ```
3. Build the standalone `tree.exe` (and Windows installer if Inno Setup 6+ is installed):
   ```powershell
   python -m pip install --upgrade pip pyinstaller
   .\scripts\build_release.ps1
   ```
   Or invoke PyInstaller directly:
   ```powershell
   python scripts/generate_icons.py
   pyinstaller --onefile --paths=src --name=tree --icon=scripts/app_icon.ico --version-file=version.txt --distpath=releases/v2.0.0 src/tree.py
   ```

---

## First-Time Configuration

Configure your identity once (stored in `~/.treeconfig`, with automatic fallback to existing Git config if unset):

```powershell
tree config --global user.name "Sadik Laskar"
tree config --global user.email "your.email@example.com"
tree config --list
```

---

## Complete Command Reference (`tree <command>`)

### 1. Initialize, Stage, Diff & Commit

```powershell
# Initialize repository (creates .tree/ and default .treeignore)
tree init

# Check working tree status (standard, short, or JSON for AI agents)
tree status
tree status -s
tree status --json

# Stage changes (files, directories, -A/--all, -u/--update, -f/--force, -n/--dry-run)
tree add .
tree add src/ app.py
tree add -A

# Inspect diffs (working tree, staged, diffstat, commit range)
tree diff
tree diff --staged
tree diff --stat

# Record commits (-m, -a, --amend, --allow-empty)
tree commit -m "Initial production commit"
tree commit -am "Update core module"
tree commit --amend -m "Refine commit message"
```

### 2. `.treeignore` Debugging & Visual Directory Tree

```powershell
# Display visual directory structure with [staged], [modified], [untracked], [conflict] badges
tree tree

# Debug which .treeignore rule excludes a file
tree check-ignore -v build/output.bin

# List tracked, untracked, or ignored files
tree ls-files
tree ls-files --others
tree ls-files --ignored
```

### 3. Branching, 3-Way Merging, Stashing & Tags

```powershell
# Branch management
tree branch
tree checkout -b feature/api
tree switch main

# Merge with automatic 3-way LCA resolution and conflict markers
tree merge feature/api
tree merge --abort
tree cherry-pick <commit>

# Stash & restore work-in-progress
tree stash push -m "WIP changes"
tree stash list
tree stash pop

# Tags, file ops, restore, reset & clean
tree tag -a v2.0.0 -m "Production release"
tree mv old_name.py new_name.py
tree rm --cached secret.txt
tree restore --staged file.py
tree restore file.py
tree reset --hard HEAD~1
tree clean -fd
```

### 4. AI-Safe Checkpoints, History, Search & Cryptographic Audit

```powershell
# Zero-pollution AI/dev workspace checkpoints (never pollutes commit history)
tree checkpoint save "Before agent refactor"
tree checkpoint list
tree checkpoint restore cp-0001
tree checkpoint drop cp-0001

# History, search & integrity auditing
tree log
tree log --oneline -n 10 --all
tree log --stat
tree show HEAD
tree show HEAD:README.md
tree reflog
tree grep -n "def "
tree rev-parse --show-toplevel
tree verify
tree audit
tree audit --json
```

### 5. GitHub Collaboration (Zero API Keys Required)

TreeVCS works with GitHub automatically using your system's Git Credential Manager, browser OAuth, or SSH keys — **no API keys required**:

```powershell
# Connect to a GitHub repository and push (honors .treeignore automatically)
tree remote add origin https://github.com/thesadiklaskar/your-repo.git
tree push -u origin main
tree push --tags

# Fetch & pull updates from GitHub into TreeVCS
tree fetch origin
tree pull origin main

# Clone any GitHub repo directly into a TreeVCS-tracked workspace
tree clone https://github.com/thesadiklaskar/your-repo.git
```

### 6. Interactive Shell

Running `tree` (or `tree shell`) with no arguments launches the continuous `tree>` command shell:

```powershell
tree
```

---

## VS Code & Explorer `.treeignore` Icon Integration

* **Windows Explorer:** The installer registers `.treeignore` with [scripts/treeignore_icon.ico](scripts/treeignore_icon.ico).
* **VS Code Workspace:** [.vscode/settings.json](.vscode/settings.json) associates `.treeignore` with `ignore` syntax highlighting, and [vscode-treevcs/](vscode-treevcs/package.json) provides a dedicated custom `.treeignore` icon extension.

---

## Project Structure

```text
Tree-Version-Control-System-like-git-in-your-system/
├── docs/
│   └── images/
│       └── treevcs_banner.jpg     # README hero banner visual
├── src/
│   ├── tree.py                    # CLI & interactive shell entry point
│   └── treevcs/
│       ├── __init__.py            # Package metadata & version (Sadik Laskar)
│       ├── crypto.py              # SHA-256 zlib object store & path traversal guard
│       ├── lock.py                # Atomic writes & concurrent .tree/index.lock
│       ├── ui.py                  # Windows ANSI colors & visual tree renderer
│       ├── ignore.py              # Full .treeignore engine & .git/info/exclude sync
│       ├── config.py              # Hierarchical ~/.treeconfig & .tree/config.json
│       ├── objects.py             # Stat-cached index, refs, reflog, v1 migration
│       ├── diff_merge.py          # Unified diff, diffstat, LCA & 3-way merge
│       ├── github_bridge.py       # Zero-API-key Git/GitHub bridge & VS Code sync
│       └── commands.py            # Complete A-Z `tree` command suite
├── tests/
│   └── test_treevcs.py            # Automated unit & GitHub integration tests
├── scripts/
│   ├── generate_icons.py          # Generates Git-style app & .treeignore .ico/.svg icons
│   ├── app_icon.ico               # Multi-res Git-inspired TreeVCS icon
│   ├── treeignore_icon.ico        # Multi-res dedicated .treeignore icon
│   ├── installer_script.iss       # Inno Setup Windows installer (PATH, EULA, icons)
│   ├── build_release.ps1          # One-command Windows build & verification script
│   └── assets/                    # Vector SVG sources for TreeVCS & .treeignore
├── vscode-treevcs/                # Lightweight VS Code .treeignore icon & language support
├── .github/workflows/release.yml  # Automated Windows .exe & installer CI/CD pipeline
├── LICENSE                        # MIT License (Copyright (c) 2026 Sadik Laskar)
├── TERMS_AND_POLICIES.txt         # Installer Terms, License & Zero-Telemetry Privacy Policy
├── version.txt                    # Windows PE executable metadata
└── README.md                      # Documentation
```

---

## Author & License

* **Creator, Builder & Licensor:** Sadik Laskar ([@thesadiklaskar](https://github.com/thesadiklaskar))
* **GitHub Repository:** [https://github.com/thesadiklaskar/Tree-Version-Control-System-like-git-in-your-system](https://github.com/thesadiklaskar/Tree-Version-Control-System-like-git-in-your-system)
* **License:** Distributed under the [MIT License](LICENSE). See [TERMS_AND_POLICIES.txt](TERMS_AND_POLICIES.txt) for installer terms and privacy policy.
