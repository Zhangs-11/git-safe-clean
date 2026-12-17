import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

__version__ = "0.2.0"

SKIP_DIRS = frozenset(
    {
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
    }
)

_RISKY_REMOTE_STATES = frozenset(
    {
        "无远端",
        "远端无分支",
        "未核验（无本地跟踪引用）",
        "部分远端分支未完全核验",
        "部分远端提交缺失，未完整核验",
    }
)


def repos(root, *, max_depth=None, warnings=None):
    """Yield Git working tree directories under ``root`` without following symlinks."""
    root_path = Path(root)

    def on_error(error):
        if warnings is not None:
            location = getattr(error, "filename", None) or str(root_path)
            detail = error.strerror or str(error)
            warnings.append(f"{location} ({type(error).__name__}: {detail})")

    for folder, dirs, files in os.walk(root_path, followlinks=False, onerror=on_error):
        folder_path = Path(folder)
        if ".git" in dirs or ".git" in files:
            yield folder_path

        depth = (
            0 if folder_path == root_path else len(folder_path.relative_to(root_path).parts)
        )
        if max_depth is not None and depth >= max_depth:
            dirs[:] = []
            continue

        dirs[:] = sorted(
            name
            for name in dirs
            if name != ".git"
            and name not in SKIP_DIRS
            and not (folder_path / name).is_symlink()
        )


def _parse_status_z(raw: bytes) -> tuple[int, int]:
    """Return ``(modified_count, untracked_count)`` from ``git status --porcelain -z``."""
    modified = 0
    untracked = 0
    entries = raw.split(b"\0")
    i = 0
    while i < len(entries):
        entry = entries[i]
        if not entry:
            i += 1
            continue
        status = entry[:2]
        if status == b"??":
            untracked += 1
        elif status != b"!!":
            modified += 1
            if b"R" in status or b"C" in status:
                i += 1  # Skip original path in rename/copy records.
        i += 1
    return modified, untracked


def _count_worktrees(run_git) -> int:
    proc = run_git("worktree", "list", "--porcelain", "-z", check=False)
    if proc.returncode == 0:
        count = proc.stdout.count(b"\0\0")
        return count if count > 0 else (1 if proc.stdout.strip(b"\0") else 0)
    out = run_git("worktree", "list", "--porcelain").stdout
    return sum(1 for line in out.splitlines() if line.startswith(b"worktree "))


def _filter_existing_objects(run_git, oids: list[str]) -> tuple[list[str], int]:
    """Check which object IDs exist locally to avoid ``git rev-list`` bad-object errors."""
    if not oids:
        return [], 0
    payload = ("\n".join(oids) + "\n").encode("ascii")
    proc = run_git("cat-file", "--batch-check", input_data=payload)
    existing = []
    missing = 0
    for line in proc.stdout.decode("ascii").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "missing":
            missing += 1
        elif parts:
            existing.append(parts[0])
    return existing, missing


def _build_reasons(result: dict, *, refresh: bool, missing_heads: int = 0) -> list[str]:
    reasons = []
    if result.get("changed"):
        reasons.append("未提交更改")
    if result.get("local_only", 0) > 0:
        reasons.append("未推送提交")
    if result.get("stashes", 0) > 0:
        reasons.append("stash")
    if result.get("ignored", 0) > 0:
        reasons.append("被忽略文件")
    if result.get("tags", 0) > 0:
        reasons.append("本地标签")
    if result.get("worktrees", 1) > 1:
        reasons.append("多工作树")
    if result.get("nested"):
        reasons.append("嵌套子模块")
    if result.get("shallow"):
        reasons.append("浅克隆")

    if not result.get("remotes"):
        reasons.append("无远端")
    elif not refresh:
        reasons.append("离线未核验远端")
    elif result.get("remote") == "远端无分支":
        reasons.append("远端无分支")
    elif missing_heads > 0:
        reasons.append("部分远端分支未核验")
    return reasons


def has_concrete_risk(row: dict) -> bool:
    """Return True if the repository has an error or concrete local risk."""
    if "error" in row:
        return True
    if any(
        row.get(key)
        for key in (
            "changed",
            "ignored",
            "stashes",
            "tags",
            "nested",
            "shallow",
            "head_only",
            "local_only",
        )
    ):
        return True
    if row.get("worktrees", 1) > 1:
        return True
    if not row.get("remotes"):
        return True
    if row.get("remote") in _RISKY_REMOTE_STATES:
        return True
    return False


def inspect(path, refresh=False):
    """Inspect a single Git working tree in read-only mode (optional fetch with ``refresh``)."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}

    def run_git(*args, check=True, input_data=None):
        return subprocess.run(
            ["git", "--no-optional-locks", "-C", str(path), *args],
            env=env,
            timeout=90,
            input=input_data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=check,
        )

    def git(*args):
        return run_git(*args).stdout

    result = {
        "path": str(path),
        "branch": "",
        "remotes": [],
        "remote": "未核验",
        "status": "需复核",
        "changed": False,
        "modified": 0,
        "untracked": 0,
        "ignored": 0,
        "stashes": 0,
        "worktrees": 0,
        "tags": 0,
        "nested": False,
        "shallow": False,
        "head_only": 0,
        "local_only": 0,
        "reasons": [],
    }
    missing_heads = 0
    try:
        has_head = (
            run_git("rev-parse", "--verify", "--quiet", "HEAD", check=False).returncode
            == 0
        )
        sym = run_git("symbolic-ref", "--quiet", "--short", "HEAD", check=False)
        if sym.returncode == 0:
            branch_name = sym.stdout.decode("utf-8", errors="replace").strip()
            if has_head:
                result["branch"] = branch_name
            else:
                result["branch"] = f"{branch_name} (unborn)" if branch_name else "(unborn)"
        else:
            result["branch"] = "HEAD (detached)" if has_head else "(unborn)"

        status_raw = git("status", "--porcelain", "-z", "--untracked-files=all")
        modified, untracked = _parse_status_z(status_raw)
        result["modified"] = modified
        result["untracked"] = untracked
        result["changed"] = bool(modified or untracked)

        result["ignored"] = git(
            "ls-files",
            "--others",
            "--ignored",
            "--exclude-standard",
            "--directory",
            "-z",
        ).count(b"\0")
        result["stashes"] = len(git("stash", "list", "--format=%H").splitlines())
        result["worktrees"] = _count_worktrees(run_git)
        result["tags"] = len(git("tag", "--list").splitlines())
        result["nested"] = any(
            entry.startswith(b"160000 ")
            for entry in git("ls-files", "--stage", "-z").split(b"\0")
        )
        result["shallow"] = (
            git("rev-parse", "--is-shallow-repository").strip() == b"true"
        )
        remotes = [
            name
            for name in git("remote").decode("utf-8", errors="replace").splitlines()
            if name
        ]
        result["remotes"] = remotes

        local_refs = (["HEAD"] if has_head else []) + ["--branches"]

        def count_commits(exclude_args):
            head_count = (
                int(git("rev-list", "--count", "HEAD", *exclude_args))
                if has_head
                else 0
            )
            local_count = int(git("rev-list", "--count", *local_refs, *exclude_args))
            return head_count, local_count

        has_remote_refs = bool(
            git("for-each-ref", "--count=1", "--format=%(refname)", "refs/remotes").strip()
        )

        if not remotes:
            result["head_only"], result["local_only"] = count_commits([])
            result["remote"] = "无远端"
        elif not refresh:
            if has_remote_refs:
                result["head_only"], result["local_only"] = count_commits(
                    ["--not", "--remotes"]
                )
                result["remote"] = "仅比对本地远端跟踪引用（离线）"
            else:
                result["head_only"], result["local_only"] = count_commits([])
                result["remote"] = "未核验（无本地跟踪引用）"
        else:
            git("fetch", "--all", "--no-recurse-submodules", "--no-write-fetch-head")
            heads = set()
            for remote in remotes:
                for line in git("ls-remote", "--heads", "--", remote).splitlines():
                    heads.add(line.split()[0].decode("ascii"))
            if not heads:
                result["head_only"], result["local_only"] = count_commits([])
                result["remote"] = "远端无分支"
            else:
                existing_heads, missing_heads = _filter_existing_objects(
                    run_git, sorted(heads)
                )
                if not existing_heads:
                    has_remote_refs = bool(
                        git(
                            "for-each-ref",
                            "--count=1",
                            "--format=%(refname)",
                            "refs/remotes",
                        ).strip()
                    )
                    exclude = ["--not", "--remotes"] if has_remote_refs else []
                    result["head_only"], result["local_only"] = count_commits(exclude)
                    result["remote"] = "部分远端提交缺失，未完整核验"
                else:
                    result["head_only"], result["local_only"] = count_commits(
                        ["--not", *existing_heads]
                    )
                    if missing_heads > 0:
                        result["remote"] = "部分远端分支未完全核验"
                    else:
                        result["remote"] = "已比对远端分支"
                        risks = (
                            "changed",
                            "ignored",
                            "stashes",
                            "tags",
                            "nested",
                            "head_only",
                            "local_only",
                            "shallow",
                        )
                        if result["worktrees"] == 1 and not any(
                            result[k] for k in risks
                        ):
                            result["status"] = "未发现已检查的风险"

        result["reasons"] = _build_reasons(
            result, refresh=refresh, missing_heads=missing_heads
        )
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        result["error"] = type(exc).__name__
        result["status"] = "检查失败"
        result["reasons"] = [f"检查失败({type(exc).__name__})"]
    return result


def _non_negative_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"需要非负整数，收到: {value!r}") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError(f"--max-depth 不能为负数: {parsed}")
    return parsed


def _format_human(reports: list[dict], visible: list[dict], *, only_risky: bool) -> str:
    total = len(reports)
    failed = sum(1 for row in reports if "error" in row)
    risky = sum(1 for row in reports if "error" not in row and has_concrete_risk(row))
    clean = total - failed - risky

    header = f"扫描完成: 共 {total} 个仓库 | 有风险 {risky} | 无本地风险 {clean} | 失败 {failed}"
    if only_risky and len(visible) < total:
        header += f"（仅显示 {len(visible)} 个风险/失败项）"

    lines = [header]
    if not visible:
        lines.append("没有发现存在本地风险或检查失败的仓库。")
        return "\n".join(lines)

    for row in visible:
        lines.append("")
        branch_part = f"  (branch: {row['branch']})" if row.get("branch") else ""
        lines.append(f"[{row['status']}] {row['path']}{branch_part}")

        if "error" in row:
            lines.append(f"  错误: {row['error']}")
            continue

        remote_line = f"  远端: {row['remote']}"
        if row.get("reasons"):
            remote_line += f" | 风险/提示: {', '.join(row['reasons'])}"
        lines.append(remote_line)

        metrics = [
            f"modified={row['modified']}",
            f"untracked={row['untracked']}",
            f"head_only={row['head_only']}",
            f"local_only={row['local_only']}",
            f"stashes={row['stashes']}",
            f"ignored={row['ignored']}",
            f"tags={row['tags']}",
            f"worktrees={row['worktrees']}",
        ]
        if row.get("nested"):
            metrics.append("nested=True")
        if row.get("shallow"):
            metrics.append("shallow=True")
        lines.append("  详情: " + " ".join(metrics))

    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="git-safe-clean",
        description="只读检查 Git 仓库的未提交改动、未推送提交、stash 与被忽略文件，始终保留文件",
    )
    parser.add_argument(
        "directory",
        type=Path,
        nargs="?",
        default=Path.cwd(),
        help="要扫描的目录（默认当前工作目录）",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="对可信仓库执行只读 fetch 并查询远端分支",
    )
    parser.add_argument(
        "--max-depth",
        type=_non_negative_int,
        default=None,
        metavar="N",
        help="最大递归深度（0 仅检查目标目录本身）",
    )
    parser.add_argument(
        "--only-risky",
        action="store_true",
        help="仅显示存在本地风险或检查失败的仓库",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 格式输出结果",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def main(argv=None):
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    if shutil.which("git") is None:
        print("错误: 未找到 git 命令，请先安装 Git 并确保其在 PATH 中。", file=sys.stderr)
        raise SystemExit(2)

    target = args.directory.expanduser()
    if not target.exists():
        print(f"错误: 目录不存在: {target}", file=sys.stderr)
        raise SystemExit(2)
    if not target.is_dir():
        print(f"错误: 路径不是目录: {target}", file=sys.stderr)
        raise SystemExit(2)

    scan_warnings: list[str] = []
    paths = list(
        repos(target.resolve(), max_depth=args.max_depth, warnings=scan_warnings)
    )
    for warning in scan_warnings:
        print(f"警告: 跳过无法读取的目录 {warning}", file=sys.stderr)

    if not paths:
        print("错误: 没有找到 Git 工作目录", file=sys.stderr)
        raise SystemExit(2)

    reports = [inspect(path, args.refresh) for path in paths]
    visible = [row for row in reports if has_concrete_risk(row)] if args.only_risky else reports

    if args.json:
        print(json.dumps(visible, ensure_ascii=False, indent=2))
    else:
        print(_format_human(reports, visible, only_risky=args.only_risky))

    if any("error" in row for row in reports):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
