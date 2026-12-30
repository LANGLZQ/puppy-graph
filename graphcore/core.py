"""小狗知识图谱 core: codebase -> queryable knowledge graph. Stdlib only, self-written.

Python: ast parsing (file/module/class/function/method nodes;
contains/imports/calls/inherits edges, cross-file name resolution).
Other languages: regex extraction (JS/TS/Java/C/C++/Go/Rust).
Exports: JSON / GraphML / DOT (hand-written serializers).

Edge confidence (2026-12-27, after Graphify-style labelling):
EXTRACTED = read directly from source (AST nesting / import statement
as written); INFERRED = static name resolution that uniquely resolves
but is not scope/type checked; AMBIGUOUS = evidence cannot pick a
unique target (multiple same-name candidates), kept in the graph and
flagged for human review instead of pretending certainty; UNKNOWN =
no evidence recorded (legacy graph.json / programmatic add_edge).
Scores are discrete tiers, not probabilities. Review order is
UNKNOWN -> AMBIGUOUS -> INFERRED -> EXTRACTED (uncertain first).
"""
from __future__ import annotations
import ast, json, os, re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field, asdict
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape, quoteattr

VERSION = "1.2.0"
IGNORE_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist",
               "build", ".idea", ".vscode", "target", ".tox", ".mypy_cache"}
MAX_FILE_BYTES = 1_000_000
LANG_BY_EXT = {
    ".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".jsx": "JavaScript",
    ".java": "Java", ".c": "C", ".h": "C", ".cpp": "C++", ".cc": "C++",
    ".cxx": "C++", ".hpp": "C++", ".go": "Go", ".rs": "Rust",
}

@dataclass
class Node:
    id: str; name: str; kind: str
    path: str = ""; language: str = ""; line: int = 0; qualname: str = ""

CONFIDENCE_LEVELS = ("EXTRACTED", "INFERRED", "AMBIGUOUS", "UNKNOWN")
# 审查排序：越不确定越靠前（学 Graphify AMBIGUOUS 先审；UNKNOWN 无证据更靠前）
CONFIDENCE_REVIEW_ORDER = {"UNKNOWN": 0, "AMBIGUOUS": 1, "INFERRED": 2, "EXTRACTED": 3}
LEGACY_CONFIDENCE_REASON = ("旧 graph.json 无置信字段，原始证据未知，未按规则臆测补标；"
                            "重新 build 可生成置信标签")

@dataclass
class Edge:
    source: str; target: str; kind: str; line: int = 0
    confidence: str = "UNKNOWN"          # EXTRACTED/INFERRED/AMBIGUOUS/UNKNOWN
    confidence_score: float | None = None  # 离散档位 0-1，非概率；UNKNOWN 为 None
    confidence_reason: str = ""          # 证据口径（为何这一档）

class Graph:
    def __init__(self):
        self.nodes: dict[str, Node] = {}
        self.edges: list[Edge] = []
        self._edge_keys: set = set()
        self.files_scanned = 0
        self.files_skipped = 0

    def add_node(self, node: Node) -> Node:
        if node.id not in self.nodes:
            self.nodes[node.id] = node
        return self.nodes[node.id]

    def add_edge(self, source, target, kind, line=0, confidence="UNKNOWN",
                 confidence_score=None, confidence_reason=""):
        if source == target or source not in self.nodes or target not in self.nodes:
            return
        if confidence not in CONFIDENCE_LEVELS:
            confidence, confidence_score = "UNKNOWN", None
            confidence_reason = confidence_reason or "置信标签非法，按 UNKNOWN 处理"
        key = (source, target, kind)
        if key in self._edge_keys:
            # 同三元组去重、首条证据为准；仅 UNKNOWN 可被后来的真实证据补标
            if confidence != "UNKNOWN":
                for e in self.edges:
                    if (e.source, e.target, e.kind) == key and e.confidence == "UNKNOWN":
                        e.confidence = confidence
                        e.confidence_score = confidence_score
                        e.confidence_reason = confidence_reason
                        if not e.line:
                            e.line = line
                        break
            return
        self._edge_keys.add(key)
        self.edges.append(Edge(source, target, kind, line, confidence,
                               confidence_score, confidence_reason))

    # ---- queries ----
    def search(self, term: str):
        t = term.lower()
        hits = [n for n in self.nodes.values()
                if t in n.id.lower() or t in n.name.lower()
                or t in n.qualname.lower() or t in n.path.lower()]
        # exact name/qualname/id first, then the rest by id
        return sorted(hits, key=lambda n: (
            t not in (n.id.lower(), n.name.lower(), n.qualname.lower()), n.id))

    def resolve(self, term: str):
        hits = self.search(term)
        if not hits:
            raise KeyError(f"未找到节点: {term}")
        if len(hits) > 1:
            exact = [n for n in hits if term in (n.id, n.qualname, n.name)]
            if len(exact) == 1:
                return exact[0]
            if exact:
                hits = exact
            names = ", ".join(n.id for n in hits[:8])
            raise KeyError(f"节点不唯一 ({len(hits)} 个匹配): {names}")
        return hits[0]

    def neighbors(self, node_id: str, direction: str = "both"):
        out, inc = [], []
        for e in self.edges:
            if e.source == node_id:
                out.append((e, self.nodes[e.target]))
            if e.target == node_id:
                inc.append((e, self.nodes[e.source]))
        if direction == "out":
            return {"out": out, "in": []}
        if direction == "in":
            return {"out": [], "in": inc}
        return {"out": out, "in": inc}

    def shortest_path(self, a: str, b: str, directed: bool = False):
        """BFS. Returns list of (node, via_edge_or_None) or None."""
        start, goal = self.resolve(a).id, self.resolve(b).id
        if start == goal:
            return [(self.nodes[start], None)]
        adj = defaultdict(list)
        for e in self.edges:
            adj[e.source].append((e.target, e))
            if not directed:
                adj[e.target].append((e.source, e))
        prev = {start: (None, None)}
        q = deque([start])
        while q:
            cur = q.popleft()
            for nxt, e in adj[cur]:
                if nxt not in prev:
                    prev[nxt] = (cur, e)
                    if nxt == goal:
                        q.clear(); break
                    q.append(nxt)
        if goal not in prev:
            return None
        path, cur = [], goal
        while cur is not None:
            parent, e = prev[cur]
            path.append((self.nodes[cur], e))
            cur = parent
        return list(reversed(path))

    def degrees(self):
        indeg, outdeg = Counter(), Counter()
        for e in self.edges:
            outdeg[e.source] += 1; indeg[e.target] += 1
        return indeg, outdeg

    def hotspots(self, top: int = 10):
        indeg, outdeg = self.degrees()
        rows = [(self.nodes[i], indeg[i], outdeg[i], indeg[i] + outdeg[i])
                for i in self.nodes]
        return {
            "by_in": sorted(rows, key=lambda r: (-r[1], r[0].id))[:top],
            "by_out": sorted(rows, key=lambda r: (-r[2], r[0].id))[:top],
            "by_total": sorted(rows, key=lambda r: (-r[3], r[0].id))[:top],
        }

    def isolated(self):
        indeg, outdeg = self.degrees()
        return sorted((n for i, n in self.nodes.items()
                       if indeg[i] == 0 and outdeg[i] == 0), key=lambda n: n.id)

    def stats(self):
        return {
            "nodes": len(self.nodes), "edges": len(self.edges),
            "files_scanned": self.files_scanned, "files_skipped": self.files_skipped,
            "node_kinds": dict(Counter(n.kind for n in self.nodes.values())),
            "edge_kinds": dict(Counter(e.kind for e in self.edges)),
            "confidence": {lvl: sum(1 for e in self.edges if e.confidence == lvl)
                           for lvl in CONFIDENCE_LEVELS
                           if lvl != "UNKNOWN" or any(
                               e.confidence == "UNKNOWN" for e in self.edges)},
            "languages": dict(Counter(n.language for n in self.nodes.values() if n.language)),
            "isolated": len(self.isolated()),
        }

    def confidence_report(self, level=None, limit=None):
        """置信审查报告（只报告不改图）：UNKNOWN→AMBIGUOUS→INFERRED→
        EXTRACTED 排序，同档分数低者先；汇总三档（+UNKNOWN 若有）计数占比。"""
        if level is not None and level not in CONFIDENCE_LEVELS:
            raise ValueError(f"level 只能是 {'/'.join(CONFIDENCE_LEVELS)}")
        if limit is not None and (not isinstance(limit, int) or limit < 1):
            raise ValueError("limit 必须是正整数")
        total = len(self.edges)
        summary = {}
        for lvl in CONFIDENCE_LEVELS:
            n = sum(1 for e in self.edges if e.confidence == lvl)
            if lvl == "UNKNOWN" and not n:
                continue
            summary[lvl] = {"count": n,
                            "ratio": round(n / total, 4) if total else 0.0}
        rows = [e for e in self.edges if level is None or e.confidence == level]
        rows.sort(key=lambda e: (
            CONFIDENCE_REVIEW_ORDER.get(e.confidence, 0),
            -1.0 if e.confidence_score is None else e.confidence_score,
            e.kind, e.source, e.target))
        shown = rows[:limit] if limit is not None else rows
        return {"total_edges": total, "summary": summary,
                "level": level, "matched": len(rows), "shown": len(shown),
                "edges": [asdict(e) for e in shown],
                "note": "按 UNKNOWN→AMBIGUOUS→INFERRED→EXTRACTED 审查排序，"
                        "不确定的边先审；分数为离散档位非概率；只报告不改图。"}

    # ---- exports (hand-written) ----
    def to_dict(self):
        return {"schema_version": 1, "tool": "puppy-graph", "version": VERSION,
                "stats": self.stats(),
                "nodes": [asdict(n) for n in sorted(self.nodes.values(), key=lambda n: n.id)],
                "edges": [asdict(e) for e in self.edges]}

    @classmethod
    def from_dict(cls, data):
        g = cls()
        for n in data.get("nodes", []):
            g.add_node(Node(**{k: n.get(k, "" if k != "line" else 0)
                               for k in ("id", "name", "kind", "path", "language", "line", "qualname")}))
        for e in data.get("edges", []):
            conf = e.get("confidence")
            if conf in CONFIDENCE_LEVELS and conf != "UNKNOWN":
                score = e.get("confidence_score")
                if not isinstance(score, (int, float)) or not 0.0 <= score <= 1.0:
                    score = None
                reason = str(e.get("confidence_reason") or "")
            elif conf == "UNKNOWN":
                score = None
                reason = str(e.get("confidence_reason") or LEGACY_CONFIDENCE_REASON)
            else:  # 旧 graph.json 无置信字段：标 UNKNOWN 明示，不臆测补标、不崩
                conf, score, reason = "UNKNOWN", None, LEGACY_CONFIDENCE_REASON
            g.add_edge(e["source"], e["target"], e["kind"], e.get("line", 0),
                       conf, score, reason)
        g.files_scanned = data.get("stats", {}).get("files_scanned", 0)
        return g

    def export_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    def export_graphml(self) -> str:
        keys = [("name", "node", "string"), ("kind", "node", "string"),
                ("path", "node", "string"), ("language", "node", "string"),
                ("line", "node", "int"), ("qualname", "node", "string"),
                ("ekind", "edge", "string"), ("eline", "edge", "int"),
                ("econfidence", "edge", "string"),
                ("econfidence_score", "edge", "double"),
                ("econfidence_reason", "edge", "string")]
        out = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">']
        for kid, dom, typ in keys:
            out.append(f'  <key id={quoteattr(kid)} for={quoteattr(dom)} '
                       f'attr.name={quoteattr(kid)} attr.type={quoteattr(typ)}/>')
        out.append('  <graph id="puppy-graph" edgedefault="directed">')
        for n in sorted(self.nodes.values(), key=lambda x: x.id):
            out.append(f'    <node id={quoteattr(n.id)}>')
            for k in ("name", "kind", "path", "language", "qualname"):
                out.append(f'      <data key="{k}">{xml_escape(str(getattr(n, k)))}</data>')
            out.append(f'      <data key="line">{int(n.line)}</data>')
            out.append('    </node>')
        for i, e in enumerate(self.edges):
            out.append(f'    <edge id="e{i}" source={quoteattr(e.source)} target={quoteattr(e.target)}>')
            out.append(f'      <data key="ekind">{xml_escape(e.kind)}</data>')
            out.append(f'      <data key="eline">{int(e.line)}</data>')
            out.append(f'      <data key="econfidence">{xml_escape(e.confidence)}</data>')
            if e.confidence_score is not None:  # UNKNOWN 无分数则省略该 data
                out.append(f'      <data key="econfidence_score">{float(e.confidence_score)}</data>')
            out.append('      <data key="econfidence_reason">'
                       f'{xml_escape(e.confidence_reason)}</data>')
            out.append('    </edge>')
        out += ['  </graph>', '</graphml>', '']
        return "\n".join(out)

    def export_dot(self) -> str:
        def q(s):
            return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
        shapes = {"class": "box", "function": "ellipse", "method": "ellipse",
                  "file": "note", "module": "folder", "external": "diamond"}
        out = ["digraph puppy_graph {", '  rankdir="LR";', '  node [fontsize=10];']
        for n in sorted(self.nodes.values(), key=lambda x: x.id):
            label = n.qualname or n.name
            out.append(f'  {q(n.id)} [label={q(label)}, shape={shapes.get(n.kind, "ellipse")}];')
        for e in self.edges:
            score = "" if e.confidence_score is None else f" {e.confidence_score:.2f}"
            style = (', color="red", style="dashed"'
                     if e.confidence in ("AMBIGUOUS", "UNKNOWN") else "")
            out.append(f'  {q(e.source)} -> {q(e.target)} '
                       f'[label={q(e.kind + " [" + e.confidence + score + "]")}{style}];')
        out.append("}")
        return "\n".join(out) + "\n"

    def export(self, fmt: str) -> str:
        fmt = fmt.lower()
        if fmt == "json": return self.export_json()
        if fmt == "graphml": return self.export_graphml()
        if fmt == "dot": return self.export_dot()
        raise ValueError(f"不支持的格式: {fmt}（json/graphml/dot）")


# ---------------- building ----------------
def _module_name(rel: Path) -> str:
    parts = list(rel.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) or rel.stem

def _iter_files(root: Path):
    if root.is_file():
        yield root, root.name
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORE_DIRS and not d.startswith(".git"))
        for fn in sorted(filenames):
            p = Path(dirpath) / fn
            if p.suffix.lower() in LANG_BY_EXT:
                yield p, str(p.relative_to(root))

class _Builder:
    def __init__(self, root: Path):
        self.root, self.g = root, Graph()
        self.by_name = defaultdict(list)      # simple name -> node ids
        self.module_ids = {}                  # dotted name -> node id
        self.pending = []  # dict: src/name/kind/line/rel/soft/dotted/hint_module/origin
        self.import_bindings = defaultdict(dict)  # rel -> {bound name: from-module}

    def _register(self, node):
        self.g.add_node(node)
        self.by_name[node.name].append(node.id)
        return node

    def _file_node(self, rel, lang):
        fid = f"file:{rel}"
        self._register(Node(fid, Path(rel).name, "file", rel, lang, 0, rel))
        return fid

    def build(self):
        files = list(_iter_files(self.root))
        texts = {}
        for p, rel in files:
            try:
                if p.stat().st_size > MAX_FILE_BYTES:
                    self.g.files_skipped += 1; continue
                raw = p.read_bytes()
            except OSError:
                self.g.files_skipped += 1; continue
            if b"\x00" in raw[:8192]:
                self.g.files_skipped += 1; continue
            texts[rel] = raw.decode("utf-8", errors="replace")
            self.g.files_scanned += 1
        # pass 1: definitions (so cross-file resolution sees everything)
        for rel, text in texts.items():
            lang = LANG_BY_EXT[Path(rel).suffix.lower()]
            if lang == "Python":
                self._python_defs(rel, text)
            else:
                self._regex_defs(rel, text, lang)
        # pass 2: edges needing resolution
        for rel, text in texts.items():
            lang = LANG_BY_EXT[Path(rel).suffix.lower()]
            if lang == "Python":
                self._python_edges(rel, text)
            else:
                self._regex_edges(rel, text, lang)
        self._resolve_pending()
        return self.g

    # ----- Python -----
    def _python_defs(self, rel, text):
        fid = self._file_node(rel, "Python")
        mod = _module_name(Path(rel))
        mid = f"module:{mod}"
        self._register(Node(mid, mod.rsplit(".", 1)[-1], "module", rel, "Python", 0, mod))
        self.module_ids[mod] = mid
        self.g.add_edge(fid, mid, "contains", 0, "EXTRACTED", 1.0,
                        "文件与模块节点由扫描直接建立")
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return
        def walk(body, parent_id, prefix, in_class):
            for item in body:
                if isinstance(item, ast.ClassDef):
                    qual = f"{prefix}.{item.name}" if prefix else item.name
                    nid = f"class:{mod}:{qual}"
                    self._register(Node(nid, item.name, "class", rel, "Python", item.lineno, qual))
                    self.g.add_edge(parent_id, nid, "contains", item.lineno,
                                    "EXTRACTED", 1.0, "Python AST 源码直接读到类定义嵌套")
                    walk(item.body, nid, qual, True)
                elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qual = f"{prefix}.{item.name}" if prefix else item.name
                    kind = "method" if in_class else "function"
                    nid = f"{kind}:{mod}:{qual}"
                    self._register(Node(nid, item.name, kind, rel, "Python", item.lineno, qual))
                    self.g.add_edge(parent_id, nid, "contains", item.lineno,
                                    "EXTRACTED", 1.0, "Python AST 源码直接读到函数/方法定义嵌套")
                    walk(item.body, nid, qual, False)
        walk(tree.body, mid, "", False)

    def _python_edges(self, rel, text):
        mod = _module_name(Path(rel)); mid = f"module:{mod}"
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return
        pkg = mod.rsplit(".", 1)[0] if "." in mod else ""
        def external(name, line):
            nid = f"external:{name}"
            self._register(Node(nid, name.rsplit(".", 1)[-1], "external", "", "", line, name))
            # 口径：import 语句按原文直读=EXTRACTED；外部节点只是按名占位，
            # 未验证该模块真实存在/版本（不在扫描范围内）
            self.g.add_edge(mid, nid, "imports", line, "EXTRACTED", 1.0,
                            "Python AST import 语句源码直读；外部模块不在扫描范围内，"
                            "节点为按名占位，未验证其存在/版本")
        def import_target(dotted, line):
            # longest known-module prefix wins
            parts = dotted.split(".")
            for i in range(len(parts), 0, -1):
                cand = ".".join(parts[:i])
                if cand in self.module_ids:
                    if i == len(parts):
                        self.g.add_edge(mid, self.module_ids[cand], "imports", line,
                                        "EXTRACTED", 1.0,
                                        "Python AST import 语句源码直读且模块名与扫描到的模块完全一致")
                    else:
                        self.g.add_edge(mid, self.module_ids[cand], "imports", line,
                                        "INFERRED", 0.75,
                                        f"import {dotted} 仅最长前缀 {cand} 匹配到扫描模块，"
                                        "其余段未在扫描范围内验证")
                    return
            external(dotted, line)
        # scope stack: (node_id, qual_prefix)
        def visit(node, scope_id):
            for child in ast.iter_child_nodes(node):
                cur = scope_id
                if isinstance(child, ast.ClassDef):
                    qual = child.name
                    # find this class node by matching path+name+line
                    cur = self._find(rel, child.name, child.lineno) or scope_id
                    for base in child.bases:
                        name = _dotted(base)
                        if name:
                            self.pending.append({
                                "src": cur, "name": name.rsplit(".", 1)[-1],
                                "kind": "inherits", "line": child.lineno,
                                "rel": rel, "dotted": "." in name,
                                "origin": "python"})
                elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    cur = self._find(rel, child.name, child.lineno) or scope_id
                elif isinstance(child, ast.Import):
                    for a in child.names:
                        import_target(a.name, child.lineno)
                elif isinstance(child, ast.ImportFrom):
                    base = child.module or ""
                    if child.level:
                        up = pkg.split(".")[:len(pkg.split(".")) - child.level + 1] if pkg else []
                        base = ".".join([p for p in up if p] + ([base] if base else []))
                    if base:
                        import_target(base, child.lineno)
                    for a in child.names:
                        if a.name != "*":
                            if base:  # 供 calls/inherits 按导入绑定消歧
                                self.import_bindings[rel][a.asname or a.name] = base
                            self.pending.append({
                                "src": mid, "name": a.name, "kind": "imports",
                                "line": child.lineno, "rel": rel, "soft": True,
                                "hint_module": base, "origin": "python"})
                elif isinstance(child, ast.Call):
                    name = _dotted(child.func)
                    if name:
                        self.pending.append({
                            "src": scope_id, "name": name.rsplit(".", 1)[-1],
                            "kind": "calls", "line": child.lineno, "rel": rel,
                            "dotted": "." in name, "origin": "python"})
                visit(child, cur)
        visit(tree, mid)

    def _find(self, rel, name, line):
        for nid in self.by_name.get(name, []):
            n = self.g.nodes[nid]
            if n.path == rel and n.line == line:
                return nid
        return None

    def _cand_module(self, nid):
        n = self.g.nodes[nid]
        if n.kind == "module":
            return n.qualname
        parts = nid.split(":", 2)  # class|function|method:<module>:<qual>
        return parts[1] if len(parts) == 3 else ""

    def _resolve_pending(self):
        """按名解析 pending 边并按真实证据打置信标签（离散档位）。

        Python AST：同文件唯一=INFERRED 0.90（无作用域/遮蔽/接收者类型
        分析，不冒充 EXTRACTED）；跨文件唯一=INFERRED 0.75(calls)/
        0.80(inherits/imports)；属性调用/限定基类仅末段名解析再降一档；
        from-import 且符号唯一定义在所指模块=INFERRED 0.95；多候选被迫
        选一=AMBIGUOUS 0.20-0.25 且 reason 含候选数，待人工审。
        非 Python 正则抽取整体降一档（可能命中注释/字符串/宏）：
        同文件唯一 0.65、跨文件唯一 0.55、多候选 0.15-0.20。
        """
        for item in self.pending:
            src, name = item["src"], item["name"]
            kind, line, rel = item["kind"], item["line"], item["rel"]
            soft = item.get("soft", False)  # from-import: only link if defined locally
            dotted = item.get("dotted", False)
            hint = item.get("hint_module", "")
            regex = item.get("origin") == "regex"
            how = "正则抽取" if regex else "Python AST"
            cands = [i for i in self.by_name.get(name, [])
                     if self.g.nodes[i].kind in ("class", "function", "method", "module")]
            if not cands:
                if kind == "inherits" and not soft:
                    nid = f"external:{name}"
                    self._register(Node(nid, name, "external", "", "", line, name))
                    self.g.add_edge(
                        src, nid, kind, line, "INFERRED", 0.65 if regex else 0.85,
                        f"{how} 读到基类名 {name}，扫描范围内无定义，外部节点为按名占位"
                        + ("；限定名前缀已丢弃" if dotted else ""))
                continue
            same_file = [i for i in cands if self.g.nodes[i].path == rel]
            # calls/inherits 的名字若在本文件有 from-import 绑定且无同文件
            # 定义遮蔽，按绑定模块消歧（作用域顺序未完整建模，仍为推断）
            if not hint and kind in ("calls", "inherits") and not same_file:
                hint = self.import_bindings.get(rel, {}).get(name, "")
            # from-import 指定模块内有定义：最强名称证据（别名/再导出未建模）
            if hint:
                hint_cands = [i for i in cands
                              if self._cand_module(i) == hint
                              or self._cand_module(i).startswith(hint + ".")]
                if len(hint_cands) == 1:
                    self.g.add_edge(
                        src, hint_cands[0], kind, line, "INFERRED", 0.95,
                        f"本文件 from {hint} import {name} 绑定且该符号唯一定义在"
                        "所指模块；作用域/遮蔽/别名/再导出未完整建模故不标 EXTRACTED")
                    continue
                if len(hint_cands) > 1:
                    self.g.add_edge(
                        src, sorted(hint_cands)[0], kind, line, "AMBIGUOUS", 0.25,
                        f"from {hint} import {name} 在所指模块内有 {len(hint_cands)} 个"
                        f"同名候选（共 {len(cands)} 个），证据不能定唯一目标，"
                        "按字典序选第一个，待人工审")
                    continue
                # 指定模块内无定义却连到别处同名：可能是再导出，也可能连错
                self.g.add_edge(
                    src, sorted(cands)[0], kind, line, "AMBIGUOUS", 0.3,
                    f"from {hint} import {name} 在所指模块内未找到定义，按名连到"
                    f"其他文件同名候选（共 {len(cands)} 个），可能是再导出也可能连错，待人工审")
                continue
            extra = ("；属性调用仅按末段名解析、接收者类型未知" if dotted and kind == "calls"
                     else "；限定基类仅按末段名解析" if dotted else "")
            if len(same_file) > 1:
                self.g.add_edge(
                    src, same_file[0], kind, line, "AMBIGUOUS",
                    0.2 if regex else 0.25,
                    f"{how} 按名解析：同名候选共 {len(cands)} 个（同文件 {len(same_file)} 个），"
                    "证据不能定唯一目标，按注册序选第一个，待人工审" + extra)
            elif len(same_file) == 1:
                score = 0.65 if regex else (0.8 if dotted else 0.9)
                others = len(cands) - 1
                self.g.add_edge(
                    src, same_file[0], kind, line, "INFERRED", score,
                    f"{how} 按名解析：同文件唯一定义"
                    + (f"（另有 {others} 个跨文件同名，按同文件优先）" if others else "")
                    + "；无作用域/遮蔽分析故不标 EXTRACTED" + extra)
            elif len(cands) == 1:
                base = 0.55 if regex else (0.75 if kind == "calls" else 0.8)
                if dotted and not regex:
                    base -= 0.1
                self.g.add_edge(
                    src, cands[0], kind, line, "INFERRED", round(base, 2),
                    f"{how} 按名解析：跨文件唯一同名定义；未做作用域/类型/导入绑定"
                    "验证故为推断" + extra)
            else:
                self.g.add_edge(
                    src, sorted(cands)[0], kind, line, "AMBIGUOUS",
                    0.15 if regex else 0.2,
                    f"{how} 按名解析：同名候选共 {len(cands)} 个且无同文件定义，"
                    "证据不能定唯一目标，按字典序选第一个，待人工审" + extra)

    # ----- other languages (regex, best-effort) -----
    def _regex_defs(self, rel, text, lang):
        fid = self._file_node(rel, lang)
        mod = Path(rel).stem
        mid = f"module:{rel}"
        self._register(Node(mid, mod, "module", rel, lang, 0, rel))
        self.module_ids[rel] = mid
        self.g.add_edge(fid, mid, "contains", 0, "EXTRACTED", 1.0,
                        "文件与模块节点由扫描直接建立")
        for name, kind, line in _extract_defs(text, lang):
            nid = f"{kind}:{rel}:{name}"
            if nid not in self.g.nodes:
                self._register(Node(nid, name, kind, rel, lang, line, name))
                self.g.add_edge(mid, nid, "contains", line, "INFERRED", 0.8,
                                f"{lang} 正则抽取定义（非真 AST，可能命中注释/字符串/宏），"
                                "降一档")

    def _regex_edges(self, rel, text, lang):
        mid = f"module:{rel}"
        for imp, line in _extract_imports(text, lang):
            # link to scanned file(s) whose stem matches, else external
            stem = Path(imp.replace("::", "/")).stem
            hits = [cand_id for cand_rel, cand_id in self.module_ids.items()
                    if Path(cand_rel).stem == stem and cand_rel != rel]
            if len(hits) == 1:
                self.g.add_edge(mid, hits[0], "imports", line, "INFERRED", 0.65,
                                f"{lang} 正则抽取 import/include/use 且文件名 stem "
                                f"{stem} 唯一匹配扫描文件；非真 AST 降一档")
            elif len(hits) > 1:
                self.g.add_edge(mid, sorted(hits)[0], "imports", line,
                                "AMBIGUOUS", 0.25,
                                f"{lang} 正则抽取 import {imp}：stem {stem} 匹配 "
                                f"{len(hits)} 个扫描文件，证据不能定唯一目标，"
                                "按字典序选第一个，待人工审")
            else:
                nid = f"external:{imp}"
                self._register(Node(nid, imp, "external", "", lang, line, imp))
                self.g.add_edge(mid, nid, "imports", line, "INFERRED", 0.85,
                                f"{lang} 正则抽取 import/include/use 原文；外部节点为"
                                "按名占位，未验证存在/版本，非真 AST 降一档")
        for base, cls, line in _extract_inherits(text, lang):
            src = f"class:{rel}:{cls}"
            if src in self.g.nodes:
                self.pending.append({"src": src, "name": base, "kind": "inherits",
                                     "line": line, "rel": rel, "origin": "regex"})
        # calls: known defined names appearing as name( outside their own def line
        def_lines = {n.line for n in self.g.nodes.values() if n.path == rel}
        for i, ln in enumerate(text.splitlines(), 1):
            for m in re.finditer(r"\b([A-Za-z_]\w*)\s*\(", ln):
                name = m.group(1)
                if name in _KEYWORDS or i in def_lines and name in ln.split("(")[0]:
                    continue
                if name in self.by_name:
                    self.pending.append({"src": mid, "name": name, "kind": "calls",
                                         "line": i, "rel": rel, "origin": "regex"})

_KEYWORDS = {"if", "for", "while", "switch", "return", "sizeof", "catch", "new",
             "function", "func", "fn", "class", "print", "println", "printf"}

def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr); node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id); return ".".join(reversed(parts))
    return None

def _line_of(text, pos):
    return text.count("\n", 0, pos) + 1

def _extract_defs(text, lang):
    out = []
    pats = []
    if lang in ("JavaScript", "TypeScript"):
        pats = [(r"\bclass\s+([A-Za-z_$][\w$]*)", "class"),
                (r"\bfunction\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(", "function"),
                (r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>", "function"),
                (r"\binterface\s+([A-Za-z_$][\w$]*)", "class")]
    elif lang == "Java":
        pats = [(r"\b(?:class|interface|enum|record)\s+([A-Za-z_]\w*)", "class"),
                (r"(?:public|private|protected)\s+(?:static\s+)?[\w<>\[\]]+\s+([a-z]\w*)\s*\([^;{]*\)\s*(?:throws[\w,\s]+)?\{", "method")]
    elif lang in ("C", "C++"):
        pats = [(r"\b(?:class|struct)\s+([A-Za-z_]\w*)", "class"),
                (r"(?m)^[\w:\*&\s]+?\b([A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{", "function")]
    elif lang == "Go":
        pats = [(r"\bfunc\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\(", "function"),
                (r"\btype\s+([A-Za-z_]\w*)\s+(?:struct|interface)\b", "class")]
    elif lang == "Rust":
        pats = [(r"\bfn\s+([a-z_]\w*)\s*[<(]", "function"),
                (r"\b(?:struct|enum|trait)\s+([A-Za-z_]\w*)", "class")]
    for pat, kind in pats:
        for m in re.finditer(pat, text):
            if m.group(1) not in _KEYWORDS:
                out.append((m.group(1), kind, _line_of(text, m.start())))
    return out

def _extract_imports(text, lang):
    out = []
    if lang in ("JavaScript", "TypeScript"):
        pats = [r"""from\s+['"]([^'"]+)['"]""", r"""require\(\s*['"]([^'"]+)['"]\s*\)""",
                r"""import\s+['"]([^'"]+)['"]"""]
    elif lang == "Java":
        pats = [r"(?m)^\s*import\s+(?:static\s+)?([\w.]+)\s*;"]
    elif lang in ("C", "C++"):
        pats = [r'(?m)^\s*#include\s*[<"]([^>"]+)[>"]']
    elif lang == "Go":
        pats = [r'(?m)^\s*(?:import\s+)?(?:\w+\s+)?"([\w./-]+)"\s*$']
    elif lang == "Rust":
        pats = [r"(?m)^\s*use\s+([\w:]+)"]
    else:
        pats = []
    for pat in pats:
        for m in re.finditer(pat, text):
            out.append((m.group(1), _line_of(text, m.start())))
    return out

def _extract_inherits(text, lang):
    out = []
    if lang in ("JavaScript", "TypeScript", "Java"):
        for m in re.finditer(r"\bclass\s+([A-Za-z_$][\w$]*)\s+extends\s+([A-Za-z_$][\w$.]*)", text):
            out.append((m.group(2).rsplit(".", 1)[-1], m.group(1), _line_of(text, m.start())))
        for m in re.finditer(r"\bclass\s+([A-Za-z_]\w*)\s+implements\s+([A-Za-z_]\w*)", text):
            out.append((m.group(2), m.group(1), _line_of(text, m.start())))
    elif lang == "C++":
        for m in re.finditer(r"\bclass\s+([A-Za-z_]\w*)\s*:\s*(?:public|private|protected)?\s*([A-Za-z_:]\w*)", text):
            out.append((m.group(2).rsplit(":", 1)[-1], m.group(1), _line_of(text, m.start())))
    elif lang == "Rust":
        for m in re.finditer(r"\bimpl\s+([A-Za-z_]\w*)\s+for\s+([A-Za-z_]\w*)", text):
            out.append((m.group(1), m.group(2), _line_of(text, m.start())))
    return out

def build_graph(root) -> Graph:
    root = Path(root)
    if not root.exists():
        raise FileNotFoundError(f"路径不存在: {root}")
    return _Builder(root).build()

def load_graph(source) -> Graph:
    """Accept a directory (build it) or an exported graph JSON file."""
    p = Path(source)
    if p.is_file() and p.suffix.lower() == ".json":
        return Graph.from_dict(json.loads(p.read_text(encoding="utf-8")))
    return build_graph(p)
