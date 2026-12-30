"""GUI: 节点列表 + 邻居展开 + 统计 + 画布简易环形布局。纯 tkinter。"""
from __future__ import annotations
import math, tkinter as tk
from tkinter import filedialog, messagebox, ttk
from .core import VERSION, build_graph
from . import analysis as _analysis
from . import arch as _arch, codeowners as _codeowners, report as _report

THEMES = {
    "light": {"bg": "#f5f5f7", "fg": "#1c1c1e", "panel": "#ffffff",
              "accent": "#0a84ff", "muted": "#6e6e73", "line": "#c7c7cc"},
    "dark": {"bg": "#1c1c1e", "fg": "#f5f5f7", "panel": "#2c2c2e",
             "accent": "#0a84ff", "muted": "#aeaeb2", "line": "#48484a"},
}

class App(tk.Tk):
    def __init__(self, root_path=""):
        super().__init__()
        self.title(f"小狗知识图谱 v{VERSION}")
        self.geometry("1080x680"); self.minsize(860, 540)
        self.theme = "light"; self.graph = None; self.shown = []
        self._build_widgets()
        self._apply_theme()
        if root_path:
            self.path_var.set(root_path); self.build()

    def _build_widgets(self):
        top = ttk.LabelFrame(self, text="项目"); top.pack(fill="x", padx=8, pady=(8, 4))
        self.path_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.path_var).pack(side="left", fill="x", expand=True, padx=6, pady=6)
        ttk.Button(top, text="选择目录", command=self._browse).pack(side="left", padx=2)
        ttk.Button(top, text="建图", command=self.build).pack(side="left", padx=2)
        ttk.Button(top, text="深/浅色", command=self._toggle).pack(side="left", padx=(2, 6))

        search = ttk.LabelFrame(self, text="搜索节点"); search.pack(fill="x", padx=8, pady=4)
        self.search_var = tk.StringVar()
        e = ttk.Entry(search, textvariable=self.search_var)
        e.pack(side="left", fill="x", expand=True, padx=6, pady=6)
        e.bind("<Return>", lambda _e: self.refresh())
        ttk.Button(search, text="搜索", command=self.refresh).pack(side="left", padx=(2, 6))
        ttk.Button(search, text="显示全部", command=self._show_all).pack(side="left", padx=(0, 6))
        ttk.Button(search, text="社区/关键节点", command=self._analyze).pack(side="left", padx=(0, 6))
        ttk.Button(search, text="问图谱", command=self._ask).pack(side="left", padx=(0, 6))
        ttk.Button(search, text="架构报告", command=self._arch_report).pack(side="left", padx=(0, 6))
        ttk.Button(search, text="CODEOWNERS", command=self._codeowners_report).pack(side="left", padx=(0, 6))

        body = ttk.Frame(self); body.pack(fill="both", expand=True, padx=8, pady=4)
        left = ttk.LabelFrame(body, text="节点列表"); left.pack(side="left", fill="both", expand=True)
        self.listbox = tk.Listbox(left, activestyle="dotbox")
        self.listbox.pack(fill="both", expand=True, padx=6, pady=6)
        self.listbox.bind("<<ListboxSelect>>", self._on_select)
        self.listbox.bind("<Double-Button-1>", self._expand_neighbor)

        right = ttk.Frame(body); right.pack(side="left", fill="both", expand=True, padx=(8, 0))
        detail = ttk.LabelFrame(right, text="详情与邻居（入/出）"); detail.pack(fill="both", expand=True)
        self.detail = tk.Text(detail, height=12, wrap="word", state="disabled")
        self.detail.pack(fill="both", expand=True, padx=6, pady=6)
        canvas_box = ttk.LabelFrame(right, text="图谱画布（选中节点为中心，邻居环形布局）")
        canvas_box.pack(fill="both", expand=True, pady=(8, 0))
        self.canvas = tk.Canvas(canvas_box, height=220, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=6, pady=6)
        self.canvas.bind("<Configure>", lambda _e: self._draw())

        stats = ttk.LabelFrame(self, text="统计"); stats.pack(fill="x", padx=8, pady=(4, 8))
        self.stats_var = tk.StringVar(value="尚未建图：选择代码目录后点「建图」。")
        ttk.Label(stats, textvariable=self.stats_var, wraplength=1020).pack(
            anchor="w", padx=6, pady=6)
        self._selected = None

    def _show_text(self, text):
        self.detail.configure(state="normal"); self.detail.delete("1.0", "end")
        self.detail.insert("1.0", text); self.detail.configure(state="disabled")

    def _analyze(self):
        if not self.graph:
            messagebox.showinfo("小狗知识图谱", "先建图再分析。"); return
        r = _analysis.communities(self.graph)
        lines = [f"社区 {len(r['communities'])} 个，模块度 Q={r['modularity']}",
                 r["method"], "", "关键节点（PageRank）:"]
        for k in _analysis.key_nodes(self.graph, 10):
            lines.append(f"  PR={k['pagerank']:.4f} 入{k['in_degree']} 出{k['out_degree']} {k['qualname'] or k['name']}")
        lines.append("")
        for c in r["communities"][:20]:
            lines.append(f"社区{c['id']}: {c['size']}节点 内边{c['internal_edges']} 外边{c['external_edges']} 核心:{', '.join(c['top_nodes'][:3])}")
        self._show_text("\n".join(lines))

    def _ask(self):
        if not self.graph:
            messagebox.showinfo("小狗知识图谱", "先建图再提问。"); return
        q = self.search_var.get().strip()
        if not q:
            messagebox.showinfo("小狗知识图谱", "在搜索框输入问题/关键词，如「谁调用 helper」。"); return
        r = _analysis.ask(self.graph, q, hops=1)
        lines = [r["note"], "关键词: " + " ".join(r["terms"]), ""]
        lines += [f"命中[{m['score']}] {m['name']} ({m['id']})" for m in r["matched"]]
        lines.append(f"子图 {len(r['nodes'])} 节点 {len(r['edges'])} 边")
        lines += [f"  {e['source']} --{e['kind']}--> {e['target']}" for e in r["edges"][:40]]
        self._show_text("\n".join(lines))

    def _codeowners_report(self):
        path = self.path_var.get().strip()
        if not path:
            messagebox.showinfo("小狗知识图谱", "先在「项目」里填仓库目录，再看 CODEOWNERS 覆盖。"); return
        try:
            r = _codeowners.analyze_codeowners(path, limit=50)
        except ValueError as exc:
            messagebox.showinfo("小狗知识图谱", f"CODEOWNERS：{exc}"); return
        self._show_text(_codeowners.render_text(r))

    def _arch_report(self):
        if not self.graph:
            messagebox.showinfo("小狗知识图谱", "先建图再看报告。"); return
        hs = _report.health_score(self.graph)
        lines = [f"健康分 {hs['score']} / 100（{hs['grade']}，启发式）", hs["note"], ""]
        for name, part in hs["breakdown"].items():
            lines.append(f"  {name}: -{part['penalty']}")
        lines += ["", "模块耦合（Ca=被依赖 Ce=依赖 I=不稳定度）:"]
        for r in _arch.coupling(self.graph)["groups"][:20]:
            lines.append(f"  {r['group']}: 节点{r['nodes']} Ca{r['ca']} Ce{r['ce']} "
                         f"I={r['instability']} {r['zone']}")
        lines += ["", "完整报告: CLI report/export --format markdown|html|mermaid"]
        self._show_text("\n".join(lines))

    def _apply_theme(self):
        t = THEMES[self.theme]
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background=t["bg"], foreground=t["fg"])
        style.configure("TFrame", background=t["bg"])
        style.configure("TLabelframe", background=t["bg"], foreground=t["fg"])
        style.configure("TLabelframe.Label", background=t["bg"], foreground=t["fg"])
        style.configure("TLabel", background=t["bg"], foreground=t["fg"])
        style.configure("TButton", background=t["panel"], foreground=t["fg"])
        style.configure("TEntry", fieldbackground=t["panel"], foreground=t["fg"])
        self.configure(bg=t["bg"])
        for w in (self.listbox, self.detail):
            w.configure(bg=t["panel"], fg=t["fg"],
                        selectbackground=t["accent"], selectforeground="#ffffff")
        self.detail.configure(insertbackground=t["fg"])
        self.canvas.configure(bg=t["panel"])
        self._draw()

    def _toggle(self):
        self.theme = "dark" if self.theme == "light" else "light"
        self._apply_theme()

    def _browse(self):
        d = filedialog.askdirectory(title="选择代码目录")
        if d:
            self.path_var.set(d); self.build()

    def build(self):
        path = self.path_var.get().strip()
        if not path:
            messagebox.showwarning("小狗知识图谱", "请先选择代码目录"); return
        try:
            self.graph = build_graph(path)
        except Exception as exc:  # GUI 边界：提示而非崩溃
            messagebox.showerror("建图失败", str(exc)); return
        s = self.graph.stats()
        self.stats_var.set(
            f"节点 {s['nodes']} · 边 {s['edges']} · 文件 {s['files_scanned']}"
            f"（跳过 {s['files_skipped']}）· 孤立 {s['isolated']} · "
            f"节点类型 {s['node_kinds']} · 边类型 {s['edge_kinds']} · "
            f"边置信 {s['confidence']} · 语言 {s['languages']}")
        self._show_all()

    def _show_all(self):
        self.search_var.set(""); self.refresh()

    def refresh(self):
        self.listbox.delete(0, "end"); self.shown = []
        if not self.graph:
            return
        term = self.search_var.get().strip()
        nodes = self.graph.search(term) if term else sorted(
            self.graph.nodes.values(), key=lambda n: n.id)
        for n in nodes[:2000]:
            self.shown.append(n)
            self.listbox.insert("end", f"[{n.kind}] {n.qualname or n.name}  {n.path}")
        if nodes:
            self.listbox.selection_set(0); self._on_select()

    def _on_select(self, _event=None):
        sel = self.listbox.curselection()
        if not sel or not self.graph:
            return
        n = self.shown[sel[0]]; self._selected = n
        nb = self.graph.neighbors(n.id)
        lines = [f"{n.qualname or n.name}  [{n.kind}] {n.language}",
                 f"id: {n.id}", f"位置: {n.path}:{n.line}", "",
                 f"出边 ({len(nb['out'])}):"]
        lines += [f"  --{e.kind}--> {t.qualname or t.name} [{t.kind}] "
                  f"[{e.confidence}{'' if e.confidence_score is None else f' {e.confidence_score:.2f}'}]"
                  for e, t in nb["out"]]
        lines += ["", f"入边 ({len(nb['in'])}):"]
        lines += [f"  <--{e.kind}-- {t.qualname or t.name} [{t.kind}] "
                  f"[{e.confidence}{'' if e.confidence_score is None else f' {e.confidence_score:.2f}'}]"
                  for e, t in nb["in"]]
        lines += ["", "提示：双击节点可展开到其第一个邻居。"]
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end"); self.detail.insert("1.0", "\n".join(lines))
        self.detail.configure(state="disabled")
        self._draw()

    def _expand_neighbor(self, _event=None):
        if not self.graph or not self._selected:
            return
        nb = self.graph.neighbors(self._selected.id)
        targets = [t for _e, t in nb["out"]] + [t for _e, t in nb["in"]]
        if targets:
            self.search_var.set(targets[0].id); self.refresh()

    def _draw(self):
        if not hasattr(self, "canvas"):
            return
        c = self.canvas; c.delete("all")
        t = THEMES[self.theme]
        w, h = max(c.winfo_width(), 200), max(c.winfo_height(), 160)
        if not self.graph or not self._selected:
            c.create_text(w / 2, h / 2, text="建图并选中节点后显示邻居图", fill=t["muted"])
            return
        nb = self.graph.neighbors(self._selected.id)
        neigh = [x for _e, x in nb["out"]] + [x for _e, x in nb["in"]]
        seen, uniq = set(), []
        for x in neigh:
            if x.id not in seen:
                seen.add(x.id); uniq.append(x)
        uniq = uniq[:24]
        cx, cy, r = w / 2, h / 2, min(w, h) / 2 - 46
        for i, x in enumerate(uniq):
            ang = 2 * math.pi * i / max(len(uniq), 1)
            x2, y2 = cx + r * math.cos(ang), cy + r * math.sin(ang)
            c.create_line(cx, cy, x2, y2, fill=t["line"])
            c.create_oval(x2 - 26, y2 - 13, x2 + 26, y2 + 13,
                          fill=t["panel"], outline=t["accent"])
            c.create_text(x2, y2, text=(x.name or "")[:10], fill=t["fg"], font=("", 8))
        c.create_oval(cx - 34, cy - 16, cx + 34, cy + 16, fill=t["accent"], outline=t["accent"])
        c.create_text(cx, cy, text=(self._selected.name or "")[:12],
                      fill="#ffffff", font=("", 9, "bold"))

def main(argv=None):
    import sys
    App(sys.argv[1] if len(sys.argv) > 1 else "").mainloop()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
