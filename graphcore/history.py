"""git 历史行为分析（2026-12-28 新增，独立模块）：hotspot / 时序耦合 /
隐藏耦合。补此前短板：只有静态图，看不到 churn 与共变。

学 CodeScene（Adam Tornhill《Your Code as a Crime Scene》：hotspot=
复杂度×变更频率、temporal coupling）、code-maat（degree=
sharedCommits/avg(revisionsA,revisionsB)×100）、go-hotspot（复杂度×churn、
mega-commit guard）、codegraph.biz（hidden coupling=共变但静态图无路径、
changeset 大小上限）、gitfault（hotspots/coupling/knowledge 三信号）、
hostedmcp code-hotspot-analysis、artk0de TeaRAGs（大提交排除）的公开
功能概念，全部自写、纯标准库，未复制任何项目源码。

诚实标注：churn 不分重构/功能/格式化（大提交靠 --max-files 排除，
阈值内的大改仍会抬高分数）；当前行数只是复杂度代理、非圈复杂度真值；
作者身份按邮箱字符串计（同一人多个邮箱会重复计，未做别名合并）；
重命名只把当次条目归到新名，旧名下的历史不合并（未做 --follow 追溯）；
只报告，不改图、不改仓库（git 只跑只读 log/rev-parse/rev-list）。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections import Counter, defaultdict, deque
from itertools import combinations
from pathlib import Path

from .core import build_graph

# 保存 git log 文本的格式（README 同步明示）：每提交一行表头
#   commit<TAB><hash><TAB><committer 邮箱><TAB><父提交 hash 空格分隔>
#   [<TAB><committer 时间 unix 秒>]
# 其后 numstat 行：<增行><TAB><删行><TAB><路径>（二进制为 -<TAB>-）。
# 生成命令（不要加 --no-merges，否则 merge 数不在文本里）：
#   git -c core.quotepath=false log --numstat --find-renames \
#       --format='commit%x09%H%x09%ce%x09%P%x09%ct' > history.log
# 2026-12-29 起身份统一按 committer 邮箱字符串、表头带 committer 时间
# （knowledge 的 active/former 判定要用）；旧格式（%ae、无时间）仍可
# 解析，只是 timestamp 为 None，active 明示未判定不编造。
LOG_FORMAT = "commit%x09%H%x09%ce%x09%P%x09%ct"
_HEADER_RE = re.compile(r"^commit\t([^\t]*)\t([^\t]*)\t([^\t]*)(?:\t(.*))?$")
_NUMSTAT_RE = re.compile(r"^(\d+|-)\t(\d+|-)\t(.+)$")
_BRACE_RENAME_RE = re.compile(r"^(.*)\{(.*?) => (.*?)\}(.*)$")

SCORE_FORMULA = (
    "score = 100 × (churn/max_churn) × (lines/max_lines) / "
    "max_j[(churn_j/max_churn) × (lines_j/max_lines)]，"
    "churn=增行+删行，lines=当前行数（复杂度代理），"
    "最大值只在行数已知的已分析文件里取，最高分归一为 100；"
    "行数未知的文件 score 为 null，不编造")


class HistoryError(ValueError):
    """历史分析输入问题（非仓库/git 缺失/日志格式不对等），CLI 退出码非 0。"""


# ---------------- 解析 git log 文本 ----------------
def normalize_rename(path):
    """numstat 重命名路径归到新名。返回 (新路径, 是否重命名)。

    处理两种形式：``old.py => new.py`` 与
    ``dir/{old.py => new.py}`` / ``{old => new}/file.py`` /
    ``src/{ => sub}/file.py``（一侧为空）。
    """
    m = _BRACE_RENAME_RE.match(path)
    if m:
        prefix, _old, new, suffix = m.groups()
        joined = f"{prefix}{new}{suffix}"
        joined = re.sub(r"/{2,}", "/", joined).strip("/")
        return joined, True
    if " => " in path:
        _old, new = path.split(" => ", 1)
        return new.strip(), True
    return path, False


def _parse_timestamp(raw):
    """表头时间字段 → unix 秒 int；缺失/无法识别返回 None（不编造）。"""
    if raw is None:
        return None
    raw = raw.strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        pass
    # 容忍 ISO 日期/时间写法（手工构造的日志）
    from datetime import datetime, timezone
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return int(datetime.strptime(raw, fmt)
                       .replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            continue
    return None


def parse_git_log(text):
    """解析 LOG_FORMAT 的 git log 文本。

    返回 {commits: [{hash, author, parents, is_merge, timestamp,
    files: {path: {added, deleted, binary}}, renames, binary_entries}],
    malformed_lines}。author 是 committer 邮箱字符串（旧日志为保存时
    写入的邮箱）；timestamp 为 committer 时间 unix 秒，旧格式无此
    字段时为 None。无法识别的非空行计入 malformed_lines 明示，
    不静默吞掉。同一提交内同一文件多条（重命名归并后）增删相加、
    提交只计一次。
    """
    commits = []
    malformed = 0
    current = None
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not line.strip():
            continue
        m = _HEADER_RE.match(line)
        if m:
            parents = m.group(3).split()
            timestamp = _parse_timestamp(m.group(4))
            if m.group(4) is not None and m.group(4).strip() \
                    and timestamp is None:
                malformed += 1  # 时间字段写了但认不出，明示计数
            current = {"hash": m.group(1).strip(),
                       "author": m.group(2).strip() or "(unknown)",
                       "parents": parents,
                       "is_merge": len(parents) > 1,
                       "timestamp": timestamp,
                       "files": {}, "renames": 0, "binary_entries": 0}
            commits.append(current)
            continue
        m = _NUMSTAT_RE.match(line)
        if m and current is not None:
            added_s, deleted_s, path = m.groups()
            path, is_rename = normalize_rename(path.strip())
            if not path:
                malformed += 1
                continue
            if is_rename:
                current["renames"] += 1
            binary = added_s == "-" or deleted_s == "-"
            if binary:
                current["binary_entries"] += 1
            entry = current["files"].setdefault(
                path, {"added": 0, "deleted": 0, "binary": False})
            entry["added"] += 0 if added_s == "-" else int(added_s)
            entry["deleted"] += 0 if deleted_s == "-" else int(deleted_s)
            entry["binary"] = entry["binary"] or binary
            continue
        malformed += 1
    return {"commits": commits, "malformed_lines": malformed}


# ---------------- 当前行数（复杂度代理） ----------------
def current_lines(root, rel):
    """读 root/rel 的当前行数；读不到/二进制/路径逃出 root 时返回 None。

    None 表示未知（文件已删、离线日志无对应文件等），调用方明示，
    不编造。rel 来自 git log 文本，可能含 ../，必须防路径逃逸。
    """
    if root is None:
        return None
    root = Path(root)
    try:
        target = (root / rel).resolve()
        if not target.is_relative_to(root.resolve()):
            return None
        if not target.is_file():
            return None
        raw = target.read_bytes()
    except (OSError, ValueError):
        return None
    if b"\x00" in raw[:8192]:
        return None
    return len(raw.decode("utf-8", errors="replace").splitlines())


# ---------------- 静态图文件级邻接（hidden 判定） ----------------
def static_file_adjacency(graph):
    """静态图 → 文件级无向邻接 {path: {path}}，只看 imports/calls 边。

    节点按 node.path 归属文件（contains 包含关系由此隐含：文件内
    函数的 calls 边即文件间关系）；外部节点 path 为空，不参与。
    返回 (adjacency, graph_paths)：graph_paths 是图里出现过的文件路径
    集合（含无 imports/calls 边的孤立文件），用于区分「图里有但无
    路径」（hidden）与「图里根本没有」（未判定）。
    """
    path_of = {}
    graph_paths = set()
    for nid, node in graph.nodes.items():
        if node.path:
            rel = node.path.replace(os.sep, "/")
            path_of[nid] = rel
            graph_paths.add(rel)
    adjacency = defaultdict(set)
    for e in graph.edges:
        if e.kind not in ("imports", "calls"):
            continue
        a, b = path_of.get(e.source), path_of.get(e.target)
        if a and b and a != b:
            adjacency[a].add(b)
            adjacency[b].add(a)
    return dict(adjacency), graph_paths


def _connected(adjacency, start, goal):
    """文件级 imports/calls 无向 BFS 是否连通。"""
    seen = {start}
    queue = deque([start])
    while queue:
        cur = queue.popleft()
        if cur == goal:
            return True
        for nxt in adjacency.get(cur, ()):
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return goal in seen


# ---------------- 核心分析 ----------------
def partition_commits(parsed, max_files=30, merge_commits=None):
    """统一排除口径（history/knowledge 共用）：merge 与 mega-commit
    （触及文件数 > max_files）排除在统计外并计数明示。

    merge_commits 给定时（实时 git 模式用 --no-merges 取日志、另行
    数 merge）以它为准，否则数文本里的 merge。返回 dict 含
    analyzed/non_merge/mega 列表与计数。
    """
    commits = parsed["commits"]
    if not commits:
        raise HistoryError(
            "git log 里未解析到任何提交：请确认是本工具格式（表头 "
            "commit<TAB>hash<TAB>committer 邮箱<TAB>父提交"
            "[<TAB>committer 时间]，其后 numstat 行），"
            "生成命令见 README 的 history 一节")
    merges_in_input = sum(1 for c in commits if c["is_merge"])
    merge_excluded = merges_in_input if merge_commits is None else merge_commits
    non_merge = [c for c in commits if not c["is_merge"]]
    mega = [c for c in non_merge if len(c["files"]) > max_files]
    analyzed = [c for c in non_merge if len(c["files"]) <= max_files]
    return {"analyzed": analyzed, "non_merge": non_merge, "mega": mega,
            "total_commits": len(non_merge) + merge_excluded,
            "merge_commits_excluded": merge_excluded,
            "mega_commits_excluded": len(mega),
            "rename_entries": sum(c["renames"] for c in analyzed),
            "binary_entries": sum(c["binary_entries"] for c in analyzed),
            "malformed_lines": parsed["malformed_lines"]}


def hotspot_scores(rows):
    """hotspot 相对分 {path: score|None}，history/knowledge 共用。

    rows 每项含 path/churn/lines。公式见 SCORE_FORMULA；行数未知
    score 为 None 不编造，最大值只在行数已知文件里取。
    """
    known = [r for r in rows if r["lines"] is not None]
    max_churn = max((r["churn"] for r in known), default=0)
    max_lines = max((r["lines"] for r in known), default=0)
    products = {}
    for r in known:
        products[r["path"]] = ((r["churn"] / max_churn if max_churn else 0.0)
                               * (r["lines"] / max_lines if max_lines else 0.0))
    max_product = max(products.values(), default=0.0)
    scores = {}
    for r in rows:
        if r["lines"] is None:
            scores[r["path"]] = None
        elif max_product > 0:
            scores[r["path"]] = round(100.0 * products[r["path"]]
                                      / max_product, 2)
        else:
            scores[r["path"]] = 0.0
    return scores


def _validate(max_files, min_shared, min_degree, limit):
    if not isinstance(max_files, int) or max_files < 1:
        raise HistoryError(f"--max-files 必须是正整数: {max_files!r}")
    if not isinstance(min_shared, int) or min_shared < 1:
        raise HistoryError(f"--min-shared 必须是正整数: {min_shared!r}")
    if not isinstance(limit, int) or limit < 1:
        raise HistoryError(f"--limit 必须是正整数: {limit!r}")
    try:
        degree = float(min_degree)
    except (TypeError, ValueError):
        raise HistoryError(f"--min-degree 必须是 0-100 的数: {min_degree!r}")
    if not 0 <= degree <= 100:
        raise HistoryError(f"--min-degree 必须在 0-100 之间: {min_degree!r}")
    return degree


def analyze_commits(parsed, root=None, max_files=30, min_shared=3,
                    min_degree=30, limit=20, merge_commits=None,
                    static_adjacency=None, graph_paths=None,
                    hidden_status="undetermined",
                    hidden_note="未判定（无静态图）",
                    source=None, extra_notes=()):
    """对 parse_git_log 的结果做 hotspot/耦合/hidden 分析，返回 dict。

    merge 提交与 mega-commit（触及文件数 > max_files）排除在统计外
    并计数明示。merge_commits 给定时（实时 git 模式用 --no-merges
    取日志、另行数 merge）以它为准，否则数文本里的 merge。
    static_adjacency/graph_paths 给定时逐对判定 hidden，否则
    hidden 为 null（未判定，不假装）。
    """
    min_degree = _validate(max_files, min_shared, min_degree, limit)
    part = partition_commits(parsed, max_files=max_files,
                             merge_commits=merge_commits)
    analyzed, non_merge = part["analyzed"], part["non_merge"]
    merge_excluded = part["merge_commits_excluded"]

    stats = {}
    shared = Counter()
    for commit in analyzed:
        for path, entry in commit["files"].items():
            row = stats.setdefault(path, {"path": path, "commits": 0,
                                          "added": 0, "deleted": 0,
                                          "authors": set()})
            row["commits"] += 1
            row["added"] += entry["added"]
            row["deleted"] += entry["deleted"]
            row["authors"].add(commit["author"])
        for a, b in combinations(sorted(commit["files"]), 2):
            shared[(a, b)] += 1

    # hotspot：score = churn 归一 × 行数归一，最高归一为 100
    for row in stats.values():
        row["churn"] = row["added"] + row["deleted"]
        row["lines"] = current_lines(root, row["path"])
    scores = hotspot_scores(list(stats.values()))
    hotspots = []
    for r in stats.values():
        hotspots.append({"path": r["path"], "commits": r["commits"],
                         "added": r["added"], "deleted": r["deleted"],
                         "churn": r["churn"],
                         "authors": len(r["authors"]),
                         "lines": r["lines"], "score": scores[r["path"]]})
    hotspots.sort(key=lambda r: (r["score"] is None,
                                 -(r["score"] or 0.0), -r["churn"],
                                 -r["commits"], r["path"]))

    # temporal coupling：degree = shared/avg(revA,revB)×100（code-maat）
    coupling = []
    for (a, b), count in shared.items():
        rev_a, rev_b = stats[a]["commits"], stats[b]["commits"]
        degree = count / ((rev_a + rev_b) / 2) * 100 if rev_a + rev_b else 0.0
        if count < min_shared or degree < min_degree:
            continue
        if static_adjacency is None:
            hidden, reason = None, hidden_note
        elif a not in graph_paths or b not in graph_paths:
            missing = [p for p in (a, b) if p not in graph_paths]
            hidden = None
            reason = ("未判定：静态图里没有 " + "、".join(missing)
                      + "（非支持语言/已删/被忽略目录等）")
        elif _connected(static_adjacency, a, b):
            hidden, reason = False, "静态图 imports/calls 有路径相连"
        else:
            hidden, reason = True, "共变但静态图 imports/calls 无路径（隐藏耦合）"
        coupling.append({"files": [a, b], "shared": count,
                         "revisions": [rev_a, rev_b],
                         "degree": round(degree, 2), "_degree_raw": degree,
                         "hidden": hidden, "hidden_reason": reason})
    coupling.sort(key=lambda r: (-r["_degree_raw"], -r["shared"], r["files"]))
    for row in coupling:
        del row["_degree_raw"]

    notes = [
        "churn 不分重构/功能/格式化；mega-commit 已按 --max-files 排除，"
        "阈值内的大改仍会抬高分数",
        "当前行数是复杂度代理、非圈复杂度真值；复杂度或 churn 单独都"
        "不预测维护痛，乘积才作 hotspot 分",
        "作者数按 committer 邮箱字符串计，同一人多个邮箱重复计"
        "（未做别名合并；cherry-pick/rebase 后 committer 可能是"
        "搬运者而非原作者，有偏倚）",
        "重命名条目归到新名并计数，旧名下的历史不合并（未做 --follow）",
        "只报告，不改图、不改仓库",
    ]
    notes.extend(extra_notes)
    return {
        "source": source or {},
        "params": {"max_files": max_files, "min_shared": min_shared,
                   "min_degree": min_degree, "limit": limit},
        "summary": {
            "total_commits": part["total_commits"],
            "merge_commits_excluded": merge_excluded,
            "non_merge_commits": len(non_merge),
            "mega_commits_excluded": part["mega_commits_excluded"],
            "analyzed_commits": len(analyzed),
            "rename_entries": part["rename_entries"],
            "binary_entries": part["binary_entries"],
            "malformed_lines": part["malformed_lines"],
            "files_seen": len(stats),
            "hotspots_total": len(hotspots),
            "coupling_total": len(coupling),
            "hidden_pairs": sum(1 for r in coupling if r["hidden"] is True),
        },
        "score_formula": SCORE_FORMULA,
        "hidden_status": hidden_status,
        "hidden_note": hidden_note,
        "hotspots": hotspots[:limit],
        "coupling": coupling[:limit],
        "notes": notes,
    }


# ---------------- 两种输入 ----------------
def _run_git(directory, args, timeout=120):
    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=false", "-c", "gc.auto=0",
             "-C", str(directory), *args],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout)
    except FileNotFoundError:
        raise HistoryError("找不到 git 可执行文件：请先安装 git，"
                           "或用 --git-log 读保存的日志文本")
    except subprocess.TimeoutExpired:
        raise HistoryError(f"git {' '.join(args[:1])} 超时（{timeout}s），"
                           "仓库可能过大；可先保存 git log 文本再 --git-log")
    return proc


def collect_git_history(directory):
    """实时模式：只读跑 git log。返回 (日志文本, merge 数, 仓库根, 前缀)。

    目录是仓库子目录时只分析该子目录（pathspec），路径剥掉前缀后与
    静态图/当前行数的相对路径对齐。git 缺失/非仓库/无提交诚实报错。
    """
    directory = Path(directory)
    if not directory.exists():
        raise HistoryError(f"目录不存在: {directory}")
    if not directory.is_dir():
        raise HistoryError(f"不是目录: {directory}")
    if shutil.which("git") is None:
        raise HistoryError("找不到 git 可执行文件：请先安装 git，"
                           "或用 --git-log 读保存的日志文本")
    proc = _run_git(directory, ["rev-parse", "--is-inside-work-tree"])
    if proc.returncode != 0 or proc.stdout.strip() != "true":
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        raise HistoryError(
            f"不是 git 仓库工作树: {directory}"
            + (f"（git: {detail[0]}）" if detail else "")
            + "；或用 --git-log 读保存的日志文本")
    proc = _run_git(directory, ["rev-parse", "--show-toplevel"])
    repo_root = Path(proc.stdout.strip()) if proc.returncode == 0 else directory
    proc = _run_git(directory, ["rev-parse", "--verify", "--quiet", "HEAD"])
    if proc.returncode != 0:
        raise HistoryError(f"git 仓库尚无提交（HEAD 不存在）: {directory}")
    try:
        prefix = directory.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        prefix = "."
    pathspec = [] if prefix in (".", "") else ["--", "."]
    proc = _run_git(directory, ["rev-list", "--merges", "--count", "HEAD",
                                *pathspec])
    merge_count = int(proc.stdout.strip()) if proc.returncode == 0 else 0
    proc = _run_git(directory, ["log", "--no-merges", "--numstat",
                                "--find-renames", f"--format={LOG_FORMAT}",
                                *pathspec])
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip().splitlines()
        raise HistoryError("git log 失败"
                           + (f": {detail[0]}" if detail else ""))
    text = proc.stdout
    if prefix not in (".", ""):
        text = _strip_prefix(text, prefix + "/")
    return text, merge_count, repo_root, prefix


def _strip_prefix(text, prefix):
    """子目录模式：numstat 路径剥掉仓库根前缀（重命名两侧都剥）。"""
    out = []
    for line in text.splitlines():
        m = _NUMSTAT_RE.match(line)
        if m:
            path = m.group(3)
            # 括号重命名形式里前缀在 { 之前，整体替换即可
            if path.startswith(prefix):
                path = path[len(prefix):]
            path = path.replace(" => " + prefix, " => ")
            line = f"{m.group(1)}\t{m.group(2)}\t{path}"
        out.append(line)
    return "\n".join(out) + ("\n" if out else "")


def analyze_history(directory, git_log=None, max_files=30, min_shared=3,
                    min_degree=30, limit=20):
    """CLI 入口：git 仓库实时读，或 --git-log 读保存文本。

    --git-log 模式不建静态图，hidden 明示未判定；目录可读时仍读
    当前行数，读不到明示未知。实时模式建静态图判定 hidden，
    建图失败则未判定并写明原因。
    """
    _validate(max_files, min_shared, min_degree, limit)
    directory = Path(directory)
    if git_log is not None:
        log_path = Path(git_log)
        if not log_path.is_file():
            raise HistoryError(f"git log 文件不存在: {log_path}")
        try:
            text = log_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise HistoryError(f"读不了 git log 文件 {log_path}: {exc}")
        root = directory if directory.is_dir() else None
        extra = ["--git-log 模式：merge 数只数文本里出现的提交，"
                 "若保存时加了 --no-merges，merge 不在文本里、此处为 0"]
        if root is None:
            extra.append(f"目录不可读（{directory}），当前行数未知、"
                         "hotspot score 为 null")
        return analyze_commits(
            parse_git_log(text), root=root, max_files=max_files,
            min_shared=min_shared, min_degree=min_degree, limit=limit,
            hidden_status="undetermined",
            hidden_note="未判定（--git-log 模式不建静态图）",
            source={"mode": "git-log", "directory": str(directory),
                    "git_log": str(log_path)},
            extra_notes=extra)
    text, merge_count, repo_root, prefix = collect_git_history(directory)
    adjacency = graph_paths = None
    hidden_status = "determined"
    hidden_note = "已用静态图 imports/calls 文件级路径判定"
    try:
        adjacency, graph_paths = static_file_adjacency(build_graph(directory))
    except Exception as exc:  # 建图失败不假装判定
        hidden_status = "undetermined"
        hidden_note = f"未判定（静态图建不了: {exc}）"
    return analyze_commits(
        parse_git_log(text), root=directory, max_files=max_files,
        min_shared=min_shared, min_degree=min_degree, limit=limit,
        merge_commits=merge_count,
        static_adjacency=adjacency, graph_paths=graph_paths,
        hidden_status=hidden_status, hidden_note=hidden_note,
        source={"mode": "git", "directory": str(directory),
                "repo_root": str(repo_root), "prefix": prefix})


# ---------------- 文本渲染 ----------------
def render_text(result):
    s = result["summary"]
    p = result["params"]
    lines = [
        f"git 历史行为分析（来源 {result['source'].get('mode', '?')}，"
        f"只报告不改图不改仓库）",
        f"提交：总 {s['total_commits']}，merge 排除 "
        f"{s['merge_commits_excluded']}，mega-commit 排除 "
        f"{s['mega_commits_excluded']}（触及文件 > {p['max_files']}），"
        f"实际分析 {s['analyzed_commits']}",
        f"重命名条目 {s['rename_entries']}（归到新名），二进制条目 "
        f"{s['binary_entries']}（churn 按 0），无法识别行 "
        f"{s['malformed_lines']}，涉及文件 {s['files_seen']}",
        "",
        f"Hotspots（显示 {len(result['hotspots'])}/{s['hotspots_total']}，"
        f"score 相对分最高 100）:",
        f"  公式: {result['score_formula']}",
    ]
    if not result["hotspots"]:
        lines.append("  （无：没有可分析的提交/文件）")
    for r in result["hotspots"]:
        score = "未知" if r["score"] is None else f"{r['score']:.2f}"
        cur = "未知" if r["lines"] is None else str(r["lines"])
        lines.append(
            f"  score={score} {r['path']} 提交{r['commits']} "
            f"churn{r['churn']}（+{r['added']}/-{r['deleted']}）"
            f"作者{r['authors']} 当前行数{cur}")
    lines += [
        "",
        f"Temporal coupling（共变对，shared>={p['min_shared']} 且 "
        f"degree>={p['min_degree']:g}；degree=shared/avg(revisions)×100；"
        f"显示 {len(result['coupling'])}/{s['coupling_total']}，"
        f"hidden {s['hidden_pairs']} 对）:",
        f"  hidden 判定: {result['hidden_note']}",
    ]
    if not result["coupling"]:
        lines.append("  （无达到门槛的共变对）")
    for r in result["coupling"]:
        mark = {True: " [hidden 隐藏耦合]", False: "",
                None: " [hidden 未判定]"}[r["hidden"]]
        lines.append(
            f"  degree={r['degree']:.2f} shared={r['shared']} "
            f"revisions={r['revisions'][0]}/{r['revisions'][1]} "
            f"{r['files'][0]} <-> {r['files'][1]}{mark}")
        if r["hidden"] is not True:
            lines.append(f"      {r['hidden_reason']}")
    lines.append("")
    lines.append("诚实短板:")
    for note in result["notes"]:
        lines.append(f"  - {note}")
    return "\n".join(lines) + "\n"
