# git-safe-clean

**清理本地代码目录前的只读安全审计工具 / Read-only pre-cleanup audit CLI for Git repositories.**

清理电脑、迁移设备或删除旧项目目录前，单看 `git status` 往往不够：其他本地分支的未推送提交、`git stash`、被 `.gitignore` 忽略的 `.env`/本地配置、未推送的本地 tag、多 worktree 或没有配置远端的实验仓库，都可能在删除目录时永久丢失。

`git-safe-clean` 基于 Python 3.11+ 标准库编写，**零外部依赖**，默认**完全只读、离线扫描**整个项目目录树，帮你一眼定位哪些仓库还留有只存在本地的数据。

---

## 核心特性 / Features

- **默认严格只读（Read-only by default）**：绝不删除目录、绝不切换分支、绝不修改工作区文件，所有检查均使用 `git --no-optional-locks` 与 `GIT_TERMINAL_PROMPT=0`。
- **离线也能发现未推送提交**：即使不加 `--refresh`，也会对照本地已有的 `refs/remotes` 远端跟踪引用计算 `head_only` 与 `local_only`，同时诚实标注为离线状态（`需复核`）。
- **可选远端核验（`--refresh`）**：对可信目录执行 `git fetch --all --no-recurse-submodules --no-write-fetch-head` 与 `git ls-remote --heads`，并对本地缺失的远端对象做安全过滤，避免竞态或单分支浅配置导致崩溃。
- **全面覆盖易遗漏风险**：未提交/未跟踪改动、当前分支及其他本地分支的未推送提交、detached HEAD、unborn 空仓库、`stash`、被忽略文件（如 `.env`）、本地标签、多 worktree、嵌套子模块、浅克隆与无远端仓库。
- **可靠目录遍历**：支持 `--max-depth N`，自动跳过 `node_modules`、`.venv`、`venv`、`__pycache__` 等重型目录（显式指定为扫描根目录时除外），不跟随目录软链接，遇到无权限目录输出警告而不中断整次扫描。
- **适合人工查看也适合脚本集成**：提供清晰汇总视图、`--only-risky` 聚焦风险仓库，以及结构化 `--json` 输出。

---

## 安装 / Installation

需要 **Python 3.11+** 与 **Git**。

### 使用 `pipx`（推荐）

```sh
pipx install git+https://github.com/Zhangs-11/git-safe-clean.git
```

### 使用 `uv tool`

```sh
uv tool install git+https://github.com/Zhangs-11/git-safe-clean.git
```

### 使用 `pip`

```sh
pip install git+https://github.com/Zhangs-11/git-safe-clean.git
```

### 免安装直接运行源码

```sh
git clone https://github.com/Zhangs-11/git-safe-clean.git
cd git-safe-clean
python3 git_safe_clean.py --help
```

---

## 使用示例 / Usage

```sh
# 默认离线只读扫描（不联网、不触发凭据提示）
git-safe-clean ~/Projects

# 限制扫描深度，仅查看存在本地风险或检查失败的仓库
git-safe-clean ~/Projects --max-depth 2 --only-risky

# 对可信仓库执行 fetch 并核验远端分支
git-safe-clean ~/Projects --refresh

# 输出 JSON 便于搭配 jq 或自动化脚本分析
git-safe-clean ~/Projects --refresh --only-risky --json
```

### 实际输出示例（离线模式）

```text
$ git-safe-clean /tmp/demo-projects
扫描完成: 共 3 个仓库 | 有风险 2 | 无本地风险 1 | 失败 0

[需复核] /tmp/demo-projects/clean-service  (branch: main)
  远端: 仅比对本地远端跟踪引用（离线） | 风险/提示: 离线未核验远端
  详情: modified=0 untracked=0 head_only=0 local_only=0 stashes=0 ignored=0 tags=0 worktrees=1

[需复核] /tmp/demo-projects/local-experiment  (branch: main)
  远端: 无远端 | 风险/提示: 未推送提交, 无远端
  详情: modified=0 untracked=0 head_only=1 local_only=1 stashes=0 ignored=0 tags=0 worktrees=1

[需复核] /tmp/demo-projects/web-app  (branch: main)
  远端: 仅比对本地远端跟踪引用（离线） | 风险/提示: 未提交更改, 未推送提交, stash, 被忽略文件, 离线未核验远端
  详情: modified=0 untracked=1 head_only=0 local_only=1 stashes=1 ignored=1 tags=0 worktrees=1
```

### 实际输出示例（`--refresh` 核验远端）

```text
$ git-safe-clean /tmp/demo-projects --refresh
扫描完成: 共 3 个仓库 | 有风险 2 | 无本地风险 1 | 失败 0

[未发现已检查的风险] /tmp/demo-projects/clean-service  (branch: main)
  远端: 已比对远端分支
  详情: modified=0 untracked=0 head_only=0 local_only=0 stashes=0 ignored=0 tags=0 worktrees=1

[需复核] /tmp/demo-projects/local-experiment  (branch: main)
  远端: 无远端 | 风险/提示: 未推送提交, 无远端
  详情: modified=0 untracked=0 head_only=1 local_only=1 stashes=0 ignored=0 tags=0 worktrees=1

[需复核] /tmp/demo-projects/web-app  (branch: main)
  远端: 已比对远端分支 | 风险/提示: 未提交更改, 未推送提交, stash, 被忽略文件
  详情: modified=0 untracked=1 head_only=0 local_only=1 stashes=1 ignored=1 tags=0 worktrees=1
```

### 实际 JSON 输出（`--refresh --only-risky --json`）

```json
[
  {
    "path": "/tmp/demo-projects/local-experiment",
    "branch": "main",
    "remotes": [],
    "remote": "无远端",
    "status": "需复核",
    "changed": false,
    "modified": 0,
    "untracked": 0,
    "ignored": 0,
    "stashes": 0,
    "worktrees": 1,
    "tags": 0,
    "nested": false,
    "shallow": false,
    "head_only": 1,
    "local_only": 1,
    "reasons": [
      "未推送提交",
      "无远端"
    ]
  },
  {
    "path": "/tmp/demo-projects/web-app",
    "branch": "main",
    "remotes": [
      "origin"
    ],
    "remote": "已比对远端分支",
    "status": "需复核",
    "changed": true,
    "modified": 0,
    "untracked": 1,
    "ignored": 1,
    "stashes": 1,
    "worktrees": 1,
    "tags": 0,
    "nested": false,
    "shallow": false,
    "head_only": 0,
    "local_only": 1,
    "reasons": [
      "未提交更改",
      "未推送提交",
      "stash",
      "被忽略文件"
    ]
  }
]
```

---

## 命令行选项 / CLI Options

| 选项 | 说明 |
| --- | --- |
| `directory` | 要扫描的根目录（可选，默认当前工作目录） |
| `--refresh` | 对可信仓库执行 `git fetch --all --no-recurse-submodules --no-write-fetch-head` 并查询远端分支 |
| `--max-depth N` | 最大递归深度（非负整数，`0` 仅检查目标目录本身） |
| `--only-risky` | 仅显示存在具体本地风险或检查失败的仓库（离线与 `--refresh` 模式均适用） |
| `--json` | 以 JSON 数组格式输出到标准输出（遍历警告输出至 `stderr`，不污染 JSON） |
| `--version` | 显示版本号 |

### 退出码 / Exit Codes

- `0`：全部发现的仓库均检查完成（即使存在 `需复核` 风险项）。
- `1`：至少有一个仓库检查失败（结果中含 `error` 字段）。
- `2`：参数无效、缺少 `git`、目标目录不存在或目录中未找到任何 Git 仓库。

---

## JSON 字段说明 / JSON Schema

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `path` | `string` | 仓库工作目录路径 |
| `branch` | `string` | 当前分支名、`HEAD (detached)` 或 `<branch> (unborn)` |
| `remotes` | `string[]` | 已配置的远端名称列表 |
| `remote` | `string` | 远端核验状态（离线比对 / 已比对远端分支 / 无远端 / 部分核验等） |
| `status` | `string` | `未发现已检查的风险`、`需复核` 或 `检查失败` |
| `changed` | `boolean` | 工作区或暂存区是否存在改动或未跟踪文件 |
| `modified` | `integer` | 已跟踪文件的暂存/未暂存改动条目数 |
| `untracked` | `integer` | 未跟踪文件数 |
| `ignored` | `integer` | 被 `.gitignore` 等忽略的条目数（按目录折叠计数） |
| `stashes` | `integer` | 本地 `git stash` 条目数 |
| `worktrees` | `integer` | 关联的 worktree 总数 |
| `tags` | `integer` | 本地 tag 总数 |
| `nested` | `boolean` | 索引中是否存在子模块（mode `160000`） |
| `shallow` | `boolean` | 是否为浅克隆仓库 |
| `head_only` | `integer` | 当前 `HEAD` 及其祖先中，远端不可达的提交数 |
| `local_only` | `integer` | `HEAD` 与所有本地分支中，远端不可达的提交数 |
| `reasons` | `string[]` | 人类可读的风险与核验提示列表 |
| `error` | `string` | （仅检查失败时出现）异常类型名称 |

---

## 安全说明与边界限制 / Safety & Limitations

- **绝不删文件**：工具名中的 `safe-clean` 指「安全清理前的审计」，本工具本身永远不会执行删除操作。
- **`--refresh` 使用须知**：仅对可信目录使用 `--refresh`；它会访问配置的远端更新跟踪引用，并可能触发已配置的 Git 凭据助手。
- **无法替代完整备份核对**：以下情况需要额外人工确认：
  - 仅存在于 `reflog` 中的孤立提交；
  - `.git/config`、hooks 等仓库内私人配置；
  - 多个 worktree 共享同一仓库对象库时，计数不可简单相加；
  - 浅克隆（`shallow=true`）或单分支 fetch 仓库的远端历史可能不完整；
  - `未发现已检查的风险` 仅表示本次已检查维度未发现风险，不保证远端备份永久可靠。
- 提交 issue 或分享报告前，请移除输出中的本机路径、主机名与其他敏感信息。

---

## 开发与测试 / Development

```sh
python3 -m unittest discover -v
```

所有单元测试均在临时目录（`tempfile.TemporaryDirectory`）中创建隔离的 Git 仓库执行，不会触碰本机任何真实项目或用户目录。

---

## 搜索关键词 / Search Keywords

Git 清理前检查、批量检查未推送提交、Git 仓库安全删除审计、检查本地 stash 和被忽略文件、清理旧项目防丢代码、多仓库 Git 状态扫描、只读 Git 审计 CLI。

git cleanup audit, check unpushed commits across repos, safe delete git repositories, find uncommitted changes stashes ignored files, multi-repo git status scanner, read-only git worktree audit cli, zero-dependency python git tool.

---

## License

[MIT](./LICENSE)
