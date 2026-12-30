"""边置信标签测试（2026-12-27）：EXTRACTED/INFERRED/AMBIGUOUS/UNKNOWN。"""
import atexit, io, json, subprocess, sys, tempfile, unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graphcore import analysis, report
from graphcore.cli import main as cli_main
from graphcore.core import Graph, Node, build_graph


def make_graph(files):
    td = tempfile.TemporaryDirectory()
    atexit.register(td.cleanup)
    root = Path(td.name)
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return td, root, build_graph(root)


def edge(g, source, target, kind):
    hits = [e for e in g.edges
            if e.source == source and e.target == target and e.kind == kind]
    assert len(hits) == 1, (source, target, kind, [(e.source, e.target, e.kind) for e in g.edges])
    return hits[0]


class ConfidenceBuildTest(unittest.TestCase):
    def test_contains_and_imports_extracted_external_placeholder(self):
        _td, _root, g = make_graph({
            "pkg/util.py": "def helper():\n    return 1\n",
            "pkg/app.py": "import os\nimport pkg.util.sub\nfrom pkg.util import helper\n",
        })
        e = edge(g, "module:pkg.app", "function:pkg.util:helper", "imports")
        self.assertEqual((e.confidence, e.confidence_score), ("INFERRED", 0.95))
        ext = edge(g, "module:pkg.app", "external:os", "imports")
        self.assertEqual((ext.confidence, ext.confidence_score), ("EXTRACTED", 1.0))
        self.assertIn("按名占位", ext.confidence_reason)
        self.assertIn("未验证", ext.confidence_reason)
        # 最长前缀匹配（pkg.util.sub 只匹配到 pkg.util）降为 INFERRED
        pre = edge(g, "module:pkg.app", "module:pkg.util", "imports")
        self.assertEqual((pre.confidence, pre.confidence_score), ("INFERRED", 0.75))
        con = edge(g, "module:pkg.util", "function:pkg.util:helper", "contains")
        self.assertEqual((con.confidence, con.confidence_score), ("EXTRACTED", 1.0))

    def test_same_file_and_cross_file_unique_calls(self):
        _td, _root, g = make_graph({
            "a.py": "def local():\n    return 1\n\ndef main():\n    return local() + solo()\n",
            "b.py": "def solo():\n    return 2\n",
        })
        same = edge(g, "function:a:main", "function:a:local", "calls")
        self.assertEqual((same.confidence, same.confidence_score), ("INFERRED", 0.9))
        self.assertIn("同文件唯一", same.confidence_reason)
        cross = edge(g, "function:a:main", "function:b:solo", "calls")
        self.assertEqual((cross.confidence, cross.confidence_score), ("INFERRED", 0.75))
        self.assertIn("跨文件唯一", cross.confidence_reason)

    def test_multi_candidate_ambiguous_with_count(self):
        _td, _root, g = make_graph({
            "a.py": "def helper():\n    return 1\n",
            "b.py": "def helper():\n    return 2\n",
            "c.py": "def main():\n    return helper()\n",
        })
        amb = [e for e in g.edges if e.kind == "calls"]
        self.assertEqual(len(amb), 1)
        self.assertEqual(amb[0].confidence, "AMBIGUOUS")
        self.assertEqual(amb[0].confidence_score, 0.2)
        self.assertIn("候选共 2 个", amb[0].confidence_reason)
        self.assertIn("待人工审", amb[0].confidence_reason)

    def test_same_file_multi_method_ambiguous_and_inherits(self):
        _td, _root, g = make_graph({
            "a.py": ("class A:\n    def run(self):\n        return 1\n"
                     "class B:\n    def run(self):\n        return 2\n"
                     "class C(A):\n    def go(self):\n        return self.run()\n"),
            "b.py": "class D(A):\n    pass\n",
        })
        call = [e for e in g.edges if e.kind == "calls"][0]
        self.assertEqual(call.confidence, "AMBIGUOUS")
        self.assertIn("同文件 2 个", call.confidence_reason)
        inh_same = edge(g, "class:a:C", "class:a:A", "inherits")
        self.assertEqual((inh_same.confidence, inh_same.confidence_score),
                         ("INFERRED", 0.9))
        inh_cross = edge(g, "class:b:D", "class:a:A", "inherits")
        self.assertEqual((inh_cross.confidence, inh_cross.confidence_score),
                         ("INFERRED", 0.8))

    def test_from_import_binding_disambiguates_call(self):
        _td, _root, g = make_graph({
            "pkg/util.py": "def helper():\n    return 1\n",
            "pkg/other.py": "def helper():\n    return 2\n",
            "pkg/app.py": ("from pkg.util import helper\n\n"
                           "def main():\n    return helper()\n"),
        })
        e = edge(g, "function:pkg.app:main", "function:pkg.util:helper", "calls")
        self.assertEqual((e.confidence, e.confidence_score), ("INFERRED", 0.95))

    def test_regex_language_downgraded(self):
        _td, _root, g = make_graph({
            "web.js": ("import { x } from './util.js';\nimport y from 'leftpad';\n"
                       "function helper() { return 1; }\n"
                       "function render() { return helper(); }\n"),
            "util.js": "function util() { return 2; }\n",
        })
        con = edge(g, "module:web.js", "function:web.js:helper", "contains")
        self.assertEqual((con.confidence, con.confidence_score), ("INFERRED", 0.8))
        call = edge(g, "module:web.js", "function:web.js:helper", "calls")
        self.assertEqual((call.confidence, call.confidence_score), ("INFERRED", 0.65))
        imp = edge(g, "module:web.js", "module:util.js", "imports")
        self.assertEqual((imp.confidence, imp.confidence_score), ("INFERRED", 0.65))
        ext = edge(g, "module:web.js", "external:leftpad", "imports")
        self.assertEqual((ext.confidence, ext.confidence_score), ("INFERRED", 0.85))

    def test_regex_import_stem_multi_ambiguous(self):
        _td, _root, g = make_graph({
            "web.js": "import { x } from './util.js';\n",
            "a/util.js": "function u1() {}\n",
            "b/util.js": "function u2() {}\n",
        })
        imp = [e for e in g.edges if e.kind == "imports"][0]
        self.assertEqual(imp.confidence, "AMBIGUOUS")
        self.assertIn("2 个扫描文件", imp.confidence_reason)


class ConfidenceCompatExportTest(unittest.TestCase):
    def setUp(self):
        self._td, self.root, self.g = make_graph({
            "a.py": "def helper():\n    return 1\n",
            "b.py": "def helper():\n    return 2\n",
            "c.py": "def main():\n    return helper()\n",
        })

    def test_stats_distribution_sums_to_edges(self):
        s = self.g.stats()
        self.assertEqual(sum(s["confidence"].values()), s["edges"])
        self.assertEqual(set(s["confidence"]),
                         {"EXTRACTED", "INFERRED", "AMBIGUOUS"})
        self.assertEqual(s["confidence"]["AMBIGUOUS"], 1)

    def test_json_roundtrip_preserves_confidence(self):
        g2 = Graph.from_dict(json.loads(self.g.export_json()))
        amb = [e for e in g2.edges if e.confidence == "AMBIGUOUS"]
        self.assertEqual(len(amb), 1)
        self.assertEqual(amb[0].confidence_score, 0.2)
        self.assertIn("候选共 2 个", amb[0].confidence_reason)

    def test_legacy_json_unknown_not_crash(self):
        data = {"nodes": [
                    {"id": "module:a", "name": "a", "kind": "module", "path": "a.py"},
                    {"id": "function:a:f", "name": "f", "kind": "function", "path": "a.py"}],
                "edges": [{"source": "module:a", "target": "function:a:f",
                           "kind": "contains", "line": 1}],
                "stats": {"files_scanned": 1}}
        g = Graph.from_dict(data)
        e = g.edges[0]
        self.assertEqual(e.confidence, "UNKNOWN")
        self.assertIsNone(e.confidence_score)
        self.assertIn("旧 graph.json 无置信字段", e.confidence_reason)
        self.assertEqual(g.stats()["confidence"]["UNKNOWN"], 1)
        rep = g.confidence_report()
        self.assertEqual(rep["summary"]["UNKNOWN"], {"count": 1, "ratio": 1.0})
        # 非法置信值也不崩
        data["edges"][0]["confidence"] = "MAYBE"
        self.assertEqual(Graph.from_dict(data).edges[0].confidence, "UNKNOWN")

    def test_exports_carry_confidence(self):
        graphml = self.g.export_graphml()
        ET.fromstring(graphml)
        self.assertIn("econfidence", graphml)
        self.assertIn("AMBIGUOUS", graphml)
        self.assertIn("econfidence_reason", graphml)
        dot = self.g.export_dot()
        self.assertIn("[AMBIGUOUS 0.20]", dot)
        self.assertIn('style="dashed"', dot)
        mmd = report.export_mermaid(self.g)
        self.assertIn("AMBIGUOUS", mmd)
        self.assertIn("-.->", mmd)
        html = report.export_html(self.g)
        self.assertIn('"confidence": "AMBIGUOUS"', html)
        md = report.markdown_report(self.g)
        self.assertIn("边置信分布", md)
        self.assertIn("待人工审的 AMBIGUOUS 边（1 条", md)

    def test_subgraph_preserves_confidence(self):
        ids = {n.id for n in self.g.nodes.values()}
        sub = analysis.subgraph(self.g, ids)
        self.assertEqual(
            sorted((e.confidence, e.confidence_score) for e in sub.edges),
            sorted((e.confidence, e.confidence_score) for e in self.g.edges))

    def test_add_edge_unknown_default_and_upgrade(self):
        g = Graph()
        g.add_node(Node("a", "a", "function"))
        g.add_node(Node("b", "b", "function"))
        g.add_edge("a", "b", "calls")
        self.assertEqual(g.edges[0].confidence, "UNKNOWN")
        g.add_edge("a", "b", "calls", 3, "INFERRED", 0.75, "证据")
        self.assertEqual(len(g.edges), 1)
        self.assertEqual(g.edges[0].confidence, "INFERRED")


class ConfidenceCliTest(unittest.TestCase):
    def setUp(self):
        self._td, self.root, self.g = make_graph({
            "a.py": "def helper():\n    return 1\n",
            "b.py": "def helper():\n    return 2\n",
            "c.py": ("def local():\n    return 3\n\n"
                     "def main():\n    return helper() + local()\n"),
        })

    def run_cli(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli_main(argv)
        return code, buf.getvalue()

    def test_cli_json_sorting_and_summary(self):
        code, out = self.run_cli(["confidence", str(self.root), "--json"])
        self.assertEqual(code, 0)
        r = json.loads(out)
        levels = [e["confidence"] for e in r["edges"]]
        order = {"UNKNOWN": 0, "AMBIGUOUS": 1, "INFERRED": 2, "EXTRACTED": 3}
        self.assertEqual(levels, sorted(levels, key=order.get))
        self.assertEqual(levels[0], "AMBIGUOUS")
        self.assertEqual(sum(v["count"] for v in r["summary"].values()),
                         r["total_edges"])
        self.assertAlmostEqual(sum(v["ratio"] for v in r["summary"].values()),
                               1.0, places=3)

    def test_cli_level_and_limit(self):
        code, out = self.run_cli(
            ["confidence", str(self.root), "--level", "AMBIGUOUS", "--json"])
        self.assertEqual(code, 0)
        r = json.loads(out)
        self.assertEqual(r["matched"], 1)
        self.assertTrue(all(e["confidence"] == "AMBIGUOUS" for e in r["edges"]))
        code, out = self.run_cli(
            ["confidence", str(self.root), "--limit", "2", "--json"])
        r = json.loads(out)
        self.assertEqual((r["shown"], r["edges"][0]["confidence"]), (2, "AMBIGUOUS"))
        code, out = self.run_cli(["confidence", str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn("边置信分布", out)
        self.assertIn("AMBIGUOUS 1", out)

    def test_cli_illegal_params_nonzero(self):
        for argv in (["confidence", str(self.root), "--level", "MAYBE"],
                     ["confidence", str(self.root), "--limit", "0"],
                     ["confidence", str(self.root), "--limit", "-3"],
                     ["confidence", str(self.root), "--limit", "x"]):
            with self.assertRaises(SystemExit) as ctx:
                cli_main(argv)
            self.assertNotEqual(ctx.exception.code, 0)
        # 子进程真实退出码 + --help 可见
        exe = [sys.executable, str(Path(__file__).resolve().parents[1] / "puppy_graph.py")]
        bad = subprocess.run(exe + ["confidence", str(self.root), "--limit", "0"],
                             capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)
        help_out = subprocess.run(exe + ["confidence", "--help"],
                                  capture_output=True, text=True)
        self.assertEqual(help_out.returncode, 0)
        self.assertIn("--level", help_out.stdout)
        self.assertIn("AMBIGUOUS", help_out.stdout)


if __name__ == "__main__":
    unittest.main()
