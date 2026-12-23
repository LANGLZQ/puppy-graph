"""v1.1: 社区发现/PageRank关键节点/自然语言子图/子图导出/增量更新。"""
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from graphcore import analysis
from graphcore.cli import main
from graphcore.core import Graph, Node, build_graph


def _two_clusters():
    g = Graph()
    for nid in "abcdef":
        g.add_node(Node(nid, nid, "function", f"{nid}.py"))
    for a, b in [("a", "b"), ("b", "c"), ("c", "a"), ("d", "e"), ("e", "f"),
                 ("f", "d"), ("c", "d")]:  # 两簇 + 一条桥
        g.add_edge(a, b, "calls")
    return g


class TestAnalysis(unittest.TestCase):
    def test_pagerank_sums_to_one_and_hub_wins(self):
        g = Graph()
        for nid in ["hub", "x", "y", "z"]:
            g.add_node(Node(nid, nid, "function"))
        for src in "xyz":
            g.add_edge(src, "hub", "calls")
        pr = analysis.pagerank(g)
        self.assertAlmostEqual(sum(pr.values()), 1.0, places=6)
        self.assertEqual(analysis.key_nodes(g, 1)[0]["id"], "hub")
        self.assertEqual(analysis.key_nodes(g, 1)[0]["in_degree"], 3)

    def test_communities_split_two_clusters(self):
        r = analysis.communities(_two_clusters())
        self.assertGreaterEqual(len(r["communities"]), 2)
        a = r["assignment"]
        self.assertEqual(a["a"], a["b"])
        self.assertEqual(a["d"], a["e"])
        self.assertNotEqual(a["a"], a["d"])
        self.assertGreater(r["modularity"], 0)

    def test_ask_keyword_subgraph_and_honest_miss(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "util.py").write_text("def helper():\n    return 42\n")
            (root / "app.py").write_text(
                "from util import helper\ndef main():\n    return helper()\n")
            g = build_graph(root)
            r = analysis.ask(g, "谁调用 helper 相关代码？", hops=1)
            self.assertTrue(any("helper" in m["id"] for m in r["matched"]))
            self.assertTrue(r["edges"])
            self.assertIn("非语义", r["note"])
            miss = analysis.ask(g, "zzzznotfound")
            self.assertEqual(miss["matched"], [])
            self.assertIn("无命中", miss["note"])

    def test_subgraph_export_graphml_json(self):
        g = _two_clusters()
        ids = ["a", "b", "c"]
        data = json.loads(analysis.export_subgraph(g, ids, "json"))
        self.assertEqual(len(data["nodes"]), 3)
        self.assertTrue(all(e["source"] in ids and e["target"] in ids
                            for e in data["edges"]))
        ET.fromstring(analysis.export_subgraph(g, ids, "graphml"))

    def test_incremental_only_reparses_changed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.py").write_text("def alpha():\n    return 1\n")
            (root / "b.py").write_text("def beta():\n    return 2\n")
            g = build_graph(root)
            manifest = analysis.fingerprint(root)
            (root / "a.py").write_text("def alpha2():\n    return 3\n")
            (root / "c.py").write_text("def gamma():\n    return 4\n")
            g2, rep = analysis.incremental_update(g, root, manifest)
            self.assertEqual(rep["changed"], ["a.py"])
            self.assertEqual(rep["added"], ["c.py"])
            self.assertEqual(rep["unchanged_count"], 1)
            names = {n.name for n in g2.nodes.values()}
            self.assertIn("alpha2", names)
            self.assertIn("beta", names)      # 未变文件保留
            self.assertIn("gamma", names)
            self.assertNotIn("alpha", names)  # 旧节点已替换
            # 删除文件
            (root / "b.py").unlink()
            g3, rep3 = analysis.incremental_update(g2, root, rep["manifest"])
            self.assertEqual(rep3["removed"], ["b.py"])
            self.assertNotIn("beta", {n.name for n in g3.nodes.values()})

    def test_cli_new_commands(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.py").write_text("def alpha():\n    return beta()\n"
                                       "def beta():\n    return 1\n")
            self.assertEqual(main(["communities", str(root)]), 0)
            self.assertEqual(main(["key-nodes", str(root), "-n", "3"]), 0)
            self.assertEqual(main(["ask", str(root), "alpha 调用谁"]), 0)
            gj, mf = root / "g.json", root / "mf.json"
            self.assertEqual(main(["update", str(root), "--graph", str(gj),
                                   "--manifest", str(mf), "-o", str(gj)]), 0)
            (root / "a.py").write_text("def alpha():\n    return 9\n")
            self.assertEqual(main(["update", str(root), "--graph", str(gj),
                                   "--manifest", str(mf), "-o", str(gj)]), 0)


if __name__ == "__main__":
    unittest.main()
