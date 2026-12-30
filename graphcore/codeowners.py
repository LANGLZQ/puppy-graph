"""CODEOWNERS 解析与所有权覆盖分析（2026-12-30 新增，独立模块）。

补此前短板「knowledge 未解析 CODEOWNERS，所有权信号只有 git 历史
一源」。语义学 GitHub CODEOWNERS（muse 真实联网搜索转交：knowwhyy.com、
shippedbyagents.com、moderngitacademy.com、agentarchitectureweekly.com、
polyatic.com 转述 GitHub 官方 About code owners，详见 RESEARCH.md），
全部自写、纯标准库，未复制任何项目源码：

- 文件位置优先级 .github/CODEOWNERS > CODEOWNERS > docs/CODEOWNERS，
  只用第一个找到的；文件须 <3MB（超限明示警告，GitHub 不会加载）。
- 每行 pattern + owners（@user、@org/team、邮箱）；无 owners 的行
  表示显式无人负责（覆盖前面规则的 owners）；最后匹配行胜出，
  不合并 owners；行首 # 注释，owners 后 # 内联注释。
- pattern 类 gitignore 但不支持 ! 否定、[ ] 字符范围、\\# 转义：
  出现即明示不支持并计数警告、该规则不参与匹配，绝不静默误匹配。
  * 匹配一切、*.js 任意层级、/docs/ 根目录下全部、docs/* 只直接
  子项、apps/ 任意层级同名目录、**/logs 任意层级 logs 目录；
  含中间斜杠锚定根目录；大小写敏感。

诚实口径：只报告不改仓库；文件清单为目录下实际文件（排除 .git，
含未跟踪/被 gitignore 的文件，不是 git ls-files 的已跟踪清单），
或 --git-log 时为已分析提交触及的文件（merge/mega 排除同 history）；
dead/shadowed 判定只基于本次文件清单，不是对一切可能路径的证明；
与 knowledge 交叉时主作者邮箱与 owners 只按字符串比对（邮箱
casefold），@user 无法可靠对应邮箱（明示 basis），团队 owner
@org/team 不判定 mismatch 并计数。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import history, knowledge

CODEOWNERS_LOCATIONS = (".github/CODEOWNERS", "CODEOWNERS",
                        "docs/CODEOWNERS")
MAX_CODEOWNERS_BYTES = 3 * 1024 * 1024  # GitHub 要求 <3MB

# @user：GitHub 用户名（字母数字与单连字符，不以连字符开头/结尾）；
# @org/team：org 同用户名规则，team slug 允许字母数字/连字符/下划线/点；
# 邮箱：宽松的本地@域名.后缀。认不出的 owner 记坏行，不静默丢弃。
_USER_RE = re.compile(r"^@[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
_TEAM_RE = re.compile(
    r"^@[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}"
    r"/[A-Za-z0-9][A-Za-z0-9._-]*$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class CodeownersError(ValueError):
    """CODEOWNERS 输入/参数问题，CLI 退出码非 0。"""


def owner_kind(owner):
    """owner 字符串分类：user / team / email / invalid。"""
    if _TEAM_RE.match(owner):
        return "team"
    if _USER_RE.match(owner):
        return "user"
    if _EMAIL_RE.match(owner):
        return "email"
    return "invalid"


def _unsupported_reason(pattern):
    """GitHub CODEOWNERS 不支持的 pattern 写法，返回原因或 None。"""
    if pattern.startswith("!"):
        return "不支持 ! 否定（GitHub CODEOWNERS 无否定语义）"
    if "[" in pattern or "]" in pattern:
        return "不支持 [ ] 字符范围"
    if "\\#" in pattern:
        return "不支持 \\# 转义"
    if "\\" in pattern:
        return "不支持反斜杠转义"
    return None


def _segment_regex(segment):
    """单个路径段 glob → 正则（* 不跨 /，? 单字符不跨 /）。"""
    out = []
    for ch in segment:
        if ch == "*":
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(ch))
    return "".join(out)


def _pattern_regex(body):
    """锚定 pattern 主体（已去首尾斜杠）→ 整路径正则。

    ** 须为完整路径段才跨层级：**/ 前缀可零层、/** 后缀可零层、
    /**/ 中间可零层；段内 ** 按普通 * 处理（不跨 /）。
    """
    segments = body.split("/")
    parts = []
    for i, seg in enumerate(segments):
        last = i == len(segments) - 1
        if seg == "**":
            if len(segments) == 1:
                parts.append(".*")
            elif last:
                parts.append("(?:/.*)?")
            elif i == 0:
                parts.append("(?:.*/)?")
                continue  # 下一段不再加分隔斜杠
            else:
                parts.append("/(?:.*/)?")
                continue
        else:
            if i and not parts[-1].endswith(")?"):
                parts.append("/")
            parts.append(_segment_regex(seg))
    return re.compile("^" + "".join(parts) + "$")


class Rule:
    """一条 CODEOWNERS 规则（pattern + owners + 匹配语义）。"""

    __slots__ = ("line_no", "pattern", "owners", "raw", "supported",
                 "warning", "anchored", "dir_only", "_regex",
                 "_allow_ancestor")

    def __init__(self, line_no, pattern, owners, raw):
        self.line_no = line_no
        self.pattern = pattern
        self.owners = owners
        self.raw = raw
        self.warning = _unsupported_reason(pattern)
        self.supported = self.warning is None
        body = pattern
        self.dir_only = body.endswith("/") and len(body) > 1
        if self.dir_only:
            body = body[:-1]
        self.anchored = body.startswith("/")
        if self.anchored:
            body = body[1:]
        if "/" in body:
            # 含中间斜杠锚定根目录（**/logs 靠 ** 跨层级，不受影响）
            self.anchored = True
        self._regex = _pattern_regex(body) if self.supported else None
        final = body.rsplit("/", 1)[-1]
        # 尾斜杠目录、或末段为字面名（如 **/logs、/apps/github）时，
        # 命中目录即覆盖其下全部文件；末段带通配（docs/*、*.js）
        # 只匹配文件本身，docs/* 不向下钻子目录。
        self._allow_ancestor = self.dir_only or (
            "*" not in final and "?" not in final)

    def matches(self, path):
        """path 为仓库相对 POSIX 路径（无首斜杠）。大小写敏感。"""
        if not self.supported:
            return False
        path = path.strip("/")
        if not path:
            return False
        parts = path.split("/")
        if self.anchored:
            if self._regex.match(path):
                return True
            if self._allow_ancestor:
                # 祖先目录被命中 → 其下文件全覆盖
                for i in range(1, len(parts)):
                    if self._regex.match("/".join(parts[:i])):
                        return True
            return False
        # 无斜杠 pattern：匹配任意层级的同名文件（*.js、*、README.md）
        if self._regex.match(parts[-1]):
            return True
        if self._allow_ancestor:
            # apps/ 等：任意层级同名目录下的文件
            return any(self._regex.match(p) for p in parts[:-1])
        return False

    def to_dict(self):
        return {"line_no": self.line_no, "pattern": self.pattern,
                "owners": list(self.owners), "supported": self.supported,
                "warning": self.warning}


def parse_codeowners(text):
    """解析 CODEOWNERS 文本。

    返回 {rules: [Rule], warnings: [{line_no, raw, reason}],
    bad_lines: [{line_no, raw, reason}], comment_lines, blank_lines}。
    不支持的 pattern（!/[ ]/\\#）与坏行（owner 认不出等）都计数
    明示，不静默；不支持规则保留在 rules 里标 supported=False，
    不参与匹配。
    """
    rules, warnings, bad_lines = [], [], []
    comment_lines = blank_lines = 0
    for line_no, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line:
            blank_lines += 1
            continue
        if line.startswith("#"):
            comment_lines += 1
            continue
        tokens = []
        for tok in line.split():
            if tok.startswith("#"):
                break  # owners 后 # 内联注释，其后全是注释
            tokens.append(tok)
        if not tokens:
            comment_lines += 1
            continue
        pattern, owners = tokens[0], tokens[1:]
        if pattern.strip("/") in ("", ".") or "//" in pattern \
                or ".." in pattern.split("/"):
            bad_lines.append({
                "line_no": line_no, "raw": raw_line.strip(),
                "reason": f"pattern 不合法（空/含 // 或 ..）: {pattern}"})
            continue
        invalid = [o for o in owners if owner_kind(o) == "invalid"]
        if invalid:
            bad_lines.append({
                "line_no": line_no, "raw": raw_line.strip(),
                "reason": f"owner 认不出（须 @user、@org/team 或邮箱）: "
                          f"{', '.join(invalid)}"})
            continue
        rule = Rule(line_no, pattern, owners, raw_line.strip())
        if not rule.supported:
            warnings.append({"line_no": line_no,
                             "raw": raw_line.strip(),
                             "reason": rule.warning})
        rules.append(rule)
    return {"rules": rules, "warnings": warnings, "bad_lines": bad_lines,
            "comment_lines": comment_lines, "blank_lines": blank_lines}


def find_codeowners(directory):
    """按 .github/CODEOWNERS > CODEOWNERS > docs/CODEOWNERS 发现。

    只用第一个找到的。返回 Path 或 None。
    """
    root = Path(directory)
    for rel in CODEOWNERS_LOCATIONS:
        candidate = root / rel
        if candidate.is_file():
            return candidate
    return None


def match_owners(rules, path):
    """最后匹配行胜出（不合并 owners）。返回 (Rule|None, [命中规则])。"""
    hits = [r for r in rules if r.matches(path)]
    return (hits[-1] if hits else None), hits


def list_repo_files(directory):
    """目录下实际文件（相对 POSIX 路径，排除 .git，含未跟踪文件）。

    不跟随目录符号链接。返回排序后的路径列表。
    """
    root = Path(directory)
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d != ".git")
        for name in filenames:
            rel = (Path(dirpath) / name).relative_to(root)
            files.append(rel.as_posix())
    return sorted(files)


def _validate_limit(limit):
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise CodeownersError(f"--limit 必须是正整数: {limit!r}")


def _ratio(num, den):
    return round(num / den, 4) if den else None


def analyze_codeowners(directory, codeowners_file=None, git_log=None,
                       limit=20):
    """CLI 入口：解析 CODEOWNERS + 覆盖率 + 可选 knowledge 交叉。

    无 CODEOWNERS 文件（自动发现三处皆无、或 --codeowners 指定文件
    不存在）诚实报错 CodeownersError，CLI 退出码非 0。
    """
    _validate_limit(limit)
    directory = Path(directory)
    if codeowners_file is not None:
        co_path = Path(codeowners_file)
        if not co_path.is_file():
            raise CodeownersError(
                f"--codeowners 指定的文件不存在: {co_path}")
        discovered = "explicit"
    else:
        if not directory.is_dir():
            raise CodeownersError(
                f"目录不存在，无法发现 CODEOWNERS（或用 --codeowners "
                f"指定文件）: {directory}")
        co_path = find_codeowners(directory)
        if co_path is None:
            raise CodeownersError(
                f"在 {directory} 下没找到 CODEOWNERS（已按优先级查 "
                + "、".join(CODEOWNERS_LOCATIONS)
                + "）；可用 --codeowners 指定文件")
        discovered = co_path.relative_to(directory).as_posix()
    try:
        size = co_path.stat().st_size
        text = co_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise CodeownersError(f"读不了 CODEOWNERS 文件 {co_path}: {exc}")
    oversized = size >= MAX_CODEOWNERS_BYTES

    parsed = parse_codeowners(text)
    rules = parsed["rules"]

    # 文件清单与（可选）knowledge 主作者
    main_authors = {}
    knowledge_summary = None
    if git_log is not None:
        log_path = Path(git_log)
        if not log_path.is_file():
            raise CodeownersError(f"git log 文件不存在: {log_path}")
        try:
            log_text = log_path.read_text(encoding="utf-8",
                                          errors="replace")
        except OSError as exc:
            raise CodeownersError(f"读不了 git log 文件 {log_path}: {exc}")
        root = directory if directory.is_dir() else None
        # 复用 knowledge（merge/mega 排除、主作者口径一致），limit 给
        # 足够大拿全量文件；本命令自己的 --limit 只截断展示。
        kres = knowledge.analyze_commits_knowledge(
            history.parse_git_log(log_text), root=root, limit=1_000_000)
        files = sorted(f["path"] for f in kres["files"])
        main_authors = {f["path"]: f for f in kres["files"]}
        knowledge_summary = {
            "analyzed_commits": kres["summary"]["analyzed_commits"],
            "merge_commits_excluded":
                kres["summary"]["merge_commits_excluded"],
            "mega_commits_excluded":
                kres["summary"]["mega_commits_excluded"],
            "files_seen": kres["summary"]["files_seen"],
        }
        files_source = "git-log（已分析提交触及的文件，merge/mega 已排除）"
    else:
        if not directory.is_dir():
            raise CodeownersError(f"目录不存在: {directory}")
        files = list_repo_files(directory)
        files_source = "目录下实际文件（排除 .git，含未跟踪/被忽略文件）"

    # 逐文件匹配：最后匹配胜出；统计每规则命中/胜出数
    rule_matched = {r.line_no: 0 for r in rules}
    rule_wins = {r.line_no: 0 for r in rules}
    file_rows = []
    owner_counts = {}
    for path in files:
        winner, hits = match_owners(rules, path)
        for r in hits:
            rule_matched[r.line_no] += 1
        if winner is None:
            status, owners, line_no, pattern = "unmatched", [], None, None
        else:
            rule_wins[winner.line_no] += 1
            owners = list(winner.owners)
            status = "owned" if owners else "explicit-no-owner"
            line_no, pattern = winner.line_no, winner.pattern
        for o in owners:
            owner_counts[o] = owner_counts.get(o, 0) + 1
        row = {"path": path, "status": status, "owners": owners,
               "rule_line_no": line_no, "rule_pattern": pattern,
               "matched_rule_lines": [r.line_no for r in hits]}
        if path in main_authors:
            row["main_author"] = main_authors[path]["main_author"]
            row["main_share"] = main_authors[path]["main_share"]
            row["island"] = main_authors[path]["island"]
        file_rows.append(row)

    total = len(file_rows)
    owned = [r for r in file_rows if r["status"] == "owned"]
    explicit = [r for r in file_rows if r["status"] == "explicit-no-owner"]
    unmatched = [r for r in file_rows if r["status"] == "unmatched"]

    rule_rows = []
    for r in rules:
        row = r.to_dict()
        row["matched_files"] = rule_matched[r.line_no]
        row["winning_files"] = rule_wins[r.line_no]
        rule_rows.append(row)
    supported = [r for r in rule_rows if r["supported"]]
    dead = [r for r in supported if r["matched_files"] == 0]
    shadowed = [r for r in supported
                if r["matched_files"] > 0 and r["winning_files"] == 0]

    owners_summary = [{"owner": o, "kind": owner_kind(o), "files": n,
                       "ratio": _ratio(n, total)}
                      for o, n in sorted(owner_counts.items(),
                                         key=lambda kv: (-kv[1], kv[0]))]

    # knowledge 交叉：主作者不在 owners 中（只按字符串比对）
    cross = None
    if git_log is not None:
        mismatch, team_not_judged, matched_owner = [], 0, 0
        no_owner_with_main = 0
        for row in file_rows:
            main = row.get("main_author")
            if main is None:
                continue
            if row["status"] != "owned":
                no_owner_with_main += 1
                continue
            kinds = {owner_kind(o) for o in row["owners"]}
            email_owners = [o for o in row["owners"]
                            if owner_kind(o) == "email"]
            if any(o.casefold() == main.casefold()
                   for o in email_owners):
                matched_owner += 1
            elif "team" in kinds:
                team_not_judged += 1  # 团队成员名单本地无从得知，不判定
            else:
                mismatch.append({
                    "path": row["path"], "main_author": main,
                    "main_share": row.get("main_share"),
                    "island": row.get("island"),
                    "owners": row["owners"],
                    "rule_line_no": row["rule_line_no"],
                    "basis": ("email-owners-present（邮箱字符串比对）"
                              if email_owners else
                              "only-@user（邮箱与 @user 无法可靠对应，"
                              "仅字符串比对，结果不可靠）"),
                })
        mismatch.sort(key=lambda r: (not r["island"], r["path"]))
        cross = {
            "knowledge": knowledge_summary,
            "owner_mismatch": mismatch[:limit],
            "owner_mismatch_total": len(mismatch),
            "mismatch_only_at_user": sum(
                1 for m in mismatch if m["basis"].startswith("only-")),
            "team_owner_not_judged": team_not_judged,
            "main_author_is_email_owner": matched_owner,
            "no_owner_with_main_author": no_owner_with_main,
            "note": "主作者为 committer 邮箱字符串（knowledge 口径，"
                    "别名未合并）；与 owners 只按字符串比对，邮箱与 "
                    "@user 无法可靠对应（only-@user 的 mismatch "
                    "不可靠，单独计数）；含团队 owner @org/team 的"
                    "文件不判定 mismatch 并计数",
        }

    notes = [
        "最后匹配行胜出、不合并 owners；无 owners 的规则表示显式"
        "无人负责，会覆盖前面规则",
        "pattern 类 gitignore 但不支持 ! 否定、[ ] 字符范围、\\# "
        "转义：出现即警告计数且该规则不参与匹配，不静默误匹配；"
        "大小写敏感；含中间斜杠锚定根目录",
        f"文件清单来源：{files_source}；不是 git ls-files 已跟踪清单",
        "dead（未命中任何文件）/shadowed（命中但从未胜出、被后续"
        "规则完全遮蔽）只基于本次文件清单判定，不证明对一切可能"
        "路径成立；删规则前人工确认",
        "只报告，不改仓库；owner 是否真实存在/有写权限本地无法验证",
    ]
    if oversized:
        notes.append(
            f"CODEOWNERS 文件 {size} 字节 >= 3MB：GitHub 不会加载"
            "（须 <3MB），本报告仍按其内容解析仅供本地参考")
    if parsed["warnings"]:
        notes.append(f"不支持 pattern {len(parsed['warnings'])} 条"
                     "已警告且不参与匹配（见 warnings）")
    if parsed["bad_lines"]:
        notes.append(f"坏行 {len(parsed['bad_lines'])} 条已跳过并计数"
                     "（见 bad_lines）")

    return {
        "source": {"directory": str(directory),
                   "codeowners_file": str(co_path),
                   "discovered_as": discovered,
                   "codeowners_bytes": size,
                   "codeowners_oversized": oversized,
                   "git_log": str(git_log) if git_log else None,
                   "files_source": files_source},
        "params": {"limit": limit},
        "summary": {
            "files_total": total,
            "owned_files": len(owned),
            "owned_ratio": _ratio(len(owned), total),
            "explicit_no_owner_files": len(explicit),
            "explicit_no_owner_ratio": _ratio(len(explicit), total),
            "unmatched_files": len(unmatched),
            "unmatched_ratio": _ratio(len(unmatched), total),
            "rules_total": len(rules),
            "rules_supported": len(supported),
            "unsupported_patterns": len(parsed["warnings"]),
            "bad_lines": len(parsed["bad_lines"]),
            "comment_lines": parsed["comment_lines"],
            "blank_lines": parsed["blank_lines"],
            "dead_rules": len(dead),
            "shadowed_rules": len(shadowed),
            "owners_total": len(owners_summary),
        },
        "files": file_rows[:limit],
        "files_shown": min(limit, total),
        "owners": owners_summary[:limit],
        "rules": rule_rows[:limit],
        "dead_rules": dead[:limit],
        "shadowed_rules": shadowed[:limit],
        "warnings": parsed["warnings"],
        "bad_lines": parsed["bad_lines"],
        "cross_knowledge": cross,
        "notes": notes,
    }


def _pct(value):
    return "未知" if value is None else f"{value:.1%}"


def render_text(result):
    s = result["summary"]
    src = result["source"]
    lines = [
        f"CODEOWNERS 所有权覆盖（{src['codeowners_file']}"
        f"［{src['discovered_as']}］，只报告不改仓库）",
        f"文件 {s['files_total']}（{src['files_source']}）：有主 "
        f"{s['owned_files']}（{_pct(s['owned_ratio'])}），显式无人 "
        f"{s['explicit_no_owner_files']}"
        f"（{_pct(s['explicit_no_owner_ratio'])}），未匹配 "
        f"{s['unmatched_files']}（{_pct(s['unmatched_ratio'])}）",
        f"规则 {s['rules_total']}（可匹配 {s['rules_supported']}，"
        f"不支持 pattern {s['unsupported_patterns']}，坏行 "
        f"{s['bad_lines']}，注释 {s['comment_lines']}，空行 "
        f"{s['blank_lines']}）；dead 规则 {s['dead_rules']}，"
        f"被完全遮蔽 {s['shadowed_rules']}；owner 共 "
        f"{s['owners_total']} 个",
        "",
        f"每文件 owners（显示 {result['files_shown']}/"
        f"{s['files_total']}，最后匹配胜出）:",
    ]
    if not result["files"]:
        lines.append("  （无文件）")
    for f in result["files"]:
        if f["status"] == "owned":
            desc = f"{' '.join(f['owners'])}（规则行 {f['rule_line_no']}）"
        elif f["status"] == "explicit-no-owner":
            desc = f"显式无人负责（规则行 {f['rule_line_no']}）"
        else:
            desc = "未匹配（无规则命中）"
        extra = (f" 主作者 {f['main_author']}"
                 if f.get("main_author") else "")
        lines.append(f"  {f['path']} -> {desc}{extra}")
    lines += ["", f"每 owner 负责文件数（显示 {len(result['owners'])}/"
              f"{s['owners_total']}）:"]
    if not result["owners"]:
        lines.append("  （无）")
    for o in result["owners"]:
        lines.append(f"  {o['owner']} [{o['kind']}] {o['files']} 文件"
                     f"（{_pct(o['ratio'])}）")
    lines += ["", f"Dead rules（未命中任何文件，显示 "
              f"{len(result['dead_rules'])}/{s['dead_rules']}）:"]
    if not result["dead_rules"]:
        lines.append("  （无）")
    for r in result["dead_rules"]:
        lines.append(f"  行{r['line_no']} {r['pattern']} "
                     f"{' '.join(r['owners']) or '（显式无人）'}")
    lines += ["", f"被后续规则完全遮蔽（命中但从未胜出，显示 "
              f"{len(result['shadowed_rules'])}/{s['shadowed_rules']}）:"]
    if not result["shadowed_rules"]:
        lines.append("  （无）")
    for r in result["shadowed_rules"]:
        lines.append(f"  行{r['line_no']} {r['pattern']} 命中 "
                     f"{r['matched_files']} 文件但胜出 0"
                     "（如末尾 * 遮蔽前面，基于本次文件清单）")
    if result["warnings"]:
        lines += ["", "不支持 pattern 警告（不参与匹配）:"]
        for w in result["warnings"]:
            lines.append(f"  行{w['line_no']} {w['raw']} —— {w['reason']}")
    if result["bad_lines"]:
        lines += ["", "坏行（已跳过）:"]
        for b in result["bad_lines"]:
            lines.append(f"  行{b['line_no']} {b['raw']} —— {b['reason']}")
    cross = result["cross_knowledge"]
    if cross is not None:
        lines += ["", f"与 knowledge 交叉：owner-mismatch（主作者不在 "
                  f"owners 中，显示 {len(cross['owner_mismatch'])}/"
                  f"{cross['owner_mismatch_total']}；其中仅 @user "
                  f"字符串比对不可靠 {cross['mismatch_only_at_user']}；"
                  f"团队 owner 未判定 {cross['team_owner_not_judged']}；"
                  f"主作者即邮箱 owner "
                  f"{cross['main_author_is_email_owner']}；无主但有"
                  f"主作者 {cross['no_owner_with_main_author']}）:"]
        if not cross["owner_mismatch"]:
            lines.append("  （无）")
        for m in cross["owner_mismatch"]:
            lines.append(
                f"  {m['path']} 主作者 {m['main_author']}"
                f"{'（island）' if m['island'] else ''} owners "
                f"{' '.join(m['owners'])}（规则行 {m['rule_line_no']}）"
                f"［{m['basis']}］")
        lines.append(f"  注：{cross['note']}")
    lines.append("")
    lines.append("诚实短板:")
    for note in result["notes"]:
        lines.append(f"  - {note}")
    return "\n".join(lines) + "\n"
