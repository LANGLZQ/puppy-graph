"""CLI: build/query/path/hotspots/export/stats/demo/isolated."""
from __future__ import annotations
import argparse, json, sys, tempfile
from pathlib import Path
from .core import VERSION, build_graph, load_graph
from . import analysis

def _fmt_node(n):
    loc = f"{n.path}:{n.line}" if n.path else "-"
    return f"[{n.kind}] {n.qualname or n.name}  ({n.id})  {loc} {n.language}".rstrip()

def _print_stats(g):
    s = g.stats()
    print(f"节点 {s['nodes']}  边 {s['edges']}  文件 {s['files_scanned']}"
          f"（跳过 {s['files_skipped']}）  孤立 {s['isolated']}")
    print("节点类型:", json.dumps(s["node_kinds"], ensure_ascii=False))
    print("边类型:  ", json.dumps(s["edge_kinds"], ensure_ascii=False))
    print("语言:    ", json.dumps(s["languages"], ensure_ascii=False))

def cmd_demo(_args):
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "app.py").write_text(
            "from util import helper\n\nclass Base:\n    def run(self):\n        return helper()\n\n"
            "class App(Base):\n    def start(self):\n        return self.run()\n\n"
            "def main():\n    return App().start()\n", encoding="utf-8")
        (root / "util.py").write_text(
            "def helper():\n    return 42\n", encoding="utf-8")
        (root / "web.js").write_text(
            "import { helper } from './util.js';\nclass Widget extends Base {}\n"
            "function render() { return helper(); }\n", encoding="utf-8")
        g = build_graph(root)
        print("== demo 样例代码库 =="); _print_stats(g)
        print("\n搜索 helper:"); [print(" ", _fmt_node(n)) for n in g.search("helper")]
        print("\n路径 main -> helper:")
        for node, edge in g.shortest_path("main", "helper") or []:
            print(f"  {'--' + edge.kind + '--> ' if edge else ''}{_fmt_node(node)}")
        print("\n热点 Top5（总度）:")
        for n, i, o, t in g.hotspots(5)["by_total"]:
            print(f"  {n.qualname or n.name}: 入{i} 出{o} 总{t}")
        for fmt in ("json", "graphml", "dot"):
            text = g.export(fmt)
            print(f"导出 {fmt}: {len(text)} 字符")
        json.loads(g.export_json())
        import xml.etree.ElementTree as ET; ET.fromstring(g.export_graphml())
        print("JSON/GraphML 解析校验通过")
    return 0

def main(argv=None):
    p = argparse.ArgumentParser(prog="puppy-graph", description="小狗知识图谱：代码库转可查询知识图谱")
    p.add_argument("--version", action="version", version=f"puppy-graph {VERSION}")
    sub = p.add_subparsers(dest="cmd")
    b = sub.add_parser("build", help="建图并打印统计，可选导出 JSON")
    b.add_argument("path"); b.add_argument("-o", "--out")
    q = sub.add_parser("query", help="搜索节点（--neighbors 显示入/出邻居）")
    q.add_argument("source"); q.add_argument("term"); q.add_argument("--neighbors", action="store_true")
    pa = sub.add_parser("path", help="两节点最短路径（BFS）")
    pa.add_argument("source"); pa.add_argument("a"); pa.add_argument("b")
    pa.add_argument("--directed", action="store_true", help="只沿边方向")
    h = sub.add_parser("hotspots", help="热点节点（入度/出度 Top）")
    h.add_argument("source"); h.add_argument("-n", type=int, default=10)
    e = sub.add_parser("export", help="导出 json/graphml/dot")
    e.add_argument("source"); e.add_argument("--format", required=True, choices=["json", "graphml", "dot"])
    e.add_argument("-o", "--out")
    s = sub.add_parser("stats", help="统计"); s.add_argument("source")
    iso = sub.add_parser("isolated", help="孤立节点"); iso.add_argument("source")
    sub.add_parser("demo", help="临时样例真跑一遍")
    cm = sub.add_parser("communities", help="社区发现（Louvain第一阶段）+模块度")
    cm.add_argument("source")
    kn = sub.add_parser("key-nodes", help="关键节点排序（PageRank+度）")
    kn.add_argument("source"); kn.add_argument("-n", type=int, default=10)
    ak = sub.add_parser("ask", help="自然语言式查询：关键词→子图（非语义检索）")
    ak.add_argument("source"); ak.add_argument("query")
    ak.add_argument("--hops", type=int, default=1)
    ak.add_argument("--format", choices=["text", "json", "graphml", "dot"], default="text")
    ak.add_argument("-o", "--out")
    up = sub.add_parser("update", help="增量更新：只重解析变更文件（需旧 graph.json+manifest）")
    up.add_argument("path"); up.add_argument("--graph", required=True, help="旧 graph.json")
    up.add_argument("--manifest", required=True, help="指纹清单 JSON（不存在则全量并生成）")
    up.add_argument("-o", "--out", help="新 graph.json 输出")
    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help(); return 0
    try:
        if args.cmd == "demo":
            return cmd_demo(args)
        if args.cmd == "build":
            g = build_graph(args.path); _print_stats(g)
            if args.out:
                Path(args.out).write_text(g.export_json(), encoding="utf-8")
                print(f"已写入 {args.out}")
            return 0
        if args.cmd == "update":
            import os
            if os.path.exists(args.graph) and os.path.exists(args.manifest):
                old = load_graph(args.graph)
                g, rep = analysis.incremental_update(
                    old, args.path, analysis.load_manifest(args.manifest))
            else:
                g = build_graph(args.path)
                rep = {"added": [], "changed": [], "removed": [],
                       "unchanged_count": 0, "reparsed_files": [],
                       "manifest": analysis.fingerprint(args.path),
                       "note": "无旧图/清单，已全量建图并生成清单。"}
            analysis.save_manifest(rep.pop("manifest"), args.manifest)
            print(json.dumps(rep, ensure_ascii=False, indent=2))
            _print_stats(g)
            if args.out:
                Path(args.out).write_text(g.export_json(), encoding="utf-8")
                print(f"已写入 {args.out}")
            return 0
        g = load_graph(args.source)
        if args.cmd == "communities":
            r = analysis.communities(g)
            print(f"社区 {len(r['communities'])} 个，模块度 Q={r['modularity']}（{r['method']}）")
            for c in r["communities"]:
                print(f"  社区{c['id']}: {c['size']} 节点 内边{c['internal_edges']} "
                      f"外边{c['external_edges']} 类型{c['kinds']} 核心:{', '.join(c['top_nodes'][:3])}")
        elif args.cmd == "key-nodes":
            for r in analysis.key_nodes(g, args.n):
                print(f"  PR={r['pagerank']:.4f} 入{r['in_degree']} 出{r['out_degree']} "
                      f"[{r['kind']}] {r['qualname'] or r['name']} ({r['id']}) {r['path']}")
        elif args.cmd == "ask":
            r = analysis.ask(g, args.query, hops=args.hops)
            if args.format in ("json", "graphml", "dot"):
                text = r["_subgraph"].export(args.format)
                if args.out:
                    Path(args.out).write_text(text, encoding="utf-8"); print(f"子图已写入 {args.out}")
                else:
                    sys.stdout.write(text)
            else:
                print(r["note"]); print("关键词:", " ".join(r["terms"]) or "（无）")
                for m in r["matched"]:
                    print(f"  命中[{m['score']}] [{m['kind']}] {m['name']} ({m['id']}) {m['path']}")
                print(f"子图: {len(r['nodes'])} 节点 {len(r['edges'])} 边")
                for e in r["edges"][:40]:
                    print(f"    {e['source']} --{e['kind']}--> {e['target']}")
                if args.out:
                    Path(args.out).write_text(r["_subgraph"].export_json(), encoding="utf-8")
                    print(f"子图 JSON 已写入 {args.out}")
        if args.cmd == "stats":
            _print_stats(g)
        elif args.cmd == "query":
            hits = g.search(args.term)
            if not hits:
                print("无匹配节点"); return 1
            for n in hits:
                print(_fmt_node(n))
                if args.neighbors:
                    nb = g.neighbors(n.id)
                    for e, t in nb["out"]:
                        print(f"    --{e.kind}--> {_fmt_node(t)}")
                    for e, t in nb["in"]:
                        print(f"    <--{e.kind}-- {_fmt_node(t)}")
        elif args.cmd == "path":
            path = g.shortest_path(args.a, args.b, directed=args.directed)
            if path is None:
                print("无路径"); return 1
            print(f"最短路径 {len(path) - 1} 跳:")
            for node, edge in path:
                print(f"  {'--' + edge.kind + '--> ' if edge else ''}{_fmt_node(node)}")
        elif args.cmd == "hotspots":
            hs = g.hotspots(args.n)
            for title, key in (("入度 Top", "by_in"), ("出度 Top", "by_out")):
                print(title)
                for n, i, o, t in hs[key]:
                    print(f"  {n.qualname or n.name} [{n.kind}] 入{i} 出{o} 总{t}")
        elif args.cmd == "isolated":
            nodes = g.isolated()
            print(f"孤立节点 {len(nodes)} 个")
            for n in nodes:
                print(" ", _fmt_node(n))
        elif args.cmd == "export":
            text = g.export(args.format)
            if args.out:
                Path(args.out).write_text(text, encoding="utf-8"); print(f"已写入 {args.out}")
            else:
                sys.stdout.write(text)
    except (FileNotFoundError, KeyError, ValueError) as exc:
        print(f"错误: {exc}", file=sys.stderr); return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
