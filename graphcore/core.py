"""小狗知识图谱 core: codebase -> queryable knowledge graph. Stdlib only, self-written.

Python: ast parsing (file/module/class/function/method nodes;
contains/imports/calls/inherits edges, cross-file name resolution).
Other languages: regex extraction (JS/TS/Java/C/C++/Go/Rust).
Exports: JSON / GraphML / DOT (hand-written serializers).
"""
from __future__ import annotations
import ast, json, os, re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field, asdict
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape, quoteattr

VERSION = "1.1.0"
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

@dataclass
class Edge:
    source: str; target: str; kind: str; line: int = 0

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

    def add_edge(self, source, target, kind, line=0):
        if source == target or source not in self.nodes or target not in self.nodes:
            return
        key = (source, target, kind)
        if key in self._edge_keys:
            return
        self._edge_keys.add(key)
        self.edges.append(Edge(source, target, kind, line))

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
            "languages": dict(Counter(n.language for n in self.nodes.values() if n.language)),
            "isolated": len(self.isolated()),
        }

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
            g.add_edge(e["source"], e["target"], e["kind"], e.get("line", 0))
        g.files_scanned = data.get("stats", {}).get("files_scanned", 0)
        return g

    def export_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    def export_graphml(self) -> str:
        keys = [("name", "node", "string"), ("kind", "node", "string"),
                ("path", "node", "string"), ("language", "node", "string"),
                ("line", "node", "int"), ("qualname", "node", "string"),
                ("ekind", "edge", "string"), ("eline", "edge", "int")]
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
            out.append(f'  {q(e.source)} -> {q(e.target)} [label={q(e.kind)}];')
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
        self.pending = []                     # (src_id, target_name, kind, line, src_path)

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
        self.g.add_edge(fid, mid, "contains")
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
                    self.g.add_edge(parent_id, nid, "contains", item.lineno)
                    walk(item.body, nid, qual, True)
                elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qual = f"{prefix}.{item.name}" if prefix else item.name
                    kind = "method" if in_class else "function"
                    nid = f"{kind}:{mod}:{qual}"
                    self._register(Node(nid, item.name, kind, rel, "Python", item.lineno, qual))
                    self.g.add_edge(parent_id, nid, "contains", item.lineno)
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
            self.g.add_edge(mid, nid, "imports", line)
        def import_target(dotted, line):
            # longest known-module prefix wins
            parts = dotted.split(".")
            for i in range(len(parts), 0, -1):
                cand = ".".join(parts[:i])
                if cand in self.module_ids:
                    self.g.add_edge(mid, self.module_ids[cand], "imports", line)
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
                            self.pending.append((cur, name.rsplit(".", 1)[-1], "inherits", child.lineno, rel))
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
                            self.pending.append((mid, a.name, "imports", child.lineno, rel, True))
                elif isinstance(child, ast.Call):
                    name = _dotted(child.func)
                    if name:
                        self.pending.append((scope_id, name.rsplit(".", 1)[-1], "calls", child.lineno, rel))
                visit(child, cur)
        visit(tree, mid)

    def _find(self, rel, name, line):
        for nid in self.by_name.get(name, []):
            n = self.g.nodes[nid]
            if n.path == rel and n.line == line:
                return nid
        return None

    def _resolve_pending(self):
        for item in self.pending:
            src, name, kind, line, rel = item[:5]
            soft = len(item) > 5  # from-import names: only link if defined locally
            cands = [i for i in self.by_name.get(name, [])
                     if self.g.nodes[i].kind in ("class", "function", "method", "module")]
            if not cands:
                if kind == "inherits" and not soft:
                    nid = f"external:{name}"
                    self._register(Node(nid, name, "external", "", "", line, name))
                    self.g.add_edge(src, nid, kind, line)
                continue
            same_file = [i for i in cands if self.g.nodes[i].path == rel]
            target = (same_file or sorted(cands))[0]
            self.g.add_edge(src, target, kind, line)

    # ----- other languages (regex, best-effort) -----
    def _regex_defs(self, rel, text, lang):
        fid = self._file_node(rel, lang)
        mod = Path(rel).stem
        mid = f"module:{rel}"
        self._register(Node(mid, mod, "module", rel, lang, 0, rel))
        self.module_ids[rel] = mid
        self.g.add_edge(fid, mid, "contains")
        for name, kind, line in _extract_defs(text, lang):
            nid = f"{kind}:{rel}:{name}"
            if nid not in self.g.nodes:
                self._register(Node(nid, name, kind, rel, lang, line, name))
                self.g.add_edge(mid, nid, "contains", line)

    def _regex_edges(self, rel, text, lang):
        mid = f"module:{rel}"
        for imp, line in _extract_imports(text, lang):
            # link to a scanned file whose stem/path matches, else external
            stem = Path(imp.replace("::", "/")).stem
            hit = None
            for cand_rel, cand_id in self.module_ids.items():
                if Path(cand_rel).stem == stem and cand_rel != rel:
                    hit = cand_id; break
            if hit:
                self.g.add_edge(mid, hit, "imports", line)
            else:
                nid = f"external:{imp}"
                self._register(Node(nid, imp, "external", "", lang, line, imp))
                self.g.add_edge(mid, nid, "imports", line)
        for base, cls, line in _extract_inherits(text, lang):
            src = f"class:{rel}:{cls}"
            if src in self.g.nodes:
                self.pending.append((src, base, "inherits", line, rel))
        # calls: known defined names appearing as name( outside their own def line
        def_lines = {n.line for n in self.g.nodes.values() if n.path == rel}
        for i, ln in enumerate(text.splitlines(), 1):
            for m in re.finditer(r"\b([A-Za-z_]\w*)\s*\(", ln):
                name = m.group(1)
                if name in _KEYWORDS or i in def_lines and name in ln.split("(")[0]:
                    continue
                if name in self.by_name:
                    self.pending.append((mid, name, "calls", i, rel))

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
