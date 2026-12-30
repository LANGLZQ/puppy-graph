import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graphcore.core import Graph, Node, build_graph
from graphcore import arch, report
from graphcore.cli import main as cli_main

FILES = {
    "core/util.py": "def helper():\n    return 42\n\nclass Base:\n    pass\n",
    "core/engine.py": "from core.util import helper, Base\n\n"
                      "class Engine(Base):\n    def run(self):\n        return helper()\n",
    "ui/app.py": "from core.engine import Engine\n\n"
                 "def main():\n    return Engine().run()\n",
    "ui/bad.py": "from ui.app import main\n\ndef sneak():\n    return main()\n",
    "tests/test_engine.py": "from core.engine import Engine\n\n"
                            "def test_run():\n    assert Engine().run() == 42\n",
    "tests/test_other.py": "def test_other():\n    assert True\n",
}


def build(files=FILES):
    td = tempfile.TemporaryDirectory()
    root = Path(td.name)
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return td, root, build_graph(root)


class ArchReportTest(unittest.TestCase):
    def setUp(self):
        self.td, self.root, self.g = build()

    def tearDown(self):
        self.td.cleanup()

    def test_coupling_ca_ce_instability(self):
        rows = {r["group"]: r for r in arch.coupling(self.g)["groups"]}
        self.assertIn("core", rows); self.assertIn("ui", rows)
        self.assertGreater(rows["core"]["ca"], 0)   # ui/tests 依赖 core
        self.assertGreater(rows["ui"]["ce"], 0)     # ui 依赖 core
        for r in rows.values():
            self.assertGreaterEqual(r["instability"], 0)
            self.assertLessEqual(r["instability"], 1)
        # Engine(Base) 使 core 抽象代理 > 0
        self.assertGreater(rows["core"]["abstractness_proxy"], 0)

    def test_dsm_matrix_and_mutual(self):
        r = arch.dsm(self.g)
        n = len(r["groups"])
        self.assertEqual(len(r["matrix"]), n)
        self.assertTrue(all(len(row) == n for row in r["matrix"]))
        self.assertTrue(all(r["matrix"][i][i] == 0 for i in range(n)))
        total = sum(sum(row) for row in r["matrix"])
        self.assertGreater(total, 0)

    def test_check_forbidden_and_ok(self):
        bad = arch.check_rules(self.g, forbid=[r"core/->ui/"])
        self.assertTrue(bad["ok"])  # core 不依赖 ui
        hit = arch.check_rules(self.g, forbid=[r"ui/->core/"])
        self.assertFalse(hit["ok"]); self.assertGreater(hit["count"], 0)
        self.assertEqual(hit["violations"][0]["kind"], "forbidden")

    def test_check_layers_and_independence(self):
        ok = arch.check_rules(self.g, layers=[r"ui/", r"core/"])
        self.assertTrue(ok["ok"])
        bad = arch.check_rules(self.g, layers=[r"core/", r"ui/"])
        self.assertFalse(bad["ok"])
        indep = arch.check_rules(self.g, rules={
            "independence": [[r"ui/app", r"core/engine"]]})
        self.assertFalse(indep["ok"])

    def test_check_invalid_regex_and_no_rules(self):
        with self.assertRaises(ValueError):
            arch.check_rules(self.g, forbid=["[->x"])
        with self.assertRaises(ValueError):
            arch.check_rules(self.g)
        with self.assertRaises(ValueError):
            arch.check_rules(self.g, forbid=["no-arrow"])

    def test_diff_added_removed_and_cycles(self):
        files2 = dict(FILES)
        files2["core/util.py"] = FILES["core/util.py"] + "\ndef extra():\n    return helper()\n"
        del files2["ui/bad.py"]
        td2, _root2, g2 = build(files2)
        try:
            r = arch.diff_graphs(self.g, g2)
            self.assertTrue(any("extra" in x for x in r["added_nodes"]))
            self.assertTrue(any("sneak" in x for x in r["removed_nodes"]))
            self.assertEqual(r["summary"]["cycles"][0], 0)
            same = arch.diff_graphs(self.g, self.g)
            self.assertEqual(same["summary"]["added_nodes"], 0)
            self.assertEqual(same["summary"]["new_cycles"], 0)
        finally:
            td2.cleanup()

    def test_affected_tests_transitive_and_config(self):
        r = arch.affected_tests(self.g, ["core/util.py"])
        self.assertIn("tests/test_engine.py", r["tests"])
        self.assertNotIn("tests/test_other.py", r["tests"])
        allr = arch.affected_tests(self.g, ["conftest.py"])
        self.assertEqual(allr["test_count"], allr["all_test_files"])
        self.assertTrue(allr["trigger_all"])
        un = arch.affected_tests(self.g, ["nope/missing.py"])
        self.assertEqual(un["unmatched"], ["nope/missing.py"])
        self.assertTrue(arch.is_test_path("tests/test_x.py"))
        self.assertTrue(arch.is_test_path("src/foo.test.ts"))
        self.assertFalse(arch.is_test_path("src/foo.py"))

    def test_mermaid_escaping_and_truncation(self):
        g = Graph()
        g.add_node(Node("function:a:weird", 'we"ird#<x>', "function",
                        "a.py", "Python", 1, 'we"ird#<x>'))
        g.add_node(Node("function:a:b", "b", "function", "a.py", "Python", 2, "b"))
        g.add_edge("function:a:weird", "function:a:b", "calls", 1)
        text = report.export_mermaid(g)
        self.assertTrue(text.startswith("flowchart LR"))
        self.assertIn("#quot;", text); self.assertIn("#35;", text)
        self.assertNotIn('we"ird', text)
        big = report.export_mermaid(self.g, max_nodes=3)
        self.assertIn("truncated", big)
        with self.assertRaises(ValueError):
            report.export_mermaid(g, direction="XX")

    def test_health_score_bounds_and_breakdown(self):
        hs = report.health_score(self.g)
        self.assertGreaterEqual(hs["score"], 0)
        self.assertLessEqual(hs["score"], 100)
        self.assertIn(hs["grade"], "ABCDE")
        self.assertEqual(set(hs["breakdown"]),
                         {"cycles", "dead_code_ratio", "isolated_ratio",
                          "god_node_concentration", "mutual_module_pairs"})

    def test_markdown_and_html_report(self):
        md = report.markdown_report(self.g)
        for kw in ("健康分", "热点节点", "循环依赖", "模块耦合",
                   "```mermaid", "诚实短板"):
            self.assertIn(kw, md)
        html_text = report.export_html(self.g)
        self.assertIn("<!DOCTYPE html>", html_text)
        self.assertIn("<svg", html_text)
        self.assertNotIn("http://", html_text)
        self.assertNotIn("https://", html_text)
        self.assertNotIn("</script>\n<script src", html_text)

    def test_html_escapes_script_injection(self):
        g = Graph()
        g.add_node(Node("function:a:x", "</script><b>", "function",
                        "a.py", "Python", 1, "</script>"))
        text = report.export_html(g)
        # 唯一合法的 </script> 是模板自己的结尾
        self.assertEqual(text.count("</script>"), 1)

    def test_cli_new_commands(self):
        src = str(self.root)
        self.assertEqual(cli_main(["coupling", src]), 0)
        self.assertEqual(cli_main(["dsm", src, "--json"]), 0)
        self.assertEqual(cli_main(["check", src, "--forbid", "core/->ui/"]), 0)
        self.assertEqual(cli_main(["check", src, "--forbid", "ui/->core/"]), 1)
        self.assertEqual(cli_main(["test-impact", src, "core/util.py"]), 0)
        self.assertEqual(cli_main(["diff", src, src]), 0)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "r.md"
            self.assertEqual(cli_main(["report", src, "-o", str(out)]), 0)
            self.assertIn("健康分", out.read_text(encoding="utf-8"))
            mmd = Path(td) / "g.mmd"
            self.assertEqual(cli_main(
                ["export", src, "--format", "mermaid", "-o", str(mmd)]), 0)
            self.assertTrue(mmd.read_text(encoding="utf-8").startswith("flowchart"))
            rules = Path(td) / "rules.json"
            rules.write_text(json.dumps(
                {"forbidden": [{"name": "ui-no-core", "from": "ui/",
                                "to": "core/"}]}), encoding="utf-8")
            self.assertEqual(cli_main(
                ["check", src, "--rules", str(rules), "--json"]), 1)


if __name__ == "__main__":
    unittest.main()
