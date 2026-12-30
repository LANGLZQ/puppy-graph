"""health 模块独立测试（2026-12-23）：cycles/impact/bridges/dead + CLI。"""
import io, json, sys, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graphcore.core import Graph, Node, build_graph
from graphcore import health
from graphcore.cli import main


def make_graph(nodes, edges):
    g = Graph()
    for nid, kind in nodes:
        g.add_node(Node(nid, nid.rsplit(":", 1)[-1], kind, f"{nid}.py", "Python", 1, nid))
    for s, t, k in edges:
        g.add_edge(s, t, k)
    return g


class TestCycles(unittest.TestCase):
    def test_import_cycle_detected_with_example(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.py").write_text("import b\ndef fa():\n    return b.fb()\n", encoding="utf-8")
            (root / "b.py").write_text("import a\ndef fb():\n    return 1\n", encoding="utf-8")
            (root / "c.py").write_text("def fc():\n    return 2\n", encoding="utf-8")
            r = health.cycles(build_graph(root))
            self.assertGreaterEqual(r["count"], 1)
            flat = [n["id"] for c in r["cycles"] for n in c["nodes"]]
            self.assertIn("module:a", flat)
            self.assertIn("module:b", flat)
            self.assertNotIn("module:c", flat)
            ex = r["cycles"][0]["example"]
            self.assertEqual(ex[0], ex[-1])  # 示例环回到起点

    def test_acyclic_no_cycles_and_contains_ignored(self):
        g = make_graph([("m:a", "module"), ("f:x", "function")],
                       [("m:a", "f:x", "contains")])
        self.assertEqual(health.cycles(g)["count"], 0)


class TestImpact(unittest.TestCase):
    def setUp(self):
        # top -> mid -> leaf ; other -> leaf
        self.g = make_graph(
            [("function:top", "function"), ("function:mid", "function"),
             ("function:leaf", "function"), ("function:other", "function")],
            [("function:top", "function:mid", "calls"),
             ("function:mid", "function:leaf", "calls"),
             ("function:other", "function:leaf", "calls")])

    def test_dependents_by_depth(self):
        r = health.impact(self.g, "leaf", max_depth=0)
        self.assertEqual(r["total"], 3)
        self.assertEqual({x["name"] for x in r["by_depth"]["1"]}, {"mid", "other"})
        self.assertEqual({x["name"] for x in r["by_depth"]["2"]}, {"top"})
        self.assertTrue(r["affected_files"])
        self.assertIn(r["risk"], ("low", "medium", "high"))

    def test_depth_limit_and_dependencies_direction(self):
        self.assertEqual(health.impact(self.g, "leaf", max_depth=1)["total"], 2)
        r = health.impact(self.g, "top", direction="dependencies", max_depth=0)
        self.assertEqual(r["total"], 2)
        with self.assertRaises(ValueError):
            health.impact(self.g, "top", direction="sideways")


class TestBridges(unittest.TestCase):
    def test_middle_of_chain_is_bridge(self):
        g = make_graph([(f"function:{c}", "function") for c in "abcde"],
                       [(f"function:{a}", f"function:{b}", "calls")
                        for a, b in zip("abcd", "bcde")])
        rows = health.bridges(g, 5)
        self.assertEqual(rows[0]["name"], "c")
        self.assertGreater(rows[0]["betweenness"], rows[-1]["betweenness"])
        self.assertEqual(rows[-1]["betweenness"], 0.0)

    def test_empty_and_tiny_graph(self):
        self.assertEqual(health.bridges(Graph(), 5), [])
        g = make_graph([("function:a", "function")], [])
        self.assertEqual(health.bridges(g, 5)[0]["betweenness"], 0.0)


class TestDeadCode(unittest.TestCase):
    def test_unused_flagged_entrypoints_exempt(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "app.py").write_text(
                "def helper():\n    return 1\n\ndef _unused_priv():\n    return 2\n\n"
                "def unused_pub():\n    return 3\n\ndef main():\n    return helper()\n",
                encoding="utf-8")
            (root / "orphan_mod.py").write_text("def lonely():\n    return 4\n",
                                                encoding="utf-8")
            r = health.dead_code(build_graph(root))
            names = {x["name"] for x in r["symbols"]}
            self.assertIn("_unused_priv", names)
            self.assertIn("unused_pub", names)
            self.assertNotIn("helper", names)   # 被 main 调用
            self.assertNotIn("main", names)     # 入口豁免
            priv = [x for x in r["symbols"] if x["name"] == "_unused_priv"][0]
            self.assertEqual(priv["confidence"], 70)
            self.assertTrue(any("orphan_mod" in x["path"]
                                for x in r["orphan_modules"]))


class TestCliHealth(unittest.TestCase):
    def test_cli_cycles_impact_bridges_dead_json(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.py").write_text(
                "import b\ndef fa():\n    return b.fb()\ndef unused():\n    return 0\n",
                encoding="utf-8")
            (root / "b.py").write_text("import a\ndef fb():\n    return 1\n",
                                       encoding="utf-8")
            for argv in (["cycles", str(root), "--json"],
                         ["impact", str(root), "fb", "--json"],
                         ["bridges", str(root), "--json"],
                         ["dead", str(root), "--json"]):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.assertEqual(main(argv), 0, argv)
                json.loads(buf.getvalue())  # 必须是合法 JSON
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(main(["cycles", str(root)]), 0)
            self.assertIn("循环依赖", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
