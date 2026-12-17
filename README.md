# git-safe-clean

Audit Git worktrees before cleanup. 清理电脑前，先看看有哪些代码只存在本地。即使 git status 显示干净，其他分支、stash 或被忽略的本地配置也可能没有备份。

```sh
python3 git_safe_clean.py ~/Projects
python3 git_safe_clean.py ~/Projects --refresh --json
```

默认离线扫描，远端标为未核验。仅对可信目录使用 --refresh，它会执行 git fetch、更新引用并查询远端，可能触发凭据助手。不会删除目录或切换分支。

- head_only 是当前提交及其祖先中，所有已查询远端分支都无法到达的提交数。local_only 还包含本地其他分支。多个工作树的数字不能相加。
- changed 包括未跟踪的文件。ignored 以目录折叠计数。tags 和 stashes 是本地总数。nested 代表索引中存在子模块。
- 有风险、缺少远端或离线时需复核。检查失败返回 1。浅克隆、仅存在于 reflog 的历史、嵌套项目和 Git 目录里的私人配置需另行检查。结果不代表已完整备份。

需要 Git。扫描从指定目录向下查找含 .git 的目录，不跟随子目录软链接。

## 运行与检查

在安装了 Python 3.11+ 和 pipx 的机器上，可直接从 GitHub 安装。

```sh
pipx install git+https://github.com/Zhangs-11/git-safe-clean.git
git-safe-clean --help
```

需要 Python 3.11 或更新版本。下载源码并进入目录后，可直接运行以下命令。

```sh
python3 git_safe_clean.py --help
python3 -m unittest -v
```

也可以用 `pipx install .` 安装命令 `git-safe-clean`。提交问题前请去掉报告中的本机路径、主机名和个人信息。
