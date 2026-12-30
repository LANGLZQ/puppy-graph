"""架构分析（v1.2 新增，独立模块）：模块耦合指标 / DSM 依赖矩阵 /
架构规则门禁（forbidden/layers/independence）/ 图快照 diff（漂移）/
受影响测试选择（test-impact）。

学 dependency-cruiser / import-linter / ArchUnit（禁止依赖、分层、
独立性规则 + CI 退出码）、Robert Martin 包指标（Ca/Ce/I=Ce/(Ca+Ce)）、
IntelliJ DSM / Lattix（行=依赖方、列=被依赖方、反馈边）、
codeknow/arcade-agent（基线快照对比架构漂移）、
pytest-impacted/pytest-depper（变更文件→传递依赖→受影响测试，
conftest/依赖清单变更触发全量）的公开功能概念，全部自写、
纯标准库，未复制任何项目源码。

诚实标注：只看静态 calls/imports/inherits 边；抽象度无源码属性
可用时以「被继承的类占比」作代理并明示 proxy，不是真抽象类占比；
规则按正则匹配 path/qualname/id，写错正则会误判；test-impact 是
静态下限（动态导入/覆盖率数据不在图里），宁多跑勿漏跑。
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from pathlib import Path

from . import health

DEP_KINDS = health.DEP_KINDS
_CONFIG_FILES = {"conftest.py", "pyproject.toml", "requirements.txt",
                 "setup.cfg", "setup.py", "Pipfile", "package.json",
                 "package-lock.json", "yarn.lock", "uv.lock", "Cargo.toml",
                 "go.mod", "pom.xml", "build.gradle"}


def _group_of(node):
    """模块分组：节点所在目录（无路径的外部节点归 external）。"""
    if node.kind == "external" or not node.path:
        return "(external)"
    parent = str(Path(node.path.replace("\\", "/")).parent)
    return "." if parent in ("", ".") else parent


def _dep_edges(graph, kinds=DEP_KINDS):
    kinds = set(kinds)
    return [e for e in graph.edges if e.kind in kinds
            and e.source in graph.nodes and e.target in graph.nodes]


# ---------------- 1. 模块耦合指标（Martin Ca/Ce/I + 抽象度代理） ----------------
def coupling(graph):
    """按目录分组算 Ca（谁依赖我）/ Ce（我依赖谁）/ 不稳定度 I。

    Ca/Ce 按「外部不同节点数」计（Martin 原义按类计，这里按节点计并明示）。
    abstractness_proxy = 组内被 inherits 的类 / 组内类总数（图里没有
    abstract 标记，只能代理）；distance_proxy = |A_proxy + I - 1|。
    zone 为启发式标签：stable-core / leaf / pain-risk / balanced / isolated。
    """
    groups = defaultdict(list)
    for n in graph.nodes.values():
        groups[_group_of(n)].append(n)
    ca, ce = defaultdict(set), defaultdict(set)
    internal, cross = Counter(), Counter()
    inherited = set()
    for e in _dep_edges(graph):
        gs, gt = _group_of(graph.nodes[e.source]), _group_of(graph.nodes[e.target])
        if e.kind == "inherits":
            inherited.add(e.target)
        if gs == gt:
            internal[gs] += 1
        else:
            ce[gs].add(e.target); ca[gt].add(e.source)
            cross[gs] += 1; cross[gt] += 1
    rows = []
    for gname in sorted(groups):
        nodes = groups[gname]
        classes = [n for n in nodes if n.kind == "class"]
        a_proxy = (sum(1 for n in classes if n.id in inherited) / len(classes)
                   if classes else 0.0)
        ca_n, ce_n = len(ca[gname]), len(ce[gname])
        inst = ce_n / (ca_n + ce_n) if (ca_n + ce_n) else 0.0
        if ca_n == 0 and ce_n == 0:
            zone = "isolated"
        elif inst <= 0.2 and ca_n >= 3:
            zone = "stable-core"
        elif inst >= 0.8:
            zone = "leaf"
        elif inst <= 0.2 and a_proxy == 0.0 and ca_n >= 1:
            zone = "pain-risk"
        else:
            zone = "balanced"
        rows.append({
            "group": gname, "nodes": len(nodes),
            "classes": len(classes), "ca": ca_n, "ce": ce_n,
            "instability": round(inst, 4),
            "abstractness_proxy": round(a_proxy, 4),
            "distance_proxy": round(abs(a_proxy + inst - 1), 4),
            "internal_edges": internal[gname],
            "cross_edges": cross[gname], "zone": zone,
        })
    rows.sort(key=lambda r: (-r["ca"] - r["ce"], r["group"]))
    return {"groups": rows,
            "note": "Ca/Ce 按外部不同节点数计；abstractness 为被继承类占比"
                    "代理（proxy），非真抽象类占比；zone 为启发式。"}


# ---------------- 2. DSM 依赖结构矩阵 ----------------
def dsm(graph, max_groups=30):
    """DSM：行=依赖方、列=被依赖方，单元格=依赖边数。

    分组按耦合总量取前 max_groups；feedback_edges 为对角线以上的
    边数（按当前排序的反馈/潜在环信号），排序本身不做三角化优化。
    """
    rows = coupling(graph)["groups"][:max(1, int(max_groups))]
    names = [r["group"] for r in rows]
    idx = {g: i for i, g in enumerate(names)}
    matrix = [[0] * len(names) for _ in names]
    for e in _dep_edges(graph):
        gs = _group_of(graph.nodes[e.source])
        gt = _group_of(graph.nodes[e.target])
        if gs in idx and gt in idx and gs != gt:
            matrix[idx[gs]][idx[gt]] += 1
    feedback = sum(matrix[i][j] for i in range(len(names))
                   for j in range(len(names)) if j < i)
    mutual = [(names[i], names[j]) for i in range(len(names))
              for j in range(i + 1, len(names))
              if matrix[i][j] and matrix[j][i]]
    return {"groups": names, "matrix": matrix,
            "feedback_edges": feedback,
            "mutual_pairs": [list(p) for p in mutual],
            "note": "行依赖列；对角线已排除组内边；mutual_pairs 为双向"
                    "依赖（环的强信号）；排序按耦合总量，非三角化最优。"}


# ---------------- 3. 架构规则门禁 ----------------
def _compile(pat, what):
    try:
        return re.compile(pat)
    except re.error as exc:
        raise ValueError(f"规则正则无效（{what}: {pat!r}）: {exc}") from exc


def _label(node):
    return f"{node.path} {node.qualname} {node.id}"


def check_rules(graph, rules=None, forbid=None, layers=None):
    """架构规则检查。rules 为 dict（可从 JSON 读）：

    {"forbidden": [{"name":..,"from":regex,"to":regex}],
     "layers": [regex, ...]            # 从上层到下层；下层不得依赖上层
     "independence": [[regex, regex]]} # 两组不得互相依赖（任一方向）
    forbid: ["from_regex->to_regex", ...]；layers: [regex, ...] 亦可直传。
    返回 {violations:[{rule,kind,source,target,edge_kind,path,line}],
          count, ok, note}。只查依赖边（contains 不算）。
    """
    rules = dict(rules or {})
    forbidden = list(rules.get("forbidden") or [])
    for spec in forbid or []:
        if "->" not in spec:
            raise ValueError(f"--forbid 需为 'from_regex->to_regex'，收到: {spec!r}")
        frm, to = spec.split("->", 1)
        forbidden.append({"name": f"forbid {frm}->{to}",
                          "from": frm.strip(), "to": to.strip()})
    layer_pats = layers or rules.get("layers") or []
    independence = rules.get("independence") or []
    if not forbidden and not layer_pats and not independence:
        raise ValueError("没有规则：给 --rules 文件，或 --forbid / --layers")
    compiled_forbidden = [
        (r.get("name") or f"forbidden[{i}]",
         _compile(r["from"], "from"), _compile(r["to"], "to"))
        for i, r in enumerate(forbidden)]
    compiled_layers = [_compile(p, "layers") for p in layer_pats]
    compiled_indep = [(_compile(a, "independence"), _compile(b, "independence"),
                       f"{a} ⟂ {b}") for a, b in independence]

    def layer_of(node):
        lab = _label(node)
        for i, pat in enumerate(compiled_layers):
            if pat.search(lab):
                return i
        return None

    violations = []
    for e in _dep_edges(graph):
        src, dst = graph.nodes[e.source], graph.nodes[e.target]
        slab, dlab = _label(src), _label(dst)
        base = {"source": e.source, "target": e.target, "edge_kind": e.kind,
                "path": src.path, "line": e.line}
        for name, fpat, tpat in compiled_forbidden:
            if fpat.search(slab) and tpat.search(dlab):
                violations.append({"rule": name, "kind": "forbidden", **base})
        if compiled_layers:
            si, di = layer_of(src), layer_of(dst)
            if si is not None and di is not None and si > di:
                violations.append({
                    "rule": f"layers: 第{si}层不得依赖第{di}层"
                            f"（{layer_pats[si]} -> {layer_pats[di]}）",
                    "kind": "layers", **base})
        for apat, bpat, name in compiled_indep:
            if (apat.search(slab) and bpat.search(dlab)) or \
               (bpat.search(slab) and apat.search(dlab)):
                violations.append({"rule": f"independence: {name}",
                                   "kind": "independence", **base})
    violations.sort(key=lambda v: (v["rule"], v["source"], v["target"]))
    return {"violations": violations, "count": len(violations),
            "ok": not violations,
            "note": "只查静态 calls/imports/inherits 边；正则匹配 "
                    "path+qualname+id；动态依赖不在图里，ok 不等于无违规。"}


# ---------------- 4. 图快照 diff（架构漂移） ----------------
def diff_graphs(old, new):
    """两张图的节点/边增删与属性变化 + 循环数变化（漂移信号）。"""
    old_ids, new_ids = set(old.nodes), set(new.nodes)
    added = sorted(new_ids - old_ids)
    removed = sorted(old_ids - new_ids)
    changed = []
    for nid in sorted(old_ids & new_ids):
        o, n = old.nodes[nid], new.nodes[nid]
        diffs = {k: [getattr(o, k), getattr(n, k)]
                 for k in ("name", "kind", "path", "language", "qualname")
                 if getattr(o, k) != getattr(n, k)}
        if diffs:
            changed.append({"id": nid, "fields": diffs})
    old_edges = {(e.source, e.target, e.kind) for e in old.edges}
    new_edges = {(e.source, e.target, e.kind) for e in new.edges}
    fmt = lambda s: [{"source": a, "target": b, "kind": k}
                     for a, b, k in sorted(s)]
    old_cycles = health.cycles(old)["count"]
    new_cycles = health.cycles(new)["count"]
    return {
        "added_nodes": added, "removed_nodes": removed,
        "changed_nodes": changed,
        "added_edges": fmt(new_edges - old_edges),
        "removed_edges": fmt(old_edges - new_edges),
        "summary": {
            "nodes": [len(old_ids), len(new_ids)],
            "edges": [len(old_edges), len(new_edges)],
            "added_nodes": len(added), "removed_nodes": len(removed),
            "changed_nodes": len(changed),
            "added_edges": len(new_edges - old_edges),
            "removed_edges": len(old_edges - new_edges),
            "cycles": [old_cycles, new_cycles],
            "new_cycles": max(0, new_cycles - old_cycles),
        },
        "note": "节点身份按 id（不含行号，行号变化不算 changed）；"
                "new_cycles>0 是架构漂移的强信号，建议配合 check 门禁。",
    }


# ---------------- 5. 受影响测试选择（test-impact） ----------------
_TEST_RE = re.compile(
    r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+$|[^/]+_test\.[^/]+$|"
    r"[^/]+\.(test|spec)\.[^/]+$|(^|/)[^/]*Test\.(java|kt|cs)$|"
    r"(^|/)conftest\.py$")


def is_test_path(path):
    return bool(_TEST_RE.search((path or "").replace("\\", "/")))


def affected_tests(graph, changed_files):
    """变更文件 → 传递依赖它的节点 → 其中落在测试文件里的那些。

    conftest/依赖清单变更 → 全部测试（学 pytest-impacted 的保守策略）；
    图里找不到的变更文件列入 unmatched（可能已删除/未扫描，人工确认）。
    """
    changed = [str(c).replace("\\", "/").lstrip("./") for c in changed_files]
    all_test_files = sorted({n.path for n in graph.nodes.values()
                             if n.path and is_test_path(n.path)})
    trigger_all = [c for c in changed
                   if Path(c).name in _CONFIG_FILES]
    seeds, unmatched = set(), []
    by_path = defaultdict(list)
    for n in graph.nodes.values():
        if n.path:
            by_path[n.path.replace("\\", "/")].append(n.id)
    for c in changed:
        hits = by_path.get(c) or [nid for p, ids in by_path.items()
                                  if p.endswith("/" + c) for nid in ids]
        if hits:
            seeds.update(hits)
        elif Path(c).name not in _CONFIG_FILES:
            unmatched.append(c)
    # 反向传递闭包：谁（传递）依赖种子节点
    _out, inc = health._dep_adj(graph)
    seen, q = set(seeds), deque(seeds)
    while q:
        cur = q.popleft()
        for nb in inc[cur]:
            if nb not in seen:
                seen.add(nb); q.append(nb)
    if trigger_all:
        tests = all_test_files
        reason = f"配置/依赖文件变更触发全量: {', '.join(trigger_all)}"
    else:
        tests = sorted({graph.nodes[nid].path for nid in seen
                        if graph.nodes[nid].path
                        and is_test_path(graph.nodes[nid].path)})
        reason = "静态传递依赖命中"
    return {"changed_files": changed, "unmatched": unmatched,
            "trigger_all": trigger_all, "affected_nodes": len(seen),
            "tests": tests, "test_count": len(tests),
            "all_test_files": len(all_test_files), "reason": reason,
            "note": "静态下限：动态导入/反射/数据文件依赖不在图里，"
                    "选出的测试是最小集不是保证集；unmatched 需人工确认。"}
