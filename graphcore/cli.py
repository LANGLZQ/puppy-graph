"""CLI: build/query/path/hotspots/export/stats/demo/isolated."""
from __future__ import annotations
import argparse, json, sys, tempfile
from pathlib import Path
from .core import CONFIDENCE_LEVELS, VERSION, build_graph, load_graph
from . import analysis, arch, codeowners, health, history, knowledge, report

def _fmt_node(n):
    loc = f"{n.path}:{n.line}" if n.path else "-"
    return f"[{n.kind}] {n.qualname or n.name}  ({n.id})  {loc} {n.language}".rstrip()

def _print_stats(g):
    s = g.stats()
    print(f"节点 {s['nodes']}  边 {s['edges']}  文件 {s['files_scanned']}"
          f"（跳过 {s['files_skipped']}）  孤立 {s['isolated']}")
    print("节点类型:", json.dumps(s["node_kinds"], ensure_ascii=False))
    print("边类型:  ", json.dumps(s["edge_kinds"], ensure_ascii=False))
    total = max(1, s["edges"])
    print("边置信:  ", "  ".join(
        f"{lvl} {n} ({n / total:.1%})" for lvl, n in s["confidence"].items()))
    print("语言:    ", json.dumps(s["languages"], ensure_ascii=False))

def _positive_int(text):
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"必须是正整数: {text}")
    if value < 1:
        raise argparse.ArgumentTypeError(f"必须是正整数: {text}")
    return value

def _nonnegative_int(text):
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"必须是非负整数: {text}")
    if value < 0:
        raise argparse.ArgumentTypeError(f"必须是非负整数: {text}")
    return value

def _island_threshold(text):
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"必须是 0-1 之间的小数（如 0.8）: {text}")
    if not 0 < value <= 1:
        raise argparse.ArgumentTypeError(
            f"必须在 (0, 1] 之间（如 0.8 表示 80%）: {text}")
    return value

def _degree(text):
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"必须是 0-100 的数: {text}")
    if not 0 <= value <= 100:
        raise argparse.ArgumentTypeError(f"必须在 0-100 之间: {text}")
    return value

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
            tag = f"--{edge.kind} [{edge.confidence}]--> " if edge else ""
            print(f"  {tag}{_fmt_node(node)}")
        print("\n热点 Top5（总度）:")
        for n, i, o, t in g.hotspots(5)["by_total"]:
            print(f"  {n.qualname or n.name}: 入{i} 出{o} 总{t}")
        for fmt in ("json", "graphml", "dot"):
            text = g.export(fmt)
            print(f"导出 {fmt}: {len(text)} 字符")
        print(f"导出 mermaid: {len(report.export_mermaid(g))} 字符")
        print(f"导出 html: {len(report.export_html(g))} 字符（自包含零外链）")
        hs = report.health_score(g)
        print(f"健康分 {hs['score']}（{hs['grade']}）耦合组 {len(arch.coupling(g)['groups'])}")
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
    e = sub.add_parser("export", help="导出 json/graphml/dot/mermaid/html/markdown")
    e.add_argument("source"); e.add_argument("--format", required=True, choices=["json", "graphml", "dot", "mermaid", "html", "markdown"])
    e.add_argument("-o", "--out")
    s = sub.add_parser("stats", help="统计"); s.add_argument("source")
    iso = sub.add_parser("isolated", help="孤立节点"); iso.add_argument("source")
    cf = sub.add_parser("confidence",
                        help="边置信审查：UNKNOWN→AMBIGUOUS→INFERRED→EXTRACTED 排序，只报告不改图")
    cf.add_argument("source")
    cf.add_argument("--level", choices=list(CONFIDENCE_LEVELS),
                    help="只看某一档")
    cf.add_argument("--limit", type=_positive_int, default=100,
                    help="最多列出条数（默认 100，正整数）")
    cf.add_argument("--json", action="store_true")
    hs = sub.add_parser("history",
                        help="git 历史行为分析：hotspot/时序耦合/隐藏耦合，只报告不改仓库")
    hs.add_argument("directory", help="代码目录（git 仓库；--git-log 时可为不可读路径）")
    hs.add_argument("--git-log", help="读保存的 git log 文本（格式见 README），不跑 git")
    hs.add_argument("--max-files", type=_positive_int, default=30,
                    help="mega-commit 上限：触及文件数超过则排除（默认 30）")
    hs.add_argument("--min-shared", type=_positive_int, default=3,
                    help="耦合对最少共变次数 support（默认 3）")
    hs.add_argument("--min-degree", type=_degree, default=30,
                    help="耦合对最低 degree 0-100（默认 30）")
    hs.add_argument("--limit", type=_positive_int, default=20,
                    help="hotspot/耦合各最多列出条数（默认 20，正整数）")
    hs.add_argument("--json", action="store_true")
    kw = sub.add_parser("knowledge",
                        help="知识/所有权分析：作者分布/knowledge island/"
                             "former 风险/island×hotspot，只报告不改仓库")
    kw.add_argument("directory", help="代码目录（git 仓库；--git-log 时可为不可读路径）")
    kw.add_argument("--git-log", help="读保存的 git log 文本（格式见 README），不跑 git")
    kw.add_argument("--island-threshold", type=_island_threshold, default=0.8,
                    help="主作者占比达到此值标 knowledge island（0-1，默认 0.8）")
    kw.add_argument("--active-days", type=_nonnegative_int, default=180,
                    help="基准日（日志最新提交日）往前 N 天内有提交为 active（默认 180）")
    kw.add_argument("--max-files", type=_positive_int, default=30,
                    help="mega-commit 上限：触及文件数超过则排除（默认 30，同 history）")
    kw.add_argument("--limit", type=_positive_int, default=20,
                    help="各清单最多列出条数（默认 20，正整数）")
    kw.add_argument("--json", action="store_true")
    co = sub.add_parser("codeowners",
                        help="CODEOWNERS 所有权覆盖：每文件 owners/覆盖率/"
                             "dead 与被遮蔽规则，可与 knowledge 交叉，"
                             "只报告不改仓库")
    co.add_argument("directory", help="仓库目录（自动发现 .github/CODEOWNERS"
                                      " > CODEOWNERS > docs/CODEOWNERS）")
    co.add_argument("--codeowners", help="指定 CODEOWNERS 文件（不自动发现）")
    co.add_argument("--git-log", help="读保存的 git log 文本（格式见 README）："
                                      "文件清单取已分析提交触及文件，并与 "
                                      "knowledge 主作者交叉查 owner-mismatch")
    co.add_argument("--limit", type=_positive_int, default=20,
                    help="各清单最多列出条数（默认 20，正整数）")
    co.add_argument("--json", action="store_true")
    sub.add_parser("demo", help="临时样例真跑一遍")
    cm = sub.add_parser("communities", help="社区发现（Louvain第一阶段）+模块度")
    cm.add_argument("source")
    kn = sub.add_parser("key-nodes", help="关键节点排序（PageRank+度）")
    kn.add_argument("source"); kn.add_argument("-n", type=int, default=10)
    ak = sub.add_parser("ask", help="自然语言式查询：关键词→子图（非语义检索）")
    ak.add_argument("source"); ak.add_argument("query")
    ak.add_argument("--hops", type=int, default=1)
    ak.add_argument("--format", choices=["text", "json", "graphml", "dot", "mermaid"], default="text")
    ak.add_argument("-o", "--out")
    up = sub.add_parser("update", help="增量更新：只重解析变更文件（需旧 graph.json+manifest）")
    up.add_argument("path"); up.add_argument("--graph", required=True, help="旧 graph.json")
    up.add_argument("--manifest", required=True, help="指纹清单 JSON（不存在则全量并生成）")
    up.add_argument("-o", "--out", help="新 graph.json 输出")
    cy = sub.add_parser("cycles", help="循环依赖报告（SCC，calls/imports/inherits）")
    cy.add_argument("source"); cy.add_argument("--json", action="store_true")
    im = sub.add_parser("impact", help="影响面：谁传递依赖该节点（blast radius）")
    im.add_argument("source"); im.add_argument("term")
    im.add_argument("--depth", type=int, default=3, help="展开深度，0=不限")
    im.add_argument("--dependencies", action="store_true", help="改为查它依赖谁")
    im.add_argument("--json", action="store_true")
    br = sub.add_parser("bridges", help="桥节点排序（betweenness 中心性）")
    br.add_argument("source"); br.add_argument("-n", type=int, default=10)
    br.add_argument("--json", action="store_true")
    dc = sub.add_parser("dead", help="疑似死代码/孤儿模块候选（带置信度）")
    dc.add_argument("source"); dc.add_argument("--json", action="store_true")
    rp = sub.add_parser("report", help="架构报告（markdown/html，含健康分）")
    rp.add_argument("source"); rp.add_argument("--format", choices=["markdown", "html"], default="markdown")
    rp.add_argument("-o", "--out")
    cp = sub.add_parser("coupling", help="模块耦合指标 Ca/Ce/不稳定度（按目录）")
    cp.add_argument("source"); cp.add_argument("-n", type=int, default=30)
    cp.add_argument("--json", action="store_true")
    dm = sub.add_parser("dsm", help="依赖结构矩阵 DSM（行依赖列）")
    dm.add_argument("source"); dm.add_argument("-n", type=int, default=20)
    dm.add_argument("--json", action="store_true")
    ck = sub.add_parser("check", help="架构规则门禁（违规退出码1，可进CI）")
    ck.add_argument("source"); ck.add_argument("--rules", help="规则 JSON 文件")
    ck.add_argument("--forbid", action="append", default=[], help="'from_regex->to_regex'，可重复")
    ck.add_argument("--layers", help="分层正则从上到下逗号分隔，下层不得依赖上层")
    ck.add_argument("--json", action="store_true")
    df = sub.add_parser("diff", help="两张图快照 diff（架构漂移）")
    df.add_argument("old"); df.add_argument("new")
    df.add_argument("--json", action="store_true")
    df.add_argument("--fail-on-new-cycles", action="store_true", help="新增循环时退出码1")
    ti = sub.add_parser("test-impact", help="变更文件→受影响测试选择")
    ti.add_argument("source"); ti.add_argument("changed", nargs="+", help="变更文件路径（相对项目根）")
    ti.add_argument("--json", action="store_true")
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
        if args.cmd == "diff":
            r = arch.diff_graphs(load_graph(args.old), load_graph(args.new))
            if args.json:
                print(json.dumps(r, ensure_ascii=False, indent=2))
            else:
                sm = r["summary"]
                print(f"节点 {sm['nodes'][0]}->{sm['nodes'][1]} 边 {sm['edges'][0]}->{sm['edges'][1]} "
                      f"循环 {sm['cycles'][0]}->{sm['cycles'][1]}")
                print(f"新增节点{sm['added_nodes']} 删除{sm['removed_nodes']} 变更{sm['changed_nodes']} "
                      f"新增边{sm['added_edges']} 删除边{sm['removed_edges']}")
                for nid in r["added_nodes"][:30]: print(f"  + {nid}")
                for nid in r["removed_nodes"][:30]: print(f"  - {nid}")
                print(r["note"])
            return 1 if (args.fail_on_new_cycles and r["summary"]["new_cycles"]) else 0
        if args.cmd == "history":
            r = history.analyze_history(
                args.directory, git_log=args.git_log,
                max_files=args.max_files, min_shared=args.min_shared,
                min_degree=args.min_degree, limit=args.limit)
            if args.json:
                print(json.dumps(r, ensure_ascii=False, indent=2))
            else:
                sys.stdout.write(history.render_text(r))
            return 0
        if args.cmd == "knowledge":
            r = knowledge.analyze_knowledge(
                args.directory, git_log=args.git_log,
                island_threshold=args.island_threshold,
                active_days=args.active_days, limit=args.limit,
                max_files=args.max_files)
            if args.json:
                print(json.dumps(r, ensure_ascii=False, indent=2))
            else:
                sys.stdout.write(knowledge.render_text(r))
            return 0
        if args.cmd == "codeowners":
            r = codeowners.analyze_codeowners(
                args.directory, codeowners_file=args.codeowners,
                git_log=args.git_log, limit=args.limit)
            if args.json:
                print(json.dumps(r, ensure_ascii=False, indent=2))
            else:
                sys.stdout.write(codeowners.render_text(r))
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
            if args.format in ("json", "graphml", "dot", "mermaid"):
                text = (report.export_mermaid(r["_subgraph"])
                        if args.format == "mermaid"
                        else r["_subgraph"].export(args.format))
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
        if args.cmd == "cycles":
            r = health.cycles(g)
            if args.json:
                print(json.dumps(r, ensure_ascii=False, indent=2))
            else:
                print(f"循环依赖 {r['count']} 组（{r['note']}）")
                for c in r["cycles"]:
                    print(f"  环 {c['size']} 节点 边{c['edge_kinds']} 文件:{', '.join(c['files'])}")
                    print(f"    示例: {' -> '.join(c['example'])}")
        elif args.cmd == "impact":
            r = health.impact(g, args.term, max_depth=args.depth,
                              direction="dependencies" if args.dependencies else "dependents")
            if args.json:
                print(json.dumps(r, ensure_ascii=False, indent=2))
            else:
                print(f"影响面 {r['root']['id']} 方向={r['direction']} 共 {r['total']} 节点 "
                      f"最深 {r['deepest']} 层 风险={r['risk']}（{r['note']}）")
                for d, rows in r["by_depth"].items():
                    print(f"  深度{d}: " + ", ".join(
                        f"{x['qualname'] or x['name']}({x['via_kind']})" for x in rows))
                print("  受影响文件:", ", ".join(r["affected_files"]) or "（无）")
        elif args.cmd == "bridges":
            rows = health.bridges(g, args.n)
            if args.json:
                print(json.dumps(rows, ensure_ascii=False, indent=2))
            else:
                print("桥节点 Top（betweenness，依赖边）:")
                for r in rows:
                    print(f"  B={r['betweenness']:.4f} 入{r['in_degree']} 出{r['out_degree']} "
                          f"[{r['kind']}] {r['qualname'] or r['name']} ({r['id']}) {r['path']}")
        elif args.cmd == "dead":
            r = health.dead_code(g)
            if args.json:
                print(json.dumps(r, ensure_ascii=False, indent=2))
            else:
                print(f"疑似死代码候选 {r['count']} 个（{r['note']}）")
                for x in r["symbols"]:
                    print(f"  [{x['confidence']}%] [{x['kind']}] {x['qualname'] or x['name']} "
                          f"{x['path']}:{x['line']} {x['reason']}")
                for x in r["orphan_modules"]:
                    print(f"  [{x['confidence']}%] [module] {x['qualname'] or x['name']} "
                          f"{x['path']} {x['reason']}")
        elif args.cmd == "report":
            text = (report.export_html(g) if args.format == "html"
                    else report.markdown_report(g))
            if args.out:
                Path(args.out).write_text(text, encoding="utf-8"); print(f"已写入 {args.out}")
            else:
                sys.stdout.write(text)
        elif args.cmd == "coupling":
            r = arch.coupling(g)
            if args.json:
                print(json.dumps(r, ensure_ascii=False, indent=2))
            else:
                print(f"{'模块':<28} {'节点':>5} {'Ca':>4} {'Ce':>4} {'I':>6} {'抽象代理':>8} 区域")
                for row in r["groups"][:args.n]:
                    print(f"{row['group']:<28} {row['nodes']:>5} {row['ca']:>4} {row['ce']:>4} "
                          f"{row['instability']:>6} {row['abstractness_proxy']:>8} {row['zone']}")
                print(r["note"])
        elif args.cmd == "dsm":
            r = arch.dsm(g, max_groups=args.n)
            if args.json:
                print(json.dumps(r, ensure_ascii=False, indent=2))
            else:
                names = r["groups"]
                print("DSM（行依赖列）:", " | ".join(f"{i}:{n}" for i, n in enumerate(names)))
                for i, row in enumerate(r["matrix"]):
                    print(f"{i:>3} {names[i]:<24} " + " ".join(
                        "." if i == j else (str(v) if v else ".") for j, v in enumerate(row)))
                print(f"反馈边 {r['feedback_edges']} 双向依赖对 {r['mutual_pairs']}")
                print(r["note"])
        elif args.cmd == "check":
            rules = (json.loads(Path(args.rules).read_text(encoding="utf-8"))
                     if args.rules else None)
            layers = ([x.strip() for x in args.layers.split(",") if x.strip()]
                      if args.layers else None)
            r = arch.check_rules(g, rules=rules, forbid=args.forbid, layers=layers)
            if args.json:
                print(json.dumps(r, ensure_ascii=False, indent=2))
            else:
                print(f"架构规则违规 {r['count']} 条（{r['note']}）")
                for v in r["violations"]:
                    print(f"  [{v['kind']}] {v['rule']}: {v['source']} --{v['edge_kind']}--> "
                          f"{v['target']} ({v['path']}:{v['line']})")
            return 0 if r["ok"] else 1
        elif args.cmd == "test-impact":
            r = arch.affected_tests(g, args.changed)
            if args.json:
                print(json.dumps(r, ensure_ascii=False, indent=2))
            else:
                print(f"受影响测试 {r['test_count']} / 全部测试文件 {r['all_test_files']}"
                      f"（{r['reason']}；受影响节点 {r['affected_nodes']}）")
                for t in r["tests"]:
                    print(f"  {t}")
                if r["unmatched"]:
                    print("图里找不到的变更文件（人工确认）:", ", ".join(r["unmatched"]))
                print(r["note"])
        elif args.cmd == "confidence":
            r = g.confidence_report(level=args.level, limit=args.limit)
            if args.json:
                print(json.dumps(r, ensure_ascii=False, indent=2))
            else:
                print(f"边置信分布（共 {r['total_edges']} 边）: " + "  ".join(
                    f"{lvl} {v['count']} ({v['ratio']:.1%})"
                    for lvl, v in r["summary"].items()))
                scope = f" [{args.level}]" if args.level else ""
                print(f"审查清单{scope}（UNKNOWN→AMBIGUOUS→INFERRED→EXTRACTED，"
                      f"显示 {r['shown']}/{r['matched']}）:")
                for e in r["edges"]:
                    score = ("-" if e["confidence_score"] is None
                             else f"{e['confidence_score']:.2f}")
                    loc = f":{e['line']}" if e["line"] else ""
                    print(f"  [{e['confidence']} {score}] {e['source']} "
                          f"--{e['kind']}--> {e['target']}{loc}")
                    if e["confidence_reason"]:
                        print(f"      {e['confidence_reason']}")
                print(r["note"])
        elif args.cmd == "stats":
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
                        print(f"    --{e.kind} [{e.confidence}]--> {_fmt_node(t)}")
                    for e, t in nb["in"]:
                        print(f"    <--{e.kind} [{e.confidence}]-- {_fmt_node(t)}")
        elif args.cmd == "path":
            path = g.shortest_path(args.a, args.b, directed=args.directed)
            if path is None:
                print("无路径"); return 1
            print(f"最短路径 {len(path) - 1} 跳:")
            for node, edge in path:
                tag = f"--{edge.kind} [{edge.confidence}]--> " if edge else ""
                print(f"  {tag}{_fmt_node(node)}")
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
            text = (report.export_mermaid(g) if args.format == "mermaid"
                    else report.export_html(g) if args.format == "html"
                    else report.markdown_report(g) if args.format == "markdown"
                    else g.export(args.format))
            if args.out:
                Path(args.out).write_text(text, encoding="utf-8"); print(f"已写入 {args.out}")
            else:
                sys.stdout.write(text)
    except (FileNotFoundError, KeyError, ValueError) as exc:
        print(f"错误: {exc}", file=sys.stderr); return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
