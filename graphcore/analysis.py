"""图谱分析（v1.1 新增，独立模块）：社区发现 / 关键节点排序 /
自然语言式查询（关键词→子图）/ 子图导出 / 增量更新。

学 graphify（社区发现、god nodes、增量 --update、GraphML 导出）、
Roam/Memtrace（Louvain 社区 + PageRank 关键符号）、Aider repo-map
（PageRank 排序选上下文）的公开功能概念，全部自写、纯标准库，
未复制任何项目源码。诚实标注：社区用 Louvain 第一阶段模块度贪心，
不是完整 Louvain 多层聚合；自然语言查询是关键词
打分+BFS 扩展，不是语义/向量检索，不改变原图。
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict, deque
from dataclasses import asdict
from pathlib import Path

from .core import Graph, LANG_BY_EXT, IGNORE_DIRS, MAX_FILE_BYTES, build_graph

_STOP = set("的了是在和与或及把被让给对从到为以之其这那有无不也都就而但如果"
            "什么怎么如何哪些哪个谁为什么请问一下看看找查显示列出相关有关"
            "the a an and or of to in for on with is are what how which who "
            "show find list related about please".split())


def _adjacency(graph, directed=False):
    adj = defaultdict(dict)  # id -> {neighbor: weight}
    for e in graph.edges:
        adj[e.source][e.target] = adj[e.source].get(e.target, 0) + 1
        if not directed:
            adj[e.target][e.source] = adj[e.target].get(e.source, 0) + 1
    for nid in graph.nodes:
        adj.setdefault(nid, {})
    return adj


def pagerank(graph, damping=0.85, iterations=100, tol=1e-9):
    """有向 PageRank（悬挂节点均匀分配）。返回 {node_id: score}，和≈1。"""
    ids = list(graph.nodes)
    if not ids:
        return {}
    out = defaultdict(list)
    for e in graph.edges:
        out[e.source].append(e.target)
    n = len(ids)
    rank = {i: 1.0 / n for i in ids}
    for _ in range(iterations):
        dangling = sum(rank[i] for i in ids if not out.get(i))
        new = {i: (1 - damping) / n + damping * dangling / n for i in ids}
        for src, targets in out.items():
            share = damping * rank[src] / len(targets)
            for t in targets:
                new[t] += share
        if sum(abs(new[i] - rank[i]) for i in ids) < tol:
            rank = new
            break
        rank = new
    return rank


def key_nodes(graph, top=10):
    """关键节点排序：PageRank 为主，附入/出/总度（graphify god nodes 式）。"""
    pr = pagerank(graph)
    indeg, outdeg = graph.degrees()
    rows = [{"id": nid, "name": graph.nodes[nid].name,
             "qualname": graph.nodes[nid].qualname,
             "kind": graph.nodes[nid].kind, "path": graph.nodes[nid].path,
             "pagerank": round(pr.get(nid, 0.0), 6),
             "in_degree": indeg[nid], "out_degree": outdeg[nid],
             "total_degree": indeg[nid] + outdeg[nid]}
            for nid in graph.nodes]
    rows.sort(key=lambda r: (-r["pagerank"], -r["total_degree"], r["id"]))
    return rows[:max(0, int(top))]


def communities(graph, max_rounds=50):
    """确定性标签传播社区发现（无向加权；平局取字典序最小标签，可复现）。

    返回 {communities:[{id,size,nodes,top_nodes,kinds,internal_edges,
    external_edges}], assignment:{node_id:cid}, modularity:float,
    method:诚实标注}。孤立节点自成一社区。
    """
    adj = _adjacency(graph)
    # Louvain 第一阶段：逐节点贪心迁移到模块度增益最大的邻居社区
    # （确定性顺序/平局规则；未做多层聚合，诚实标注见 method）
    label = {nid: nid for nid in graph.nodes}
    deg = {nid: sum(adj[nid].values()) for nid in graph.nodes}
    m2 = sum(deg.values())  # 2m
    if m2:
        sigma = {nid: deg[nid] for nid in graph.nodes}  # 社区总度
        for _ in range(max_rounds):
            moved = False
            for nid in sorted(graph.nodes):
                if not adj[nid]:
                    continue
                cur = label[nid]
                sigma[cur] -= deg[nid]
                kin = Counter()
                for nb, w in adj[nid].items():
                    if nb != nid:
                        kin[label[nb]] += w
                def gain(c):
                    return kin.get(c, 0) - sigma.get(c, 0) * deg[nid] / m2
                best = min(kin, key=lambda c: (-gain(c), c)) if kin else cur
                target = best if gain(best) > gain(cur) + 1e-12 else cur
                label[nid] = target
                sigma[target] = sigma.get(target, 0) + deg[nid]
                if target != cur:
                    moved = True
            if not moved:
                break
    groups = defaultdict(list)
    for nid, lab in label.items():
        groups[lab].append(nid)
    ordered = sorted(groups.values(), key=lambda g: (-len(g), sorted(g)[0]))
    assignment, comms = {}, []
    pr = pagerank(graph)
    for cid, members in enumerate(ordered):
        members = sorted(members)
        for m in members:
            assignment[m] = cid
        member_set = set(members)
        internal = sum(1 for e in graph.edges
                       if e.source in member_set and e.target in member_set)
        external = sum(1 for e in graph.edges
                       if (e.source in member_set) != (e.target in member_set))
        comms.append({
            "id": cid, "size": len(members), "nodes": members,
            "top_nodes": sorted(members, key=lambda m: (-pr.get(m, 0), m))[:5],
            "kinds": dict(Counter(graph.nodes[m].kind for m in members)),
            "internal_edges": internal, "external_edges": external})
    return {"communities": comms, "assignment": assignment,
            "modularity": round(_modularity(graph, assignment), 4),
            "method": "Louvain 第一阶段模块度贪心（确定性），未做多层聚合"}


def _modularity(graph, assignment):
    """无向模块度 Q（Newman）。无边返回 0。"""
    adj = _adjacency(graph)
    m2 = sum(sum(v.values()) for v in adj.values())  # 2m
    if m2 == 0:
        return 0.0
    deg = {nid: sum(adj[nid].values()) for nid in graph.nodes}
    q = 0.0
    for i in graph.nodes:
        for j in graph.nodes:
            if assignment.get(i) == assignment.get(j):
                q += adj[i].get(j, 0) - deg[i] * deg[j] / m2
    return q / m2


def _query_terms(query):
    text = str(query or "").lower()
    terms = []
    for tok in re.findall(r"[a-z0-9_]+|[一-鿿]+", text):
        if tok in _STOP:
            continue
        if re.fullmatch(r"[一-鿿]+", tok) and len(tok) > 2:
            # 中文长串：去停用词后切双字组，提高命中
            cleaned = tok
            for s in sorted(_STOP, key=len, reverse=True):
                if len(s) > 1:
                    cleaned = cleaned.replace(s, " ")
            for part in cleaned.split():
                if len(part) <= 2:
                    terms.append(part)
                else:
                    terms += [part[i:i + 2] for i in range(len(part) - 1)]
        else:
            terms.append(tok)
            terms += [p for p in re.split(r"_", tok) if len(p) > 2]
    return list(dict.fromkeys(t for t in terms if t and t not in _STOP))


def ask(graph, query, hops=1, max_nodes=60, top_matches=8):
    """自然语言式查询：关键词打分找种子节点 → BFS 扩展子图。

    诚实标注：关键词匹配（名/限定名/路径/类型），非语义理解；
    无命中返回空子图并说明，不编造。
    """
    terms = _query_terms(query)
    scored = []
    for n in graph.nodes.values():
        hay_name = n.name.lower()
        hay_qual = n.qualname.lower()
        hay_path = n.path.lower()
        score, hits = 0, []
        for t in terms:
            if t == hay_name or t == hay_qual:
                score += 10; hits.append(t)
            elif t in hay_name or t in hay_qual:
                score += 5; hits.append(t)
            elif t in hay_path:
                score += 2; hits.append(t)
            elif t == n.kind:
                score += 1; hits.append(t)
        if score:
            scored.append((score, n, hits))
    scored.sort(key=lambda r: (-r[0], r[1].id))
    seeds = scored[:max(1, int(top_matches))]
    adj = _adjacency(graph)
    keep, frontier = set(), deque()
    for _s, n, _h in seeds:
        keep.add(n.id); frontier.append((n.id, 0))
    while frontier and len(keep) < max_nodes:
        cur, d = frontier.popleft()
        if d >= max(0, int(hops)):
            continue
        for nb in sorted(adj[cur], key=lambda x: (-adj[cur][x], x)):
            if nb not in keep and len(keep) < max_nodes:
                keep.add(nb); frontier.append((nb, d + 1))
    sub = subgraph(graph, keep)
    return {
        "query": query, "terms": terms,
        "matched": [{"id": n.id, "name": n.name, "kind": n.kind,
                     "path": n.path, "score": s, "hit_terms": h}
                    for s, n, h in seeds],
        "hops": hops, "nodes": [asdict(n) for n in
                                sorted(sub.nodes.values(), key=lambda x: x.id)],
        "edges": [asdict(e) for e in sub.edges],
        "note": ("关键词打分+BFS 子图，非语义/向量检索；"
                 + ("无命中：换个关键词或先 query 搜索。" if not seeds
                    else f"种子 {len(seeds)} 个，扩展 {hops} 跳共 {len(keep)} 节点。")),
        "_subgraph": sub,
    }


def subgraph(graph, node_ids):
    """抽取子图（保留两端都在集合内的边），可直接用 core 的导出。"""
    keep = set(node_ids) & set(graph.nodes)
    sub = Graph()
    for nid in sorted(keep):
        sub.add_node(graph.nodes[nid])
    for e in graph.edges:
        if e.source in keep and e.target in keep:
            sub.add_edge(e.source, e.target, e.kind, e.line, e.confidence,
                         e.confidence_score, e.confidence_reason)
    sub.files_scanned = graph.files_scanned
    return sub


def export_subgraph(graph, node_ids, fmt="json"):
    """子图导出 GraphML/JSON/DOT（复用 core 自写序列化）。"""
    return subgraph(graph, node_ids).export(fmt)


# ---------------- 增量更新 ----------------
def fingerprint(root):
    """文件指纹清单 {相对路径: sha256}，忽略规则与建图一致。"""
    root = Path(root)
    out = {}
    if root.is_file():
        files = [(root, root.name)]
    else:
        files = []
        for dirpath, dirnames, filenames in __import__("os").walk(root):
            dirnames[:] = sorted(d for d in dirnames
                                 if d not in IGNORE_DIRS and not d.startswith(".git"))
            for fn in sorted(filenames):
                p = Path(dirpath) / fn
                if p.suffix.lower() in LANG_BY_EXT:
                    files.append((p, str(p.relative_to(root))))
    for p, rel in files:
        try:
            if p.stat().st_size > MAX_FILE_BYTES:
                continue
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        except OSError:
            continue
    return out


def diff_manifest(old, new):
    old, new = dict(old or {}), dict(new or {})
    return {"added": sorted(set(new) - set(old)),
            "changed": sorted(k for k in set(new) & set(old) if new[k] != old[k]),
            "removed": sorted(set(old) - set(new)),
            "unchanged": sorted(k for k in set(new) & set(old) if new[k] == old[k])}


def incremental_update(old_graph, root, old_manifest):
    """增量更新：只重解析新增/变更文件，删掉已删/变更文件的旧节点。

    未变文件的节点原样保留；变更文件单独建图后合并。诚实短板：
    未变文件指向变更文件的跨文件边在旧节点删除时一并去掉、不会自动
    重连（需全量 build 恢复）；报告里 affected_files 明示范围。
    返回 (new_graph, report)。
    """
    root = Path(root)
    new_manifest = fingerprint(root)
    diff = diff_manifest(old_manifest, new_manifest)
    affected = set(diff["added"]) | set(diff["changed"]) | set(diff["removed"])
    g = Graph()
    kept = 0
    for n in old_graph.nodes.values():
        if n.path and n.path in affected:
            continue
        g.add_node(n); kept += 1
    for e in old_graph.edges:
        if e.source in g.nodes and e.target in g.nodes:
            g.add_edge(e.source, e.target, e.kind, e.line, e.confidence,
                       e.confidence_score, e.confidence_reason)
    reparsed = []
    for rel in diff["added"] + diff["changed"]:
        sub = build_graph(root / rel) if not root.is_file() else build_graph(root)
        # 单文件建图的 path 是文件名，统一改回相对路径并修正 id 中的路径段
        for n in sub.nodes.values():
            if n.path == Path(rel).name:
                n.path = rel
            if n.id == f"file:{Path(rel).name}":
                n.id = f"file:{rel}"; n.qualname = rel
            if n.id == f"module:{Path(rel).name}":
                n.id = f"module:{rel}"; n.qualname = rel
            g.add_node(n)
        # 边端点 id 同步修正（file/module 节点）
        fix = {f"file:{Path(rel).name}": f"file:{rel}",
               f"module:{Path(rel).name}": f"module:{rel}"}
        for e in sub.edges:
            g.add_edge(fix.get(e.source, e.source), fix.get(e.target, e.target),
                       e.kind, e.line, e.confidence, e.confidence_score,
                       e.confidence_reason)
        reparsed.append(rel)
    g.files_scanned = len(new_manifest)
    report = {"added": diff["added"], "changed": diff["changed"],
              "removed": diff["removed"], "unchanged_count": len(diff["unchanged"]),
              "reparsed_files": reparsed, "kept_nodes": kept,
              "manifest": new_manifest,
              "note": "只重解析新增/变更文件；未变→变更的跨文件边可能需全量 build 重连。"}
    return g, report


def save_manifest(manifest, path):
    Path(path).write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                          encoding="utf-8")
    return str(path)


def load_manifest(path):
    p = Path(path)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))
