"""知识/所有权分析（2026-12-29 新增，独立模块）：每文件作者分布、
knowledge island、活跃/已离开贡献者风险、island×hotspot 交叉。

补此前短板「history 只有作者数，无 knowledge/所有权信号」。学
CodeScene Knowledge Distribution（codescene.io/docs 及 enterprise
docs，muse 真实联网搜索转交）的公开功能概念，全部自写、纯标准库，
未复制任何项目源码：知识度量基于每人贡献代码量、看文件深历史算
贡献、用 committer 身份（有偏倚须明示）；Code familiarity=当前团队
熟悉的代码占比，Knowledge islands=只有一人懂的代码占比；风险模式
Knowledge Island in Complex Hotspot 最危险、Knowledge Island、
Complex Code by Former Contributors、Multiple Active Developers；
知识地图每文件主作者着色、点文件看其他作者按提交比例；其支持
CODEOWNERS 纳入分析（最后匹配优先），本实现未做（列短板）。

诚实口径：身份按 committer 邮箱字符串识别（同一人多邮箱重复计、
未做别名合并；cherry-pick/rebase 后 committer 可能是搬运者）；
作者占比是 churn（增+删行）/提交数双口径的代理，非 blame 现存行
级所有权——删掉的代码也计入 churn，早年大改会长期抬高占比；
无近因衰减；不解析 CODEOWNERS；只报告，不改图、不改仓库。
复用 history 的 git log 解析/排除口径/hotspot 公式，不重复造解析器。
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from . import history
from .history import HistoryError

# island 且 hotspot score 达到此相对分（最高 100）标 island-in-hotspot；
# score 未知（当前行数读不到）时退用 churn 代理：churn 达到全仓最大
# churn 的一半。阈值透明写进输出 params，不假装是真复杂度判定。
HOTSPOT_SCORE_THRESHOLD = 50.0
HOTSPOT_CHURN_FALLBACK_RATIO = 0.5

PATTERN_LABELS = {
    "knowledge-island-in-hotspot": "Knowledge Island in Hotspot（单人主导且是热点，最优先）",
    "former-contributor": "Former Contributor（主作者已不活跃）",
    "knowledge-island": "Knowledge Island（单人主导）",
    "multiple-active-developers": "Multiple Active Developers（至少两人活跃共享）",
    "shared-knowledge": "Shared（多人贡献但活跃共享未确认）",
    "single-author": "Single Author（仅一人贡献）",
}


class KnowledgeError(HistoryError):
    """knowledge 输入/参数问题，CLI 退出码非 0。"""


def _validate(island_threshold, active_days, limit, max_files):
    try:
        threshold = float(island_threshold)
    except (TypeError, ValueError):
        raise KnowledgeError(
            f"--island-threshold 必须是 0-1 之间的小数（如 0.8）: "
            f"{island_threshold!r}")
    if not 0 < threshold <= 1:
        raise KnowledgeError(
            f"--island-threshold 必须在 (0, 1] 之间（如 0.8 表示 80%）: "
            f"{island_threshold!r}")
    if not isinstance(active_days, int) or isinstance(active_days, bool) \
            or active_days < 0:
        raise KnowledgeError(
            f"--active-days 必须是非负整数（天）: {active_days!r}")
    if not isinstance(limit, int) or limit < 1:
        raise KnowledgeError(f"--limit 必须是正整数: {limit!r}")
    if not isinstance(max_files, int) or max_files < 1:
        raise KnowledgeError(f"--max-files 必须是正整数: {max_files!r}")
    return threshold


def _iso(timestamp):
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, tz=timezone.utc) \
        .strftime("%Y-%m-%d")


def _ratio(num, den):
    return round(num / den, 4) if den else None


def analyze_commits_knowledge(parsed, root=None, island_threshold=0.8,
                              active_days=180, limit=20, max_files=30,
                              merge_commits=None, source=None,
                              extra_notes=()):
    """对 history.parse_git_log 的结果做知识/所有权分析，返回 dict。

    merge/mega-commit 排除口径与 history 一致（partition_commits）。
    island 判定：主作者 churn 占比 >= island_threshold；文件总 churn
    为 0（二进制/纯重命名）时退用提交数占比并明示 island_basis。
    active 判定：基准日=已分析提交中最新 committer 时间，作者最近
    一次已分析提交在 active_days 天内（含边界）为 active；日志无
    时间（旧格式）时 active/former 为 null 明示未判定，不编造。
    """
    threshold = _validate(island_threshold, active_days, limit, max_files)
    part = history.partition_commits(parsed, max_files=max_files,
                                     merge_commits=merge_commits)
    analyzed = part["analyzed"]

    # 每文件 × 每作者：提交数/churn/最近提交；作者全局最近提交
    per_file = {}
    author_last = {}
    author_commits = {}
    dated = [c["timestamp"] for c in analyzed if c["timestamp"] is not None]
    baseline = max(dated) if dated else None
    cutoff = baseline - active_days * 86400 if baseline is not None else None
    for commit in analyzed:
        author = commit["author"]
        author_commits[author] = author_commits.get(author, 0) + 1
        if commit["timestamp"] is not None:
            author_last[author] = max(author_last.get(author, 0),
                                      commit["timestamp"])
        for path, entry in commit["files"].items():
            slot = per_file.setdefault(path, {})
            row = slot.setdefault(author, {"author": author, "commits": 0,
                                           "added": 0, "deleted": 0,
                                           "last_timestamp": None})
            row["commits"] += 1
            row["added"] += entry["added"]
            row["deleted"] += entry["deleted"]
            if commit["timestamp"] is not None:
                row["last_timestamp"] = max(row["last_timestamp"] or 0,
                                            commit["timestamp"])

    def is_active(author):
        if baseline is None or author not in author_last:
            return None  # 无时间证据，未判定
        return author_last[author] >= cutoff

    # hotspot 分复用 history 公式（churn×当前行数乘积相对分）
    file_rows = []
    for path, slot in per_file.items():
        churn = sum(r["added"] + r["deleted"] for r in slot.values())
        file_rows.append({"path": path, "churn": churn,
                          "lines": history.current_lines(root, path)})
    scores = history.hotspot_scores(file_rows)
    lines_of = {r["path"]: r["lines"] for r in file_rows}
    max_churn = max((r["churn"] for r in file_rows), default=0)

    files = []
    for path, slot in per_file.items():
        total_commits = sum(r["commits"] for r in slot.values())
        total_churn = sum(r["added"] + r["deleted"] for r in slot.values())
        authors = []
        for r in slot.values():
            churn = r["added"] + r["deleted"]
            authors.append({
                "author": r["author"], "commits": r["commits"],
                "commit_share": _ratio(r["commits"], total_commits),
                "added": r["added"], "deleted": r["deleted"],
                "churn": churn,
                "churn_share": _ratio(churn, total_churn),
                "last_commit": _iso(r["last_timestamp"]),
                "active": is_active(r["author"]),
            })
        authors.sort(key=lambda r: (-r["churn"], -r["commits"], r["author"]))
        main = authors[0]
        # island 口径：churn 占比优先，总 churn 为 0 退提交数占比
        if total_churn > 0:
            main_share, basis = main["churn_share"], "churn"
        else:
            main_share, basis = main["commit_share"], "commits"
        island = main_share is not None and main_share >= threshold
        score = scores[path]
        if score is not None:
            hotspot_high = score >= HOTSPOT_SCORE_THRESHOLD
            hotspot_basis = "hotspot-score"
        elif max_churn > 0:
            hotspot_high = total_churn >= \
                HOTSPOT_CHURN_FALLBACK_RATIO * max_churn
            hotspot_basis = "churn-fallback（行数未知，score 未判定）"
        else:
            hotspot_high, hotspot_basis = False, "churn-fallback（无 churn）"
        main_active = is_active(main["author"])
        former_risk = None if main_active is None else not main_active
        active_authors = sum(1 for a in authors if a["active"] is True)
        risks = []
        if island and hotspot_high:
            risks.append("knowledge-island-in-hotspot")
        elif island:
            risks.append("knowledge-island")
        if former_risk:
            risks.append("former-contributor")
        if "knowledge-island-in-hotspot" in risks:
            pattern = "knowledge-island-in-hotspot"
        elif former_risk:
            pattern = "former-contributor"
        elif island:
            pattern = "knowledge-island"
        elif active_authors >= 2:
            pattern = "multiple-active-developers"
        elif len(authors) >= 2:
            pattern = "shared-knowledge"
        else:
            pattern = "single-author"
        files.append({
            "path": path, "commits": total_commits,
            "added": sum(r["added"] for r in slot.values()),
            "deleted": sum(r["deleted"] for r in slot.values()),
            "churn": total_churn, "lines": lines_of[path],
            "hotspot_score": score, "hotspot_high": hotspot_high,
            "hotspot_basis": hotspot_basis,
            "authors": authors, "author_count": len(authors),
            "active_author_count": active_authors,
            "main_author": main["author"],
            "main_churn_share": main["churn_share"],
            "main_commit_share": main["commit_share"],
            "main_share": main_share, "island_basis": basis,
            "island": island, "main_author_active": main_active,
            "former_contributor_risk": former_risk,
            "pattern": pattern, "pattern_label": PATTERN_LABELS[pattern],
            "risks": risks,
        })
    files.sort(key=lambda r: (not r["island"], not r["hotspot_high"],
                              r["hotspot_score"] is None,
                              -(r["hotspot_score"] or 0.0), -r["churn"],
                              r["path"]))

    islands = [f for f in files if f["island"]]
    island_hotspots = [f for f in files
                       if "knowledge-island-in-hotspot" in f["risks"]]
    former = [f for f in files if f["former_contributor_risk"]]
    known_lines = [f for f in files if f["lines"] is not None]
    total_lines = sum(f["lines"] for f in known_lines)
    island_lines = sum(f["lines"] for f in islands if f["lines"] is not None)
    active_main = [f for f in files if f["main_author_active"] is True]
    active_main_lines = sum(f["lines"] for f in active_main
                            if f["lines"] is not None)

    # 作者汇总表
    author_rows = {}
    for f in files:
        for a in f["authors"]:
            row = author_rows.setdefault(a["author"], {
                "author": a["author"], "files_touched": 0,
                "main_author_files": 0, "island_files": 0, "churn": 0})
            row["files_touched"] += 1
            row["churn"] += a["churn"]
        main_row = author_rows[f["main_author"]]
        main_row["main_author_files"] += 1
        if f["island"]:
            main_row["island_files"] += 1
    authors_summary = []
    for author, row in author_rows.items():
        authors_summary.append({
            **row, "commits": author_commits.get(author, 0),
            "last_commit": _iso(author_last.get(author)),
            "active": is_active(author)})
    authors_summary.sort(key=lambda r: (-r["main_author_files"],
                                        -r["island_files"], -r["churn"],
                                        r["author"]))

    notes = [
        "作者占比是 churn（增+删行）与提交数双口径的代理，非 blame "
        "现存行级所有权：删掉的代码也计入 churn，早年大改长期抬高占比",
        "身份按 committer 邮箱字符串识别，同一人多个邮箱重复计"
        "（未做别名合并）；cherry-pick/rebase 后 committer 可能是"
        "搬运者而非原作者，有偏倚",
        f"island 判定：主作者 churn 占比 >= {threshold:g}；总 churn "
        "为 0 的文件退用提交数占比（每文件 island_basis 明示）",
        "active 基准日=已分析提交中最新 committer 时间，"
        f"--active-days {active_days} 天内（含边界）有已分析提交为 "
        "active；merge/mega-commit 不计入活跃证据",
        "island-in-hotspot：island 且 hotspot score >= "
        f"{HOTSPOT_SCORE_THRESHOLD:g}（history 乘积相对分，行数是"
        "复杂度代理非真复杂度）；score 未知时退用 churn >= 全仓最大 "
        f"churn 的 {HOTSPOT_CHURN_FALLBACK_RATIO:g}（hotspot_basis 明示）",
        "当前行数读不到的文件明示未知，按行数口径只统计行数已知文件，"
        "不编造",
        "knowledge 本身未解析 CODEOWNERS（CodeScene 支持纳入分析、"
        "最后匹配优先）；CODEOWNERS 覆盖与主作者交叉见 codeowners "
        "命令（--git-log）",
        "重命名条目归到新名，旧名下的历史不合并（未做 --follow）；"
        "无近因衰减，老贡献与新贡献同权",
        "只报告，不改图、不改仓库",
    ]
    if baseline is None:
        notes.append("日志无 committer 时间（旧格式或无日期字段）："
                     "active/former 未判定（null），不编造；重新生成"
                     "带 %ct 的日志可判定，命令见 README")
    notes.extend(extra_notes)
    return {
        "source": source or {},
        "params": {"island_threshold": threshold,
                   "active_days": active_days, "limit": limit,
                   "max_files": max_files,
                   "hotspot_score_threshold": HOTSPOT_SCORE_THRESHOLD,
                   "hotspot_churn_fallback_ratio":
                       HOTSPOT_CHURN_FALLBACK_RATIO},
        "summary": {
            "total_commits": part["total_commits"],
            "merge_commits_excluded": part["merge_commits_excluded"],
            "non_merge_commits": len(part["non_merge"]),
            "mega_commits_excluded": part["mega_commits_excluded"],
            "analyzed_commits": len(analyzed),
            "rename_entries": part["rename_entries"],
            "binary_entries": part["binary_entries"],
            "malformed_lines": part["malformed_lines"],
            "files_seen": len(files),
            "authors_seen": len(authors_summary),
            "active_authors": sum(1 for a in authors_summary
                                  if a["active"] is True),
            "inactive_authors": sum(1 for a in authors_summary
                                    if a["active"] is False),
            "unknown_activity_authors": sum(1 for a in authors_summary
                                            if a["active"] is None),
            "baseline_date": _iso(baseline),
            "active_cutoff_date": _iso(cutoff),
            "island_files": len(islands),
            "island_file_ratio": _ratio(len(islands), len(files)),
            "island_lines": island_lines,
            "known_lines_total": total_lines,
            "island_line_ratio": _ratio(island_lines, total_lines),
            "files_lines_unknown": len(files) - len(known_lines),
            "island_files_lines_unknown":
                sum(1 for f in islands if f["lines"] is None),
            "active_main_author_files": len(active_main),
            "active_main_file_ratio": _ratio(len(active_main), len(files)),
            "active_main_line_ratio": _ratio(active_main_lines, total_lines),
            "former_contributor_files": len(former),
            "island_in_hotspot_files": len(island_hotspots),
            "files_total": len(files),
            "authors_total": len(authors_summary),
        },
        "score_formula": history.SCORE_FORMULA,
        "files": files[:limit],
        "island_in_hotspot": island_hotspots[:limit],
        "former_contributor": former[:limit],
        "authors": authors_summary[:limit],
        "notes": notes,
    }


def analyze_knowledge(directory, git_log=None, island_threshold=0.8,
                      active_days=180, limit=20, max_files=30):
    """CLI 入口：git 仓库实时读，或 --git-log 读保存文本（同 history）。"""
    _validate(island_threshold, active_days, limit, max_files)
    directory = Path(directory)
    if git_log is not None:
        log_path = Path(git_log)
        if not log_path.is_file():
            raise KnowledgeError(f"git log 文件不存在: {log_path}")
        try:
            text = log_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise KnowledgeError(f"读不了 git log 文件 {log_path}: {exc}")
        root = directory if directory.is_dir() else None
        extra = ["--git-log 模式：merge 数只数文本里出现的提交，"
                 "若保存时加了 --no-merges，merge 不在文本里、此处为 0"]
        if root is None:
            extra.append(f"目录不可读（{directory}），当前行数未知、"
                         "按行数口径为空")
        return analyze_commits_knowledge(
            history.parse_git_log(text), root=root,
            island_threshold=island_threshold, active_days=active_days,
            limit=limit, max_files=max_files,
            source={"mode": "git-log", "directory": str(directory),
                    "git_log": str(log_path)},
            extra_notes=extra)
    text, merge_count, repo_root, prefix = \
        history.collect_git_history(directory)
    return analyze_commits_knowledge(
        history.parse_git_log(text), root=directory,
        island_threshold=island_threshold, active_days=active_days,
        limit=limit, max_files=max_files, merge_commits=merge_count,
        source={"mode": "git", "directory": str(directory),
                "repo_root": str(repo_root), "prefix": prefix})


def _pct(value):
    return "未知" if value is None else f"{value:.1%}"


def _active_mark(value):
    return {True: "active", False: "不活跃", None: "活跃未判定"}[value]


def render_text(result):
    s, p = result["summary"], result["params"]
    lines = [
        f"知识/所有权分析（来源 {result['source'].get('mode', '?')}，"
        "只报告不改仓库；占比是 churn/提交代理，非 blame 行级所有权）",
        f"提交：总 {s['total_commits']}，merge 排除 "
        f"{s['merge_commits_excluded']}，mega-commit 排除 "
        f"{s['mega_commits_excluded']}（触及文件 > {p['max_files']}），"
        f"实际分析 {s['analyzed_commits']}；重命名 {s['rename_entries']}，"
        f"二进制 {s['binary_entries']}，无法识别行 {s['malformed_lines']}",
        f"基准日 {s['baseline_date'] or '未知（日志无时间）'}，"
        f"active 窗口 {p['active_days']} 天"
        f"（cutoff {s['active_cutoff_date'] or '未知'}）；"
        f"作者 {s['authors_seen']}（active {s['active_authors']}，"
        f"不活跃 {s['inactive_authors']}，未判定 "
        f"{s['unknown_activity_authors']}）",
        f"Knowledge islands（主作者占比 >= {p['island_threshold']:g}）："
        f"{s['island_files']}/{s['files_seen']} 文件"
        f"（{_pct(s['island_file_ratio'])}），按当前行数 "
        f"{s['island_lines']}/{s['known_lines_total']}"
        f"（{_pct(s['island_line_ratio'])}，行数未知文件 "
        f"{s['files_lines_unknown']} 个不计入行数口径）",
        f"主作者 active 文件 {s['active_main_author_files']}"
        f"（{_pct(s['active_main_file_ratio'])}，按行数 "
        f"{_pct(s['active_main_line_ratio'])}）；"
        f"former-contributor 风险 {s['former_contributor_files']} 个；"
        f"island-in-hotspot {s['island_in_hotspot_files']} 个",
        "",
        f"Island-in-hotspot 优先清单（显示 "
        f"{len(result['island_in_hotspot'])}/"
        f"{s['island_in_hotspot_files']}）:",
    ]
    if not result["island_in_hotspot"]:
        lines.append("  （无）")
    for f in result["island_in_hotspot"]:
        score = "未知" if f["hotspot_score"] is None \
            else f"{f['hotspot_score']:.2f}"
        lines.append(
            f"  {f['path']} 主作者 {f['main_author']} "
            f"占比{_pct(f['main_share'])}（{f['island_basis']}）"
            f"score={score} churn{f['churn']} "
            f"主作者{_active_mark(f['main_author_active'])}")
    lines += ["", f"Former-contributor 风险（显示 "
              f"{len(result['former_contributor'])}/"
              f"{s['former_contributor_files']}）:"]
    if not result["former_contributor"]:
        lines.append("  （无）")
    for f in result["former_contributor"]:
        lines.append(
            f"  {f['path']} 主作者 {f['main_author']} "
            f"占比{_pct(f['main_share'])} churn{f['churn']} "
            f"最近提交 {f['authors'][0]['last_commit'] or '未知'}")
    lines += ["", f"每文件作者分布（显示 {len(result['files'])}/"
              f"{s['files_total']}，island/hotspot 优先）:"]
    if not result["files"]:
        lines.append("  （无：没有可分析的提交/文件）")
    for f in result["files"]:
        cur = "未知" if f["lines"] is None else str(f["lines"])
        lines.append(
            f"  {f['path']} [{f['pattern_label']}] 主作者 "
            f"{f['main_author']} churn占比{_pct(f['main_churn_share'])} "
            f"提交占比{_pct(f['main_commit_share'])} "
            f"作者{f['author_count']} churn{f['churn']} 当前行数{cur}")
        for a in f["authors"]:
            lines.append(
                f"      {a['author']} churn{a['churn']}"
                f"（{_pct(a['churn_share'])}）提交{a['commits']}"
                f"（{_pct(a['commit_share'])}）"
                f"最近{a['last_commit'] or '未知'} "
                f"{_active_mark(a['active'])}")
    lines += ["", f"作者汇总（显示 {len(result['authors'])}/"
              f"{s['authors_total']}）:"]
    for a in result["authors"]:
        lines.append(
            f"  {a['author']} 触及文件{a['files_touched']} "
            f"主作者文件{a['main_author_files']} island{a['island_files']} "
            f"提交{a['commits']} churn{a['churn']} "
            f"最近{a['last_commit'] or '未知'} {_active_mark(a['active'])}")
    lines.append("")
    lines.append("诚实短板:")
    for note in result["notes"]:
        lines.append(f"  - {note}")
    return "\n".join(lines) + "\n"
