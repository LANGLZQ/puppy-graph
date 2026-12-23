import json, sys, tempfile, unittest
import xml.etree.ElementTree as ET
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graphcore.core import Graph, Node, build_graph, load_graph
from graphcore.cli import main as cli_main

SAMPLE = {
    "pkg/__init__.py": "",
    "pkg/util.py": "def helper():\n    return 42\n\ndef unused():\n    pass\n",
    "pkg/app.py": (
        "import os\nfrom pkg.util import helper\n\n"
        "class Base:\n    def run(self):\n        return helper()\n\n"
        "class App(Base):\n    def start(self):\n        return self.run()\n\n"
        "def main():\n    return App().start()\n"),
    "web.js": "import { x } from './util.js';\nclass Widget extends Base {}\n"
              "function render() { return helper(); }\nconst go = () => render();\n",
    "Main.java": "import java.util.List;\npublic class Main extends Base {\n"
                 "  public int compute() { return helper(); }\n}\n",
    "main.go": "package main\nimport \"fmt\"\ntype Server struct{}\n"
               "func main() { fmt.Println(helper()) }\n",
    "lib.rs": "use std::fmt;\nstruct Engine;\ntrait Runnable {}\n"
              "impl Runnable for Engine {}\nfn start_engine() { helper(); }\n",
    "core.cpp": "#include <vector>\nclass Engine : public Base {};\n"
                "int compute() { return helper(); }\n",
    "node_modules/junk.js": "function junk() {}\n",
    ".git/config.py": "def junk2(): pass\n",
}

class GraphTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        root = Path(cls.td.name)
        for rel, text in SAMPLE.items():
            p = root / rel; p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        (root / "big.py").write_bytes(b"# x\n" * 400_000)
        (root / "bin.py").write_bytes(b"\x00\x01binary")
        cls.root = root
        cls.g = build_graph(root)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def edges(self, kind=None):
        return [(e.source, e.target, e.kind) for e in self.g.edges
                if kind is None or e.kind == kind]

    def test_python_nodes(self):
        kinds = {n.kind for n in self.g.nodes.values()}
        self.assertTrue({"file", "module", "class", "function", "method"} <= kinds)
        self.assertTrue(self.g.search("App"))
        self.assertTrue(any(n.qualname == "App.start" for n in self.g.nodes.values()))

    def test_contains_edges(self):
        self.assertTrue(any(k == "contains" and "App" in s for s, t, k in self.edges()))

    def test_import_edges_internal_and_external(self):
        imports = self.edges("imports")
        self.assertTrue(any("module:pkg.app" == s and "module:pkg.util" == t for s, t, k in imports))
        self.assertTrue(any(t == "external:os" for s, t, k in imports))

    def test_call_edges_cross_file(self):
        calls = self.edges("calls")
        self.assertTrue(any("Base.run" in s and "helper" in t for s, t, k in calls), calls)
        self.assertTrue(any(s.endswith(":main") and "App" in t for s, t, k in calls))

    def test_inherits_edge(self):
        self.assertTrue(any("App" in s and "Base" in t for s, t, k in self.edges("inherits")))

    def test_other_languages(self):
        names = {n.name for n in self.g.nodes.values()}
        for expected in ("Widget", "render", "Main", "Server", "Engine", "start_engine"):
            self.assertIn(expected, names)
        langs = self.g.stats()["languages"]
        for lang in ("Python", "JavaScript", "Java", "Go", "Rust", "C++"):
            self.assertIn(lang, langs)

    def test_ignores_dirs_and_big_and_binary(self):
        names = {n.name for n in self.g.nodes.values()}
        self.assertNotIn("junk", names); self.assertNotIn("junk2", names)
        self.assertGreaterEqual(self.g.files_skipped, 2)

    def test_search_and_resolve(self):
        self.assertTrue(self.g.search("help"))
        self.assertEqual(self.g.resolve("helper").name, "helper")
        with self.assertRaises(KeyError):
            self.g.resolve("不存在的节点xyz")

    def test_neighbors_in_out(self):
        helper = self.g.resolve("helper")
        nb = self.g.neighbors(helper.id)
        self.assertTrue(nb["in"])
        app = [n for n in self.g.search("App") if n.kind == "class"][0]
        self.assertTrue(self.g.neighbors(app.id, "out")["out"])
        self.assertEqual(self.g.neighbors(app.id, "out")["in"], [])

    def test_shortest_path_bfs(self):
        path = self.g.shortest_path("function:pkg.app:main", "helper")
        self.assertIsNotNone(path)
        self.assertEqual(path[0][0].name, "main")
        self.assertEqual(path[-1][0].name, "helper")
        self.assertGreaterEqual(len(path), 3)

    def test_shortest_path_none_and_self(self):
        g = Graph()
        g.add_node(Node("a", "a", "function")); g.add_node(Node("b", "b", "function"))
        self.assertIsNone(g.shortest_path("a", "b"))
        self.assertEqual(len(g.shortest_path("a", "a")), 1)

    def test_hotspots_and_isolated(self):
        hs = self.g.hotspots(5)
        self.assertEqual(len(hs["by_in"]), 5)
        self.assertGreaterEqual(hs["by_total"][0][3], hs["by_total"][-1][3])
        g = Graph(); g.add_node(Node("x", "x", "function"))
        self.assertEqual([n.id for n in g.isolated()], ["x"])

    def test_stats(self):
        s = self.g.stats()
        self.assertGreater(s["nodes"], 10); self.assertGreater(s["edges"], 10)
        self.assertIn("calls", s["edge_kinds"])

    def test_export_json_roundtrip(self):
        data = json.loads(self.g.export_json())
        g2 = Graph.from_dict(data)
        self.assertEqual(len(g2.nodes), len(self.g.nodes))
        self.assertEqual(len(g2.edges), len(self.g.edges))

    def test_export_graphml_parseable_and_escaped(self):
        g = Graph()
        g.add_node(Node('a<&>"', 'x<&>"y', "class", "p<&.py", "Python", 3, 'q<&"'))
        g.add_node(Node("b", "b", "function"))
        g.add_edge('a<&>"', "b", "calls")
        root = ET.fromstring(g.export_graphml())
        self.assertTrue(root.tag.endswith("graphml"))
        ET.fromstring(self.g.export_graphml())

    def test_export_dot_escaped(self):
        dot = self.g.export_dot()
        self.assertTrue(dot.startswith("digraph"))
        self.assertIn("->", dot)
        g = Graph(); g.add_node(Node('a"b\\c', 'n"q', "class"))
        self.assertIn('\\"', g.export_dot())

    def test_export_bad_format(self):
        with self.assertRaises(ValueError):
            self.g.export("png")

    def test_load_graph_from_json_file(self):
        p = self.root / "graph.json"
        p.write_text(self.g.export_json(), encoding="utf-8")
        self.assertEqual(len(load_graph(p).nodes), len(self.g.nodes))

    def test_missing_path(self):
        with self.assertRaises(FileNotFoundError):
            build_graph(self.root / "nope")

    def test_syntax_error_file_tolerated(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "bad.py").write_text("def broken(:\n", encoding="utf-8")
            g = build_graph(td)
            self.assertEqual(g.files_scanned, 1)

    def test_cli_demo_and_commands(self):
        self.assertEqual(cli_main(["demo"]), 0)
        self.assertEqual(cli_main(["stats", str(self.root)]), 0)
        self.assertEqual(cli_main(["query", str(self.root), "helper", "--neighbors"]), 0)
        self.assertEqual(cli_main(["path", str(self.root), "function:pkg.app:main", "helper"]), 0)
        self.assertEqual(cli_main(["hotspots", str(self.root), "-n", "3"]), 0)
        out = self.root / "o.graphml"
        self.assertEqual(cli_main(["export", str(self.root), "--format", "graphml",
                                   "-o", str(out)]), 0)
        ET.fromstring(out.read_text(encoding="utf-8"))

if __name__ == "__main__":
    unittest.main()
