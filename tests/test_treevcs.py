"""Comprehensive unit & integration tests for TreeVCS."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT_SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if REPO_ROOT_SRC not in sys.path:
    sys.path.insert(0, REPO_ROOT_SRC)

from treevcs.commands import dispatch  # noqa: E402
from treevcs.crypto import UnsafePathError, list_all_object_hashes, safe_repo_path  # noqa: E402
from treevcs.ignore import IgnoreMatcher  # noqa: E402
from treevcs.lock import RepoLock  # noqa: E402
from treevcs.objects import find_repo_root, get_repo_status  # noqa: E402


class TreeVCSTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="treevcs_test_")
        self.repo = os.path.join(self.tmp_dir, "repo")
        os.makedirs(self.repo, exist_ok=True)
        self.global_cfg = os.path.join(self.tmp_dir, ".treeconfig")
        self._old_env = os.environ.get("TREE_CONFIG_GLOBAL")
        os.environ["TREE_CONFIG_GLOBAL"] = self.global_cfg
        self._old_cwd = os.getcwd()
        os.chdir(self.repo)

    def tearDown(self):
        os.chdir(self._old_cwd)
        if self._old_env is None:
            os.environ.pop("TREE_CONFIG_GLOBAL", None)
        else:
            os.environ["TREE_CONFIG_GLOBAL"] = self._old_env
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def run_cmd(self, *args: str) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = dispatch(list(args))
        return rc, buf.getvalue()

    def write(self, rel: str, content: str) -> str:
        full = os.path.join(self.repo, *rel.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
        return full

    def read(self, rel: str) -> str:
        with open(os.path.join(self.repo, *rel.split("/")), "r", encoding="utf-8") as f:
            return f.read()

    def test_init_config_add_commit_status_and_subdir_discovery(self):
        rc, out = self.run_cmd("init")
        self.assertEqual(rc, 0)
        self.assertIn("Initialized empty Tree repository", out)
        self.assertTrue(os.path.isdir(os.path.join(self.repo, ".tree")))
        self.assertTrue(os.path.isfile(os.path.join(self.repo, ".treeignore")))

        self.assertEqual(self.run_cmd("config", "--global", "user.name", "Sadik Laskar")[0], 0)
        self.assertEqual(self.run_cmd("config", "--global", "user.email", "sadik@example.com")[0], 0)
        rc, name_out = self.run_cmd("config", "--get", "user.name")
        self.assertEqual(rc, 0)
        self.assertEqual(name_out.strip(), "Sadik Laskar")

        self.write("src/app.py", "print('hello')\n")
        self.write("file with spaces.txt", "hello spaces\n")

        # Subdirectory discovery like git
        os.chdir(os.path.join(self.repo, "src"))
        self.assertEqual(find_repo_root("."), os.path.realpath(self.repo))
        rc, st_out = self.run_cmd("status", "--short")
        self.assertEqual(rc, 0)
        self.assertIn("?? src/app.py", st_out)

        os.chdir(self.repo)
        self.assertEqual(self.run_cmd("add", ".")[0], 0)
        rc, st_json = self.run_cmd("status", "--json")
        self.assertEqual(rc, 0)
        parsed = json.loads(st_json)
        self.assertEqual(parsed["staged"]["src/app.py"], "new file")
        self.assertEqual(parsed["staged"]["file with spaces.txt"], "new file")

        rc, c_out = self.run_cmd("commit", "-m", "Initial commit")
        self.assertEqual(rc, 0)
        self.assertIn("root-commit", c_out)

        # Modify tracked file and verify modified detection
        self.write("src/app.py", "print('updated')\n")
        rc, st_out2 = self.run_cmd("status")
        self.assertEqual(rc, 0)
        self.assertIn("modified:", st_out2)
        self.assertIn("src/app.py", st_out2)

        rc, diff_out = self.run_cmd("diff")
        self.assertEqual(rc, 0)
        self.assertIn("-print('hello')", diff_out)
        self.assertIn("+print('updated')", diff_out)

        # Verify SHA-256 object integrity
        rc, ver_out = self.run_cmd("verify")
        self.assertEqual(rc, 0)
        self.assertIn("integrity OK", ver_out)

    def test_treeignore_rules_negation_nested_and_check_ignore(self):
        self.run_cmd("init")
        self.write(
            ".treeignore",
            "*.log\n!important.log\n/root_only/\n**/cache/\ndocs/*.tmp\n",
        )
        self.write("app.log", "ignored\n")
        self.write("important.log", "keep me\n")
        self.write("root_only/secret.txt", "ignored\n")
        self.write("sub/root_only/kept.txt", "kept\n")
        self.write("a/b/cache/data.bin", "ignored\n")
        self.write("docs/draft.tmp", "ignored\n")
        self.write("docs/sub/note.tmp", "kept\n")

        matcher = IgnoreMatcher(self.repo)
        self.assertTrue(matcher.is_ignored("app.log"))
        self.assertFalse(matcher.is_ignored("important.log"))
        self.assertTrue(matcher.is_ignored("root_only/secret.txt"))
        self.assertFalse(matcher.is_ignored("sub/root_only/kept.txt"))
        self.assertTrue(matcher.is_ignored("a/b/cache/data.bin"))
        self.assertTrue(matcher.is_ignored("docs/draft.tmp"))
        self.assertFalse(matcher.is_ignored("docs/sub/note.tmp"))

        rc, ci_out = self.run_cmd("check-ignore", "-v", "app.log")
        self.assertEqual(rc, 0)
        self.assertIn(".treeignore:1:*.log", ci_out)

        rc_not, _ = self.run_cmd("check-ignore", "important.log")
        self.assertEqual(rc_not, 1)

        # Windows PowerShell / Notepad UTF-8 BOM support in .treeignore
        with open(os.path.join(self.repo, ".treeignore"), "wb") as bf:
            bf.write(b"\xef\xbb\xbf*.tmp\n")
        self.write("bom_test.tmp", "ignored\n")
        self.assertEqual(self.run_cmd("check-ignore", "bom_test.tmp")[0], 0)

        # .git/info/exclude synced with .treeignore
        exclude_file = os.path.join(self.repo, ".git", "info", "exclude")
        if os.path.isfile(exclude_file):
            with open(exclude_file, "r", encoding="utf-8") as f:
                exc_txt = f.read()
            self.assertIn(".tree/", exc_txt)
            self.assertIn("*.log", exc_txt)

    def test_branches_merge_conflict_resolution_and_abort(self):
        self.run_cmd("init")
        self.run_cmd("config", "user.name", "Sadik Laskar")
        self.run_cmd("config", "user.email", "sadik@example.com")

        self.write("main.txt", "line1\nline2\nline3\n")
        self.run_cmd("add", ".")
        self.run_cmd("commit", "-m", "base")

        # Feature branch modifies line3
        self.assertEqual(self.run_cmd("checkout", "-b", "feature")[0], 0)
        self.write("main.txt", "line1\nline2\nfeature_line3\n")
        self.write("extra.txt", "from feature\n")
        self.run_cmd("add", ".")
        self.run_cmd("commit", "-m", "feature change")

        # Main modifies line1 (non-overlapping -> clean 3-way auto-merge!)
        self.assertEqual(self.run_cmd("switch", "main")[0], 0)
        self.write("main.txt", "main_line1\nline2\nline3\n")
        self.run_cmd("add", ".")
        self.run_cmd("commit", "-m", "main change")

        rc, m_out = self.run_cmd("merge", "feature")
        self.assertEqual(rc, 0)
        merged = self.read("main.txt")
        self.assertIn("main_line1", merged)
        self.assertIn("feature_line3", merged)
        self.assertEqual(self.read("extra.txt"), "from feature\n")

        # Conflict test
        self.run_cmd("checkout", "-b", "conflict-br")
        self.write("main.txt", "branch-edit\nline2\nfeature_line3\n")
        self.run_cmd("add", ".")
        self.run_cmd("commit", "-m", "conflict branch")

        self.run_cmd("switch", "main")
        self.write("main.txt", "main-edit\nline2\nfeature_line3\n")
        self.run_cmd("add", ".")
        self.run_cmd("commit", "-m", "conflict main")

        rc_c, c_out = self.run_cmd("merge", "conflict-br")
        self.assertEqual(rc_c, 1)
        self.assertIn("CONFLICT", c_out)
        self.assertIn("<<<<<<<", self.read("main.txt"))

        # Commit blocked while conflict unresolved
        self.assertEqual(self.run_cmd("commit", "-m", "blocked")[0], 1)

        # Abort restores clean main
        self.assertEqual(self.run_cmd("merge", "--abort")[0], 0)
        self.assertTrue(self.read("main.txt").startswith("main-edit"))

    def test_stash_tag_rm_mv_restore_reset_and_fsck(self):
        self.run_cmd("init")
        self.write("a.txt", "v1\n")
        self.run_cmd("add", ".")
        self.run_cmd("commit", "-m", "c1")
        self.assertEqual(self.run_cmd("tag", "-a", "v1.0", "-m", "Release 1.0")[0], 0)

        self.write("a.txt", "v2-wip\n")
        self.assertEqual(self.run_cmd("stash", "push", "-m", "wip work")[0], 0)
        self.assertEqual(self.read("a.txt"), "v1\n")
        rc, sl = self.run_cmd("stash", "list")
        self.assertIn("wip work", sl)
        self.assertEqual(self.run_cmd("stash", "pop")[0], 0)
        self.assertEqual(self.read("a.txt"), "v2-wip\n")

        self.run_cmd("add", ".")
        self.run_cmd("commit", "-m", "c2")

        # mv and rm
        self.assertEqual(self.run_cmd("mv", "a.txt", "b.txt")[0], 0)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "a.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.repo, "b.txt")))
        self.run_cmd("commit", "-m", "rename a to b")

        # reset --hard HEAD~1
        self.assertEqual(self.run_cmd("reset", "--hard", "HEAD~1")[0], 0)
        self.assertTrue(os.path.exists(os.path.join(self.repo, "a.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.repo, "b.txt")))

        # Tamper detection via verify
        hashes = list_all_object_hashes(self.repo)
        self.assertGreater(len(hashes), 0)
        target_h = hashes[0]
        obj_file = os.path.join(self.repo, ".tree", "objects", target_h[:2], target_h[2:])
        with open(obj_file, "wb") as f:
            f.write(b"corrupted-data")
        rc_v, v_out = self.run_cmd("verify")
        self.assertEqual(rc_v, 1)
        self.assertIn("fsck failed", v_out)

    def test_security_path_traversal_and_lock(self):
        self.run_cmd("init")
        with self.assertRaises(UnsafePathError):
            safe_repo_path(self.repo, "../outside.txt")
        with self.assertRaises(UnsafePathError):
            safe_repo_path(self.repo, ".tree/HEAD")
        with self.assertRaises(UnsafePathError):
            safe_repo_path(self.repo, ".git/config")
        with RepoLock(self.repo, name="test"):
            self.assertTrue(os.path.isfile(os.path.join(self.repo, ".tree", "test.lock")))
        self.assertFalse(os.path.isfile(os.path.join(self.repo, ".tree", "test.lock")))

    def test_legacy_v1_migration(self):
        # Create a v1.0.0 repo layout manually and verify v2 reads & upgrades cleanly
        os.makedirs(os.path.join(self.repo, ".tree", "objects"), exist_ok=True)
        with open(os.path.join(self.repo, ".tree", "HEAD.json"), "w", encoding="utf-8") as f:
            json.dump({"current_branch": "main", "branches": {"main": None}}, f)
        with open(os.path.join(self.repo, ".tree", "index.json"), "w", encoding="utf-8") as f:
            json.dump({}, f)
        self.write("legacy.txt", "hello v1\n")
        rc, out = self.run_cmd("status")
        self.assertEqual(rc, 0)
        self.assertIn("legacy.txt", out)
        self.assertTrue(os.path.isfile(os.path.join(self.repo, ".tree", "HEAD")))

    def test_github_remote_push_and_clone_bridge(self):
        if not shutil.which("git"):
            self.skipTest("git binary not available")

        bare_remote = os.path.join(self.tmp_dir, "remote.git")
        subprocess.run(["git", "init", "--bare", "--initial-branch=main", bare_remote], check=True, capture_output=True)

        self.run_cmd("init")
        self.run_cmd("config", "user.name", "Sadik Laskar")
        self.run_cmd("config", "user.email", "sadik@example.com")
        self.write(".treeignore", "*.secret\nbuild/\n")
        self.write("README.md", "# Project\n")
        self.write("api.secret", "DO_NOT_UPLOAD\n")
        self.write("build/out.bin", "IGNORED\n")

        self.assertEqual(self.run_cmd("add", ".")[0], 0)
        self.assertEqual(self.run_cmd("commit", "-m", "First GitHub release")[0], 0)
        self.assertEqual(self.run_cmd("remote", "add", "origin", bare_remote)[0], 0)
        self.assertEqual(self.run_cmd("push", "-u", "origin", "main")[0], 0)

        # Clone into fresh folder using `tree clone`
        cloned_dir = os.path.join(self.tmp_dir, "cloned_repo")
        os.chdir(self.tmp_dir)
        rc_cl, _ = self.run_cmd("clone", bare_remote, cloned_dir)
        self.assertEqual(rc_cl, 0)
        self.assertTrue(os.path.isfile(os.path.join(cloned_dir, "README.md")))
        self.assertTrue(os.path.isfile(os.path.join(cloned_dir, ".treeignore")))
        self.assertTrue(os.path.isdir(os.path.join(cloned_dir, ".tree")))
        # Ignored files and .tree/ must NOT have been pushed to remote
        self.assertFalse(os.path.exists(os.path.join(cloned_dir, "api.secret")))
        self.assertFalse(os.path.exists(os.path.join(cloned_dir, "build", "out.bin")))

        # Push another commit from repo and pull into cloned_dir
        os.chdir(self.repo)
        self.write("CHANGELOG.md", "## v2.0.0\n")
        self.run_cmd("add", "CHANGELOG.md")
        self.run_cmd("commit", "-m", "Add changelog")
        self.assertEqual(self.run_cmd("push")[0], 0)

        os.chdir(cloned_dir)
        self.assertEqual(self.run_cmd("pull")[0], 0)
        self.assertTrue(os.path.isfile(os.path.join(cloned_dir, "CHANGELOG.md")))

    def test_grep_ls_files_clean_cherry_pick_show_reflog_tree(self):
        self.run_cmd("init")
        self.write("alpha.py", "def greet():\n    return 'hello world'\n")
        self.write("beta.txt", "line1\n")
        self.run_cmd("add", ".")
        self.run_cmd("commit", "-m", "initial")

        self.run_cmd("checkout", "-b", "side")
        self.write("gamma.txt", "cherry picked content\n")
        self.run_cmd("add", "gamma.txt")
        self.run_cmd("commit", "-m", "add gamma")
        rc_rev, side_hash = self.run_cmd("rev-parse", "HEAD")
        self.assertEqual(rc_rev, 0)

        self.run_cmd("switch", "main")
        self.assertEqual(self.run_cmd("cherry-pick", side_hash.strip())[0], 0)
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "gamma.txt")))

        rc_g, g_out = self.run_cmd("grep", "-n", "greet")
        self.assertEqual(rc_g, 0)
        self.assertIn("alpha.py:1:def greet()", g_out)

        rc_ls, ls_out = self.run_cmd("ls-files")
        self.assertEqual(rc_ls, 0)
        self.assertIn("gamma.txt", ls_out)

        rc_sh, sh_out = self.run_cmd("show", "HEAD:gamma.txt")
        self.assertEqual(rc_sh, 0)
        self.assertIn("cherry picked content", sh_out)

        rc_rf, rf_out = self.run_cmd("reflog")
        self.assertEqual(rc_rf, 0)
        self.assertIn("HEAD@{0}", rf_out)

        self.write("scratch.tmp", "delete me\n")
        self.assertEqual(self.run_cmd("clean", "-f")[0], 0)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "scratch.tmp")))

        rc_tr, tr_out = self.run_cmd("tree")
        self.assertEqual(rc_tr, 0)
        self.assertIn("alpha.py", tr_out)

    def test_checkpoint_and_audit_innovation(self):
        self.run_cmd("init")
        self.write("app.py", "state = 'good'\n")
        self.run_cmd("add", "app.py")
        self.run_cmd("commit", "-m", "baseline")

        # Save an AI/dev checkpoint without creating a noisy commit
        self.write("app.py", "state = 'experiment-1'\n")
        self.write("temp_note.txt", "before refactor\n")
        rc_s, s_out = self.run_cmd("checkpoint", "save", "Before AI refactor")
        self.assertEqual(rc_s, 0)
        self.assertIn("cp-0001", s_out)

        # Mutate workspace destructively
        self.write("app.py", "state = 'broken!'\n")
        os.remove(os.path.join(self.repo, "temp_note.txt"))

        # Roll back workspace to checkpoint cp-0001 cleanly
        self.assertEqual(self.run_cmd("checkpoint", "restore", "cp-0001")[0], 0)
        self.assertEqual(self.read("app.py"), "state = 'experiment-1'\n")
        self.assertEqual(self.read("temp_note.txt"), "before refactor\n")

        # Verify audit JSON report
        rc_a, a_out = self.run_cmd("audit", "--json")
        self.assertEqual(rc_a, 0)
        audit_data = json.loads(a_out)
        self.assertEqual(audit_data["hash_algorithm"], "SHA-256")
        self.assertTrue(audit_data["integrity_ok"])
        self.assertEqual(audit_data["author"], "Sadik Laskar")


if __name__ == "__main__":
    unittest.main()
