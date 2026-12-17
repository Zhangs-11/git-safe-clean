import argparse
import json
import os
import subprocess
from pathlib import Path


def repos(root):
    def fail(error):
        raise error

    for folder, dirs, files in os.walk(root, onerror=fail):
        if ".git" in dirs or ".git" in files:
            yield Path(folder)
        if ".git" in dirs:
            dirs.remove(".git")


def inspect(path, refresh=False):
    def git(*args):
        return subprocess.check_output(
            ["git", "--no-optional-locks", "-C", str(path), *args],
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            timeout=90,
            stderr=subprocess.PIPE,
        )

    result = {"path": str(path), "remote": "未核验", "status": "需复核"}
    try:
        result["changed"] = bool(
            git("status", "--porcelain", "-z", "--untracked-files=all")
        )
        result["ignored"] = git(
            "ls-files",
            "--others",
            "--ignored",
            "--exclude-standard",
            "--directory",
            "-z",
        ).count(b"\0")
        result["stashes"] = len(git("stash", "list", "--format=%H").splitlines())
        result["worktrees"] = git("worktree", "list", "--porcelain", "-z").count(
            b"\0\0"
        )
        result["tags"] = len(git("tag", "--list").splitlines())
        result["nested"] = any(
            entry.startswith(b"160000 ")
            for entry in git("ls-files", "--stage", "-z").split(b"\0")
        )
        result["shallow"] = (
            git("rev-parse", "--is-shallow-repository").strip() == b"true"
        )
        remotes = git("remote").decode().splitlines()
        if not refresh or not remotes:
            return result
        git("fetch", "--all", "--no-recurse-submodules", "--no-write-fetch-head")
        heads = set()
        for remote in remotes:
            for line in git("ls-remote", "--heads", "--", remote).splitlines():
                heads.add(line.split()[0].decode("ascii"))
        if not heads:
            return result
        for label, refs in [
            ("head_only", ["HEAD"]),
            ("local_only", ["HEAD", "--branches"]),
        ]:
            result[label] = int(
                git("rev-list", "--count", *refs, "--not", *sorted(heads))
            )
        result["remote"] = "已比对远端分支"
        risks = [
            "changed",
            "ignored",
            "stashes",
            "tags",
            "nested",
            "local_only",
            "shallow",
        ]
        if result["worktrees"] == 1 and not any(result[k] for k in risks):
            result["status"] = "未发现已检查的风险"
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        result["error"] = type(exc).__name__
        result["status"] = "检查失败"
    return result


def main():
    parser = argparse.ArgumentParser(description="检查 Git 项目，始终保留文件")
    parser.add_argument("directory", type=Path, nargs="?", default=Path.cwd())
    parser.add_argument(
        "--refresh", action="store_true", help="对可信仓库执行 fetch 并查询远端分支"
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    paths = list(repos(args.directory.resolve()))
    if not paths:
        parser.error("没有找到 Git 工作目录")
    reports = [inspect(path, args.refresh) for path in paths]
    if args.json:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
    else:
        for row in reports:
            print(row["status"], repr(row["path"]), row["remote"])
            print(
                "  ",
                " ".join(
                    f"{k}={v}"
                    for k, v in row.items()
                    if k not in ("path", "remote", "status")
                ),
            )
    if any("error" in row for row in reports):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
