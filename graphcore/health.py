"""图谱健康分析（2026-12-23 新增，独立模块）：循环依赖 / 影响面 /
桥节点（betweenness）/ 疑似死代码。

学 graphify/pydeps/madge/dependency-cruiser（循环依赖报告）、
CodeGraph/GitNexus/Sourcegraph（impact blast radius 按深度分组）、
NetworkX/Memtrace/code-graph-mcp（betweenness 桥节点/架构咽喉）、
Vulture/code-graph-mcp/Knip（未引用符号 + 置信度、入口点豁免）的
公开功能概念，全部自写、纯标准库，未复制任何项目源码。

诚实标注：只看静态图里已解析的 calls/imports/inherits 边
（contains 包含边不算依赖）；动态调用/反射/框架注册看不到，
死代码只是候选清单、不是删除指令；影响面是静态下限。
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque

DEP_KINDS = ("calls", "imports", "inherits")
_ENTRYPOINTS = {"main", "__main__", "__init__", "run", "app", "cli"}


def _dep_adj(graph, kinds=DEP_KINDS):
    """依赖边邻接（正向/反向），只含图中存在的节点。"""
    kinds = set(kinds)
    out, inc = defaultdict(set), defaultdict(set)
    for e in graph.edges:
        if e.kind in kinds and e.source in graph.nodes and e.target in graph.nodes:
            out[e.source].add(e.target)
            inc[e.target].add(e.source)
    for nid in graph.nodes:
        out.setdefault(nid, set())
        inc.setdefault(nid, set())
    return out, inc


def _node_row(graph, nid, **extra):
    n = graph.nodes[nid]
    row = {"id": nid, "name": n.name, "qualname": n.qualname,
           "kind": n.kind, "path": n.path, "line": n.line,
           "language": n.language}
    row.update(extra)
    return row


# ---------------- 1. 循环依赖（Tarjan SCC，迭代实现防递归爆栈） ----------------
def _sccs(out):
    index, low, on_stack, stack, result = {}, {}, set(), [], []
    counter = 0
    for root in sorted(out):
        if root in index:
            continue
        work = [(root, iter(sorted(out[root])))]
        index[root] = low[root] = counter; counter += 1
        stack.append(root); on_stack.add(root)
        while work:
            node, it = work[-1]
            advanced = False
            for nxt in it:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter; counter += 1
                    stack.append(nxt); on_stack.add(nxt)
                    work.append((nxt, iter(sorted(out[nxt]))))
                    advanced = True
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                comp = []
                while True:
                    w = stack.pop(); on_stack.discard(w); comp.append(w)
                    if w == node:
                        break
                result.append(sorted(comp))
    return result


def _example_cycle(members, out):
    """在 SCC 内找一条回到起点的具体环路（给人看的例子，非全部环）。"""
    member_set, start = set(members), members[0]
    # BFS 从 start 的后继找回到 start 的最短路
    prev, q = {}, deque()
    for nb in sorted(out[start] & member_set):
        if nb == start:
            return [start, start]
        prev[nb] = start; q.append(nb)
    while q:
        cur = q.popleft()
        for nb in sorted(out[cur] & member_set):
            if nb == start:
                path, node = [start], cur
                chain = []
                while node != start:
                    chain.append(node); node = prev[node]
                return path + list(reversed(chain)) + [start]
            if nb not in prev:
                prev[nb] = cur; q.append(nb)
    return members + [members[0]]


def cycles(graph, kinds=DEP_KINDS):
    """循环依赖报告：SCC 大小>1 即成环（pydeps/madge 式）。

    返回 {cycles:[{size,nodes,files,edge_kinds,example}], count, note}。
    """
    out, _inc = _dep_adj(graph, kinds)
    found = []
    for comp in _sccs(out):
        if len(comp) < 2:
            continue
        member_set = set(comp)
        edge_kinds = Counter(e.kind for e in graph.edges
                             if e.source in member_set and e.target in member_set
                             and e.kind in set(kinds))
        found.append({
            "size": len(comp),
            "nodes": [_node_row(graph, nid) for nid in comp],
            "files": sorted({graph.nodes[n].path for n in comp if graph.nodes[n].path}),
            "edge_kinds": dict(edge_kinds),
            "example": _example_cycle(comp, out),
        })
    found.sort(key=lambda c: (-c["size"], c["nodes"][0]["id"]))
    return {"cycles": found, "count": len(found),
            "note": "基于静态 calls/imports/inherits 边的强连通分量；"
                    "example 只是环内一条示例路径，不是全部环路。"}


# ---------------- 2. 影响面 / blast radius ----------------
def impact(graph, term, max_depth=3, direction="dependents"):
    """改动影响面：沿依赖边反向（谁依赖我）传递展开，按深度分组。

    direction='dependents' 反向查调用者/导入者/子类（默认）；
    'dependencies' 正向查我依赖谁。max_depth<=0 表示不限深度。
    风险等级是启发式（受影响节点数+深度），明示非精确评估。
    """
    if direction not in ("dependents", "dependencies"):
        raise ValueError("direction 只能是 dependents/dependencies")
    root = graph.resolve(term)
    out, inc = _dep_adj(graph)
    adj = inc if direction == "dependents" else out
    depth_of = {root.id: 0}
    q = deque([root.id])
    via = {}
    edge_kind = {}
    for e in graph.edges:
        if e.kind in DEP_KINDS:
            key = (e.target, e.source) if direction == "dependents" else (e.source, e.target)
            edge_kind.setdefault(key, e.kind)
    while q:
        cur = q.popleft()
        if max_depth and max_depth > 0 and depth_of[cur] >= max_depth:
            continue
        for nb in sorted(adj[cur]):
            if nb not in depth_of:
                depth_of[nb] = depth_of[cur] + 1
                via[nb] = cur
                q.append(nb)
    by_depth = defaultdict(list)
    for nid, d in depth_of.items():
        if d:
            by_depth[d].append(_node_row(
                graph, nid, depth=d, via=via.get(nid, ""),
                via_kind=edge_kind.get((via.get(nid, ""), nid), "")))
    for rows in by_depth.values():
        rows.sort(key=lambda r: r["id"])
    affected = [r for d in sorted(by_depth) for r in by_depth[d]]
    files = sorted({r["path"] for r in affected if r["path"]})
    total, maxd = len(affected), max(by_depth, default=0)
    risk = "high" if total >= 20 or (total >= 8 and maxd >= 3) else \
        "medium" if total >= 5 or maxd >= 3 else "low"
    return {"root": _node_row(graph, root.id), "direction": direction,
            "max_depth": max_depth, "total": total, "deepest": maxd,
            "by_depth": {str(d): by_depth[d] for d in sorted(by_depth)},
            "affected_files": files, "risk": risk,
            "note": "静态影响面下限：动态调用/反射/框架注册的依赖不在图里；"
                    "风险等级为节点数+深度的启发式。"}


# ---------------- 3. 桥节点（Brandes betweenness，有向无权） ----------------
def bridges(graph, top=10):
    """桥节点排序：betweenness 中心性（架构咽喉，删了图就断成两截的节点）。

    Brandes 算法自写实现；只算依赖边；归一化 1/((n-1)(n-2))（有向）。
    大图复杂度 O(V*E)，节点很多时请先导出子图再算。
    """
    out, _inc = _dep_adj(graph)
    ids = sorted(graph.nodes)
    cb = {nid: 0.0 for nid in ids}
    for s in ids:
        stack, pred = [], defaultdict(list)
        sigma = dict.fromkeys(ids, 0.0); sigma[s] = 1.0
        dist = dict.fromkeys(ids, -1); dist[s] = 0
        q = deque([s])
        while q:
            v = q.popleft(); stack.append(v)
            for w in sorted(out[v]):
                if dist[w] < 0:
                    dist[w] = dist[v] + 1; q.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]; pred[w].append(v)
        delta = dict.fromkeys(ids, 0.0)
        while stack:
            w = stack.pop()
            for v in pred[w]:
                if sigma[w]:
                    delta[v] += sigma[v] / sigma[w] * (1.0 + delta[w])
            if w != s:
                cb[w] += delta[w]
    n = len(ids)
    scale = 1.0 / ((n - 1) * (n - 2)) if n > 2 else 0.0
    indeg, outdeg = graph.degrees()
    rows = [_node_row(graph, nid, betweenness=round(cb[nid] * scale, 6),
                      in_degree=indeg[nid], out_degree=outdeg[nid])
            for nid in ids]
    rows.sort(key=lambda r: (-r["betweenness"], r["id"]))
    return rows[:max(0, int(top))]


# ---------------- 4. 疑似死代码 / 孤儿模块 ----------------
def dead_code(graph, include_modules=True):
    """疑似死代码候选：无任何 calls/imports/inherits 入边的符号。

    豁免入口点（main/run/app/cli）、dunder、test_* 与 tests 目录
    （测试函数靠框架发现、不是被调用）。置信度学 Vulture 的粗分级：
    私有符号 70、公开符号 60、孤儿模块 50——只是候选，删前人工确认，
    动态调用/反射/对外 API 都可能误报。
    """
    _out, inc = _dep_adj(graph)
    symbols, modules = [], []
    for nid in sorted(graph.nodes):
        n = graph.nodes[nid]
        if inc[nid]:
            continue
        path = n.path.replace("\\", "/")
        if n.kind in ("function", "method", "class"):
            if n.name in _ENTRYPOINTS or (n.name.startswith("__")
                                          and n.name.endswith("__")):
                continue
            if n.name.startswith("test_") or "/tests/" in f"/{path}" \
                    or path.startswith("tests/"):
                continue
            conf = 70 if n.name.startswith("_") else 60
            symbols.append(_node_row(graph, nid, confidence=conf,
                                     reason="无调用/导入/继承入边"))
        elif n.kind == "module" and include_modules:
            stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
            if stem in _ENTRYPOINTS or stem == "__init__" \
                    or stem.startswith("test_") or "/tests/" in f"/{path}":
                continue
            modules.append(_node_row(graph, nid, confidence=50,
                                     reason="无模块导入它（孤儿模块）"))
    symbols.sort(key=lambda r: (-r["confidence"], r["id"]))
    return {"symbols": symbols, "orphan_modules": modules,
            "count": len(symbols) + len(modules),
            "note": "候选清单不是删除指令：动态调用/反射/框架注册/对外 API "
                    "都可能误报，删前人工确认。"}
