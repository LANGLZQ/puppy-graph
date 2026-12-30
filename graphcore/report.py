"""报告导出（v1.2 新增，独立模块）：Mermaid / 自包含 HTML /
Markdown 架构报告（含透明公式的健康分）。

学 codeatlas-viz（0-100 健康分 + 单文件 HTML + Mermaid/Markdown 导出）、
Graphify/ReadMenator/CGraph/codegraph-tool（graph.html 交互页 +
GRAPH_REPORT.md：god nodes/社区/循环）、repo2diagram（Mermaid 进
README、blast radius）、codeknow（debt 健康分分项 + 建议）的公开
功能概念，全部自写、纯标准库，未复制任何项目源码/前端资产。

诚实标注：HTML 为自包含单文件（内联 CSS/JS/SVG，零外链、离线可开），
布局是确定性环形（按度排序），不是力导向；节点过多时截断并明示。
健康分是启发式公式（分项与权重全公开），不是权威评级。
"""
from __future__ import annotations

import html as _html
import json
import math
from collections import Counter

from . import arch, health
from .core import VERSION


def _esc_mermaid(text):
    # 先转 # 本身，再生成 #quot; 等实体，避免实体里的 # 被二次转义
    return (str(text).replace("#", "#35;").replace('"', "#quot;")
            .replace("<", "#lt;").replace(">", "#gt;")
            .replace("\n", " ").replace("|", "¦"))


def _top_nodes(graph, max_nodes, kinds=None):
    indeg, outdeg = graph.degrees()
    nodes = [n for n in graph.nodes.values()
             if kinds is None or n.kind in kinds]
    nodes.sort(key=lambda n: (-(indeg[n.id] + outdeg[n.id]), n.id))
    return nodes[:max(1, int(max_nodes))], len(nodes)


# ---------------- Mermaid ----------------
def export_mermaid(graph, max_nodes=60, direction="LR"):
    """Mermaid flowchart：安全 id（n0/n1…）+ 引号标签 + 实体转义，
    可直接贴进 GitHub README。超限按总度截断并以 %% 注释明示。"""
    if direction not in ("LR", "TD", "RL", "BT"):
        raise ValueError("direction 只能是 LR/TD/RL/BT")
    nodes, total = _top_nodes(graph, max_nodes)
    ids = {n.id: f"n{i}" for i, n in enumerate(nodes)}
    lines = [f"flowchart {direction}"]
    if total > len(nodes):
        lines.append(f"    %% truncated: showing top {len(nodes)} of "
                     f"{total} nodes by degree")
    for n in nodes:
        label = _esc_mermaid(f"{n.qualname or n.name} [{n.kind}]")
        lines.append(f'    {ids[n.id]}["{label}"]')
    seen = set()
    for e in graph.edges:
        if e.source in ids and e.target in ids:
            key = (e.source, e.target, e.kind)
            if key in seen:
                continue
            seen.add(key)
            score = "" if e.confidence_score is None else f" {e.confidence_score:.2f}"
            arrow = "-.->" if e.confidence in ("AMBIGUOUS", "UNKNOWN") else "-->"
            label = _esc_mermaid(f"{e.kind} [{e.confidence}{score}]")
            lines.append(f"    {ids[e.source]} {arrow}|{label}| "
                         f"{ids[e.target]}")
    return "\n".join(lines) + "\n"


# ---------------- 健康分（透明公式） ----------------
def health_score(graph):
    """0-100 启发式健康分，分项扣分全公开（学 codeatlas/codeknow）。

    扣分：循环组数（每组 8，上限 32）、疑似死代码占比（上限 20）、
    孤立节点占比（上限 15）、god node 集中度=最高总度/边数（上限 20）、
    双向依赖模块对（每对 4，上限 13）。静态图下限，分数仅供趋势对比。
    """
    stats = graph.stats()
    n_nodes = max(1, stats["nodes"])
    cycles_n = health.cycles(graph)["count"]
    dead_n = health.dead_code(graph)["count"]
    indeg, outdeg = graph.degrees()
    top_degree = max((indeg[i] + outdeg[i] for i in graph.nodes), default=0)
    god_ratio = top_degree / max(1, stats["edges"])
    mutual = len(arch.dsm(graph)["mutual_pairs"])
    parts = {
        "cycles": {"count": cycles_n,
                   "penalty": round(min(32.0, cycles_n * 8.0), 2)},
        "dead_code_ratio": {"count": dead_n,
                            "ratio": round(dead_n / n_nodes, 4),
                            "penalty": round(min(20.0, dead_n / n_nodes * 100), 2)},
        "isolated_ratio": {"count": stats["isolated"],
                           "ratio": round(stats["isolated"] / n_nodes, 4),
                           "penalty": round(min(15.0, stats["isolated"] / n_nodes * 60), 2)},
        "god_node_concentration": {"top_degree": top_degree,
                                   "ratio": round(god_ratio, 4),
                                   "penalty": round(min(20.0, god_ratio * 40), 2)},
        "mutual_module_pairs": {"count": mutual,
                                "penalty": round(min(13.0, mutual * 4.0), 2)},
    }
    score = max(0.0, 100.0 - sum(p["penalty"] for p in parts.values()))
    grade = ("A" if score >= 90 else "B" if score >= 75 else
             "C" if score >= 60 else "D" if score >= 40 else "E")
    return {"score": round(score, 1), "grade": grade, "breakdown": parts,
            "note": "启发式公式（分项权重见 breakdown），基于静态图，"
                    "适合看趋势/对比，不当权威评级。"}


# ---------------- Markdown 报告 ----------------
def markdown_report(graph, title="小狗知识图谱架构报告"):
    s = graph.stats()
    hs = health_score(graph)
    cyc = health.cycles(graph)
    dead = health.dead_code(graph)
    coup = arch.coupling(graph)["groups"]
    hot = graph.hotspots(10)["by_total"]
    lines = [f"# {title}", "",
             f"> puppy-graph v{VERSION} 本地生成（代码不上传）；"
             "静态分析，动态调用/反射不在图里。", "",
             "## 概览", "",
             f"- 节点 {s['nodes']} · 边 {s['edges']} · 文件 {s['files_scanned']}"
             f"（跳过 {s['files_skipped']}）· 孤立 {s['isolated']}",
             f"- 节点类型: {json.dumps(s['node_kinds'], ensure_ascii=False)}",
             f"- 边类型: {json.dumps(s['edge_kinds'], ensure_ascii=False)}",
             f"- 边置信分布: {json.dumps(s['confidence'], ensure_ascii=False)}"
             "（EXTRACTED 源码直读 / INFERRED 唯一名解析推断 / "
             "AMBIGUOUS 多候选待人工审）",
             f"- 语言: {json.dumps(s['languages'], ensure_ascii=False)}", "",
             f"## 健康分 {hs['score']} / 100（{hs['grade']}）", "",
             "| 分项 | 数值 | 扣分 |", "|---|---|---|"]
    for name, p in hs["breakdown"].items():
        val = p.get("count", p.get("ratio", ""))
        lines.append(f"| {name} | {val} | -{p['penalty']} |")
    lines += ["", f"_{hs['note']}_", "", "## 热点节点（总度 Top10）", "",
              "| 节点 | 类型 | 入 | 出 | 路径 |", "|---|---|---|---|---|"]
    for n, i, o, _t in hot:
        lines.append(f"| {n.qualname or n.name} | {n.kind} | {i} | {o} | {n.path} |")
    lines += ["", f"## 循环依赖（{cyc['count']} 组）", ""]
    if cyc["cycles"]:
        for c in cyc["cycles"][:20]:
            lines.append(f"- {c['size']} 节点，文件: {', '.join(c['files'])}；"
                         f"示例: {' -> '.join(c['example'])}")
    else:
        lines.append("- 无（静态依赖边内）")
    lines += ["", f"## 疑似死代码候选（{dead['count']} 个，删前人工确认）", ""]
    for x in (dead["symbols"] + dead["orphan_modules"])[:20]:
        lines.append(f"- [{x['confidence']}%] {x['qualname'] or x['name']} "
                     f"{x['path']}:{x['line']}")
    if not dead["count"]:
        lines.append("- 无")
    lines += ["", "## 模块耦合（按目录，Ca=被依赖 Ce=依赖 I=不稳定度）", "",
              "| 模块 | 节点 | Ca | Ce | I | 抽象代理 | 区域 |",
              "|---|---|---|---|---|---|---|"]
    for r in coup[:30]:
        lines.append(f"| {r['group']} | {r['nodes']} | {r['ca']} | {r['ce']} "
                     f"| {r['instability']} | {r['abstractness_proxy']} "
                     f"| {r['zone']} |")
    conf = graph.confidence_report(level="AMBIGUOUS", limit=20)
    lines += ["", f"## 待人工审的 AMBIGUOUS 边（{conf['matched']} 条，示前 20）", ""]
    if conf["edges"]:
        for e in conf["edges"]:
            lines.append(f"- [{e['confidence']} {e['confidence_score']}] "
                         f"{e['source']} --{e['kind']}--> {e['target']}："
                         f"{e['confidence_reason']}")
    else:
        lines.append("- 无")
    lines += ["", "## 依赖图（Mermaid，可贴进 README）", "", "```mermaid",
              export_mermaid(graph, max_nodes=40).rstrip(), "```", "",
              "## 诚实短板", "",
              "- 动态调用/反射/框架注册看不到；同名符号跨文件按名消歧可能连错，"
              "多候选边已标 AMBIGUOUS 待人工审（confidence 命令按不确定优先排序）。",
              "- 非 Python 为正则抽取；健康分/死代码/影响面均为静态启发式。", ""]
    return "\n".join(lines)


# ---------------- 自包含 HTML ----------------
def export_html(graph, title="小狗知识图谱", max_nodes=120):
    """单文件 HTML：内联 CSS/JS + 确定性环形 SVG，零外链离线可开。

    含搜索过滤、点击节点看入/出邻居、健康分与统计。所有文本转义，
    嵌入 JSON 中的 </script> 已中和。超限节点截断并明示。
    """
    nodes, total = _top_nodes(graph, max_nodes)
    keep = {n.id for n in nodes}
    edges = [e for e in graph.edges if e.source in keep and e.target in keep]
    hs = health_score(graph)
    s = graph.stats()
    cx = cy = 320.0
    radius = 270.0
    pos = {}
    for i, n in enumerate(nodes):
        ang = 2 * math.pi * i / max(1, len(nodes))
        pos[n.id] = (cx + radius * math.cos(ang), cy + radius * math.sin(ang))
    svg = ['<svg viewBox="0 0 640 640" role="img" aria-label="graph">']
    for e in edges:
        x1, y1 = pos[e.source]; x2, y2 = pos[e.target]
        cls = "edge amb" if e.confidence in ("AMBIGUOUS", "UNKNOWN") else "edge"
        score = "" if e.confidence_score is None else f" {e.confidence_score:.2f}"
        svg.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" '
                   f'y2="{y2:.1f}" class="{cls}"><title>'
                   f'{_html.escape(e.kind)} [{_html.escape(e.confidence)}{score}]'
                   '</title></line>')
    for n in nodes:
        x, y = pos[n.id]
        label = _html.escape(n.qualname or n.name)
        svg.append(
            f'<g class="node" data-id="{_html.escape(n.id, quote=True)}">'
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7"></circle>'
            f'<text x="{x + 9:.1f}" y="{y + 3:.1f}">{label}</text>'
            f'<title>{label} [{_html.escape(n.kind)}] '
            f'{_html.escape(n.path)}:{n.line}</title></g>')
    svg.append("</svg>")
    data = {"nodes": [{"id": n.id, "name": n.name, "kind": n.kind,
                       "path": n.path, "line": n.line,
                       "qualname": n.qualname} for n in nodes],
            "edges": [{"source": e.source, "target": e.target,
                       "kind": e.kind, "confidence": e.confidence,
                       "confidence_score": e.confidence_score,
                       "confidence_reason": e.confidence_reason}
                      for e in edges]}
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    rows = "".join(
        f'<li data-id="{_html.escape(n.id, quote=True)}">'
        f'<b>{_html.escape(n.qualname or n.name)}</b> '
        f'<span>[{_html.escape(n.kind)}] {_html.escape(n.path)}:{n.line}</span></li>'
        for n in nodes)
    trunc = (f"<p>节点过多：按总度显示前 {len(nodes)} / {total} 个，"
             "完整图请导出 JSON/GraphML。</p>" if total > len(nodes) else "")
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_html.escape(title)}</title>
<style>
body{{font-family:system-ui,sans-serif;margin:16px;color:#1c1c1e;background:#f5f5f7}}
@media(prefers-color-scheme:dark){{body{{color:#f5f5f7;background:#1c1c1e}}}}
.edge{{stroke:#8e8e93;stroke-width:1;opacity:.55}}
.edge.amb{{stroke:#ff3b30;stroke-dasharray:4 3;opacity:.85}}
.node circle{{fill:#0a84ff;cursor:pointer}} .node text{{font-size:10px;fill:currentColor}}
.layout{{display:flex;gap:16px;flex-wrap:wrap}} svg{{max-width:640px;width:100%;height:auto}}
ul{{max-height:560px;overflow:auto;padding-left:18px}} li{{cursor:pointer;margin:3px 0}}
input{{padding:6px 10px;width:260px}} pre{{white-space:pre-wrap}}
</style></head><body>
<h1>{_html.escape(title)}</h1>
<p>健康分 {hs['score']} / 100（{hs['grade']}，启发式）· 节点 {s['nodes']} ·
边 {s['edges']}（置信 {_html.escape(json.dumps(s['confidence'], ensure_ascii=False))}）· 文件 {s['files_scanned']} · 孤立 {s['isolated']} ·
puppy-graph v{VERSION} 本地生成，零外链。</p>
{trunc}
<p><input id="q" type="search" placeholder="搜索节点（名/路径）" aria-label="搜索节点"></p>
<div class="layout"><div>{''.join(svg)}</div>
<div><h2>节点</h2><ul id="list">{rows}</ul>
<h2>详情</h2><pre id="detail">点击节点或列表项查看入/出邻居。</pre></div></div>
<script>
const DATA={blob};
const byId={{}}; DATA.nodes.forEach(n=>byId[n.id]=n);
function show(id){{const n=byId[id]; if(!n) return;
 const tag=e=>' ['+e.confidence+(e.confidence_score==null?'':' '+e.confidence_score.toFixed(2))+']';
 const out=DATA.edges.filter(e=>e.source===id).map(e=>'  --'+e.kind+'--> '+(byId[e.target]?.qualname||e.target)+tag(e));
 const inc=DATA.edges.filter(e=>e.target===id).map(e=>'  <--'+e.kind+'-- '+(byId[e.source]?.qualname||e.source)+tag(e));
 document.getElementById('detail').textContent=
  '['+n.kind+'] '+(n.qualname||n.name)+'\\n'+n.path+':'+n.line+
  '\\n出边:\\n'+(out.join('\\n')||'  （无）')+'\\n入边:\\n'+(inc.join('\\n')||'  （无）');}}
document.querySelectorAll('[data-id]').forEach(el=>
 el.addEventListener('click',()=>show(el.dataset.id)));
document.getElementById('q').addEventListener('input',ev=>{{
 const t=ev.target.value.toLowerCase();
 document.querySelectorAll('#list li').forEach(li=>{{
  li.style.display=li.textContent.toLowerCase().includes(t)?'':'none';}});}});
</script></body></html>
"""
