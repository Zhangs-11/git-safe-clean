import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import git_safe_clean as tool


def _git(cwd: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test User",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test User",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
        "GIT_TERMINAL_PROMPT": "0",
    }
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout


def _init_repo(path: Path, *, commit: bool = True, branch: str = "main") -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", branch)
    if commit:
        (path / "README.txt").write_text("hello\n", encoding="utf-8")
        _git(path, "add", "README.txt")
        _git(path, "commit", "-m", "initial commit")
    return path


def _make_pushed_repo(base: Path, name: str = "app") -> tuple[Path, Path]:
    bare = base / f"{name}-remote.git"
    bare.mkdir(parents=True, exist_ok=True)
    _git(bare, "init", "--bare", "-b", "main")

    local = _init_repo(base / name, commit=True, branch="main")
    _git(local, "remote", "add", "origin", str(bare))
    _git(local, "push", "-u", "origin", "main")
    return local, bare


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, tool.__file__, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )


class GitSafeCleanTests(unittest.TestCase):
    def test_help_and_version(self):
        help_proc = _run_cli("--help")
        self.assertEqual(help_proc.returncode, 0)
        self.assertIn("--max-depth", help_proc.stdout)
        self.assertIn("--only-risky", help_proc.stdout)
        self.assertIn("--refresh", help_proc.stdout)
        self.assertIn("--json", help_proc.stdout)

        ver_proc = _run_cli("--version")
        self.assertEqual(ver_proc.returncode, 0)
        self.assertIn(tool.__version__, ver_proc.stdout)

    def test_clean_pushed_repo_offline_and_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo, _ = _make_pushed_repo(root, "clean-app")

            offline = tool.inspect(repo, refresh=False)
            self.assertNotIn("error", offline)
            self.assertEqual(offline["branch"], "main")
            self.assertEqual(offline["remotes"], ["origin"])
            self.assertEqual(offline["remote"], "仅比对本地远端跟踪引用（离线）")
            self.assertEqual(offline["status"], "需复核")
            self.assertFalse(offline["changed"])
            self.assertEqual(offline["modified"], 0)
            self.assertEqual(offline["untracked"], 0)
            self.assertEqual(offline["head_only"], 0)
            self.assertEqual(offline["local_only"], 0)
            self.assertEqual(offline["worktrees"], 1)
            self.assertEqual(offline["reasons"], ["离线未核验远端"])
            self.assertFalse(tool.has_concrete_risk(offline))

            online = tool.inspect(repo, refresh=True)
            self.assertNotIn("error", online)
            self.assertEqual(online["remote"], "已比对远端分支")
            self.assertEqual(online["status"], "未发现已检查的风险")
            self.assertEqual(online["head_only"], 0)
            self.assertEqual(online["local_only"], 0)
            self.assertEqual(online["reasons"], [])
            self.assertFalse(tool.has_concrete_risk(online))

    def test_uncommitted_untracked_and_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo, _ = _make_pushed_repo(root, "dirty-app")
            (repo / "extra.txt").write_text("v1\n", encoding="utf-8")
            _git(repo, "add", "extra.txt")
            _git(repo, "commit", "-m", "add extra")
            _git(repo, "push")

            # Tracked modification, staged rename, and untracked file.
            (repo / "README.txt").write_text("modified\n", encoding="utf-8")
            _git(repo, "mv", "extra.txt", "renamed.txt")
            (repo / "notes.tmp").write_text("untracked\n", encoding="utf-8")

            row = tool.inspect(repo, refresh=False)
            self.assertTrue(row["changed"])
            self.assertEqual(row["modified"], 2)
            self.assertEqual(row["untracked"], 1)
            self.assertIn("未提交更改", row["reasons"])
            self.assertTrue(tool.has_concrete_risk(row))

    def test_unpushed_commits_on_head_and_other_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo, _ = _make_pushed_repo(root, "branches-app")

            # Create another local branch with 2 unpushed commits, return to clean main.
            _git(repo, "checkout", "-b", "feature/wip")
            for idx in range(2):
                (repo / f"f{idx}.txt").write_text(f"{idx}\n", encoding="utf-8")
                _git(repo, "add", f"f{idx}.txt")
                _git(repo, "commit", "-m", f"wip {idx}")
            _git(repo, "checkout", "main")

            for refresh in (False, True):
                row = tool.inspect(repo, refresh=refresh)
                self.assertEqual(row["branch"], "main")
                self.assertEqual(row["head_only"], 0)
                self.assertEqual(row["local_only"], 2)
                self.assertIn("未推送提交", row["reasons"])
                self.assertTrue(tool.has_concrete_risk(row))

            # Add 1 unpushed commit on HEAD as well.
            (repo / "main-only.txt").write_text("local\n", encoding="utf-8")
            _git(repo, "add", "main-only.txt")
            _git(repo, "commit", "-m", "local main commit")

            for refresh in (False, True):
                row = tool.inspect(repo, refresh=refresh)
                self.assertEqual(row["head_only"], 1)
                self.assertEqual(row["local_only"], 3)

    def test_detached_head_unpushed_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo, _ = _make_pushed_repo(root, "detached-app")
            _git(repo, "checkout", "--detach", "HEAD")
            (repo / "detached.txt").write_text("detached\n", encoding="utf-8")
            _git(repo, "add", "detached.txt")
            _git(repo, "commit", "-m", "detached commit")

            row = tool.inspect(repo, refresh=True)
            self.assertEqual(row["branch"], "HEAD (detached)")
            self.assertEqual(row["head_only"], 1)
            self.assertEqual(row["local_only"], 1)
            self.assertIn("未推送提交", row["reasons"])

    def test_stash_ignored_tags_and_worktrees(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo, _ = _make_pushed_repo(root, "extras-app")

            (repo / ".gitignore").write_text("*.secret\n", encoding="utf-8")
            _git(repo, "add", ".gitignore")
            _git(repo, "commit", "-m", "add gitignore")
            _git(repo, "push")

            # Ignored file
            (repo / "local.secret").write_text("secret\n", encoding="utf-8")

            # Stash
            (repo / "README.txt").write_text("stashed change\n", encoding="utf-8")
            _git(repo, "stash", "push", "-m", "wip stash")

            # Local tag
            _git(repo, "tag", "v0.1.0-local")

            # Linked worktree
            wt_dir = root / "extras-app-wt"
            _git(repo, "worktree", "add", "-b", "wt-branch", str(wt_dir))

            row = tool.inspect(repo, refresh=True)
            self.assertEqual(row["ignored"], 1)
            self.assertEqual(row["stashes"], 1)
            self.assertEqual(row["tags"], 1)
            self.assertEqual(row["worktrees"], 2)
            for expected in ("stash", "被忽略文件", "本地标签", "多工作树"):
                self.assertIn(expected, row["reasons"])
            self.assertEqual(row["status"], "需复核")

            found = set(tool.repos(root))
            self.assertIn(repo, found)
            self.assertIn(wt_dir, found)

    def test_unborn_empty_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty_repo = _init_repo(root / "empty-repo", commit=False, branch="main")

            row = tool.inspect(empty_repo, refresh=False)
            self.assertNotIn("error", row)
            self.assertEqual(row["branch"], "main (unborn)")
            self.assertEqual(row["head_only"], 0)
            self.assertEqual(row["local_only"], 0)
            self.assertEqual(row["remotes"], [])
            self.assertEqual(row["remote"], "无远端")
            self.assertEqual(row["status"], "需复核")
            self.assertIn("无远端", row["reasons"])

    def test_no_remotes_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            local_only_repo = _init_repo(root / "local-only", commit=True)
            (local_only_repo / "second.txt").write_text("2\n", encoding="utf-8")
            _git(local_only_repo, "add", "second.txt")
            _git(local_only_repo, "commit", "-m", "second")

            row = tool.inspect(local_only_repo, refresh=True)
            self.assertNotIn("error", row)
            self.assertEqual(row["remotes"], [])
            self.assertEqual(row["remote"], "无远端")
            self.assertEqual(row["head_only"], 2)
            self.assertEqual(row["local_only"], 2)
            self.assertIn("无远端", row["reasons"])
            self.assertIn("未推送提交", row["reasons"])
            self.assertTrue(tool.has_concrete_risk(row))

    def test_remote_without_local_tracking_refs_and_empty_remote(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare = root / "empty-remote.git"
            bare.mkdir()
            _git(bare, "init", "--bare", "-b", "main")

            local = _init_repo(root / "never-pushed", commit=True)
            _git(local, "remote", "add", "origin", str(bare))

            offline = tool.inspect(local, refresh=False)
            self.assertNotIn("error", offline)
            self.assertEqual(offline["remote"], "未核验（无本地跟踪引用）")
            self.assertEqual(offline["head_only"], 1)
            self.assertEqual(offline["local_only"], 1)
            self.assertTrue(tool.has_concrete_risk(offline))

            online = tool.inspect(local, refresh=True)
            self.assertNotIn("error", online)
            self.assertEqual(online["remote"], "远端无分支")
            self.assertEqual(online["head_only"], 1)
            self.assertEqual(online["local_only"], 1)
            self.assertIn("远端无分支", online["reasons"])

    def test_refresh_missing_remote_object_does_not_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed, bare = _make_pushed_repo(root, "seed")
            _git(seed, "checkout", "-b", "other")
            (seed / "other.txt").write_text("other branch\n", encoding="utf-8")
            _git(seed, "add", "other.txt")
            _git(seed, "commit", "-m", "other commit")
            _git(seed, "push", "-u", "origin", "other")

            # Single-branch clone (--no-local) only fetches `main`, so `other`'s commit
            # OID returned by `ls-remote --heads` does not exist in local objects.
            narrow = root / "narrow-clone"
            _git(
                root,
                "clone",
                "--no-local",
                "--single-branch",
                "--branch",
                "main",
                str(bare),
                str(narrow),
            )

            row = tool.inspect(narrow, refresh=True)
            self.assertNotIn("error", row)
            self.assertEqual(row["remote"], "部分远端分支未完全核验")
            self.assertEqual(row["status"], "需复核")
            self.assertEqual(row["head_only"], 0)
            self.assertEqual(row["local_only"], 0)
            self.assertIn("部分远端分支未核验", row["reasons"])

    def test_max_depth_skip_dirs_and_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            depth1 = _init_repo(root / "repo-d1")
            depth2 = _init_repo(root / "group" / "repo-d2")
            skipped_nm = _init_repo(root / "node_modules" / "pkg-repo")
            skipped_venv = _init_repo(root / ".venv" / "venv-repo")
            outside = _init_repo(root / "outside-target")
            scan_dir = root / "scan"
            scan_dir.mkdir()
            d1_in_scan = _init_repo(scan_dir / "repo-a")
            d2_in_scan = _init_repo(scan_dir / "nested" / "repo-b")
            _init_repo(scan_dir / "node_modules" / "ignored-pkg")
            _init_repo(scan_dir / ".venv" / "ignored-venv")

            symlink_path = scan_dir / "linked-repo"
            symlink_created = False
            try:
                os.symlink(outside, symlink_path, target_is_directory=True)
                symlink_created = True
            except OSError:
                symlink_created = False

            # max_depth=0 checks only target directory itself
            self.assertEqual(list(tool.repos(scan_dir, max_depth=0)), [])
            self.assertEqual(list(tool.repos(depth1, max_depth=0)), [depth1])

            # max_depth=1 finds direct children, skips depth 2, skip_dirs, and symlinks
            found_d1 = list(tool.repos(scan_dir, max_depth=1))
            self.assertEqual(found_d1, [d1_in_scan])

            # Unlimited depth finds depth 1 and 2, still skips node_modules/.venv/symlinks
            found_all = list(tool.repos(scan_dir))
            self.assertEqual(found_all, [d2_in_scan, d1_in_scan])
            if symlink_created:
                self.assertNotIn(symlink_path, found_all)

            # Explicitly passed skip-dir path is still scanned when it is the root
            self.assertEqual(list(tool.repos(skipped_nm, max_depth=0)), [skipped_nm])
            self.assertEqual(list(tool.repos(skipped_venv, max_depth=0)), [skipped_venv])
            self.assertIn(depth2, list(tool.repos(root)))
            self.assertNotIn(skipped_nm, list(tool.repos(root)))
            self.assertNotIn(skipped_venv, list(tool.repos(root)))

    def test_unreadable_directory_warning_does_not_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ok_repo = _init_repo(root / "ok-repo")

            # Deterministic onerror check across all platforms (including Windows/root).
            real_walk = os.walk

            def fake_walk(top, *, followlinks=False, onerror=None):
                if onerror is not None:
                    err = PermissionError(13, "Permission denied", str(root / "locked"))
                    onerror(err)
                yield from real_walk(top, followlinks=followlinks, onerror=onerror)

            warnings: list[str] = []
            with mock.patch("git_safe_clean.os.walk", side_effect=fake_walk):
                found = list(tool.repos(root, warnings=warnings))
            self.assertEqual(found, [ok_repo])
            self.assertEqual(len(warnings), 1)
            self.assertIn("locked", warnings[0])

            # Real filesystem permission check on POSIX non-root.
            if os.name == "posix" and os.geteuid() != 0:
                locked = root / "chmod-locked"
                locked.mkdir()
                locked.chmod(0)
                try:
                    proc = _run_cli(str(root), "--json")
                    self.assertEqual(proc.returncode, 0)
                    payload = json.loads(proc.stdout)
                    self.assertEqual(len(payload), 1)
                    self.assertIn("警告:", proc.stderr)
                finally:
                    locked.chmod(stat.S_IRWXU)

    def test_cli_json_only_risky_and_human_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "workspace"
            workspace.mkdir()
            clean_repo, _ = _make_pushed_repo(workspace, "clean-repo")
            dirty_repo, _ = _make_pushed_repo(workspace, "dirty-repo")
            (dirty_repo / "draft.txt").write_text("draft\n", encoding="utf-8")

            # JSON output (all)
            proc_all = _run_cli(str(workspace), "--json")
            self.assertEqual(proc_all.returncode, 0, msg=proc_all.stderr)
            rows = json.loads(proc_all.stdout)
            self.assertEqual(len(rows), 2)
            required_keys = {
                "path",
                "branch",
                "remotes",
                "remote",
                "status",
                "changed",
                "modified",
                "untracked",
                "ignored",
                "stashes",
                "worktrees",
                "tags",
                "nested",
                "shallow",
                "head_only",
                "local_only",
                "reasons",
            }
            for row in rows:
                self.assertTrue(required_keys.issubset(row.keys()))

            # --only-risky filters out clean pushed repo even in offline mode
            proc_risky = _run_cli(str(workspace), "--only-risky", "--json")
            self.assertEqual(proc_risky.returncode, 0, msg=proc_risky.stderr)
            risky_rows = json.loads(proc_risky.stdout)
            self.assertEqual(len(risky_rows), 1)
            self.assertEqual(Path(risky_rows[0]["path"]).resolve(), dirty_repo.resolve())

            # Human output
            proc_human = _run_cli(str(workspace), "--refresh")
            self.assertEqual(proc_human.returncode, 0, msg=proc_human.stderr)
            self.assertIn("扫描完成: 共 2 个仓库 | 有风险 1 | 无本地风险 1 | 失败 0", proc_human.stdout)
            self.assertIn("(branch: main)", proc_human.stdout)
            self.assertNotIn(repr(str(clean_repo.resolve())), proc_human.stdout)

    def test_cli_errors_without_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "does-not-exist"
            proc_missing = _run_cli(str(missing))
            self.assertEqual(proc_missing.returncode, 2)
            self.assertIn("目录不存在", proc_missing.stderr)
            self.assertNotIn("Traceback", proc_missing.stderr)

            empty_dir = root / "no-git-here"
            empty_dir.mkdir()
            proc_empty = _run_cli(str(empty_dir))
            self.assertEqual(proc_empty.returncode, 2)
            self.assertIn("没有找到 Git 工作目录", proc_empty.stderr)
            self.assertNotIn("Traceback", proc_empty.stderr)

            proc_neg = _run_cli(str(root), "--max-depth", "-1")
            self.assertEqual(proc_neg.returncode, 2)
            self.assertNotIn("Traceback", proc_neg.stderr)

    def test_worktree_fallback_without_z(self):
        class FakeProc:
            def __init__(self, returncode, stdout):
                self.returncode = returncode
                self.stdout = stdout

        def fake_run_git(*args, check=True):
            if "-z" in args:
                return FakeProc(129, b"")
            return FakeProc(
                0,
                b"worktree /tmp/repo\nHEAD abc\nbranch refs/heads/main\n\n"
                b"worktree /tmp/repo-wt\nHEAD def\nbranch refs/heads/dev\n",
            )

        self.assertEqual(tool._count_worktrees(fake_run_git), 2)


if __name__ == "__main__":
    unittest.main()
