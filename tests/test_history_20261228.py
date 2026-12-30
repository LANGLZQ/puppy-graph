"""git 历史行为分析测试（2026-12-28）：hotspot/时序耦合/隐藏耦合。

夹具为构造的 git log 文本（本工具格式），另有临时 git 仓库真跑
（git 不可用时跳过该组）。
"""
import io, json, shutil, subprocess, sys, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graphcore import history
from graphcore.cli import main as cli_main
from graphcore.core import build_graph

GIT = shutil.which("git")


def make_log(commits):
    """commits: [(author, parents_str, [(added, deleted, path), ...]), ...]
    added/deleted 可为 '-'（二进制）。"""
    out = []
    for i, (author, parents, files) in enumerate(commits):
        out.append(f"commit\th{i}\t{author}\t{parents}")
        for added, deleted, path in files:
            out.append(f"{added}\t{deleted}\t{path}")
        out.append("")
    return "\n".join(out)


def analyze(text, root=None, **kw):
    return history.analyze_commits(history.parse_git_log(text),
                                   root=root, **kw)


def cochange_log(n=4, a="a.py", b="b.py", author="alice@example.com"):
    return make_log([(author, f"h{i-1}" if i else "",
                      [(3, 1, a), (2, 0, b)]) for i in range(n)])


class ParseAndHotspotTest(unittest.TestCase):
    def test_hotspot_fields_authors_and_score_formula(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.py").write_text("x=1\n" * 50, encoding="utf-8")
            (root / "b.py").write_text("y=2\n" * 10, encoding="utf-8")
            text = make_log([
                ("alice@example.com", "", [(10, 2, "a.py"), (5, 1, "b.py")]),
                ("bob@example.com", "h0", [(8, 3, "a.py"), (4, 0, "b.py")]),
                ("alice@example.com", "h1", [(6, 6, "a.py"), (2, 2, "b.py")]),
            ])
            r = analyze(text, root=root)
            a, b = r["hotspots"]
            self.assertEqual((a["path"], a["commits"], a["added"],
                              a["deleted"], a["churn"], a["authors"],
                              a["lines"], a["score"]),
                             ("a.py", 3, 24, 11, 35, 2, 50, 100.0))
            # b churn=14: (14/35)*(10/50) / [(35/35)*(50/50)] * 100 = 8.0
            self.assertEqual(b["score"], 8.0)
            self.assertIn("churn/max_churn", r["score_formula"])

    def test_score_is_product_not_churn_alone(self):
        # churn 最高但行数小的文件，分数应低于 churn 次高但行数大的
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "small.py").write_text("x\n" * 5, encoding="utf-8")
            (root / "big.py").write_text("x\n" * 500, encoding="utf-8")
            text = make_log([("a@e.c", "", [(100, 0, "small.py"),
                                             (60, 0, "big.py")])])
            r = analyze(text, root=root)
            self.assertEqual(r["hotspots"][0]["path"], "big.py")
            self.assertEqual(r["hotspots"][0]["score"], 100.0)

    def test_lines_unknown_offline_score_none_not_fabricated(self):
        r = analyze(cochange_log())
        for row in r["hotspots"]:
            self.assertIsNone(row["lines"])
            self.assertIsNone(row["score"])
        # 无分数时按 churn 降序
        self.assertEqual(r["hotspots"][0]["path"], "a.py")

    def test_deleted_file_lines_unknown_others_scored(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.py").write_text("x\n" * 20, encoding="utf-8")
            r = analyze(cochange_log(), root=root)
            by_path = {row["path"]: row for row in r["hotspots"]}
            self.assertEqual(by_path["a.py"]["score"], 100.0)
            self.assertIsNone(by_path["b.py"]["lines"])
            self.assertIsNone(by_path["b.py"]["score"])

    def test_path_traversal_in_log_not_read(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "proj"
            root.mkdir()
            (Path(td) / "secret.py").write_text("s\n" * 9, encoding="utf-8")
            text = make_log([("a@e.c", "", [(5, 0, "../secret.py")])])
            r = analyze(text, root=root)
            self.assertIsNone(r["hotspots"][0]["lines"])

    def test_binary_entries_counted_churn_zero(self):
        text = make_log([("a@e.c", "", [("-", "-", "img.png"),
                                         (3, 1, "a.py")])])
        r = analyze(text)
        self.assertEqual(r["summary"]["binary_entries"], 1)
        img = [x for x in r["hotspots"] if x["path"] == "img.png"][0]
        self.assertEqual((img["commits"], img["churn"]), (1, 0))

    def test_malformed_lines_counted_and_empty_log_rejected(self):
        text = "这不是日志\n" + cochange_log(1) + "garbage line\n"
        r = analyze(text)
        self.assertEqual(r["summary"]["malformed_lines"], 2)
        with self.assertRaises(history.HistoryError):
            analyze("")
        with self.assertRaises(history.HistoryError):
            analyze("commit abc\nAuthor: x\n")  # 默认 git log 格式不认


class ExclusionTest(unittest.TestCase):
    def test_mega_commit_excluded_and_counted_boundary_included(self):
        mega = [(1, 0, f"f{i}.py") for i in range(31)]
        boundary = [(1, 0, f"g{i}.py") for i in range(30)]
        text = make_log([("a@e.c", "", mega),
                         ("a@e.c", "h0", boundary),
                         ("a@e.c", "h1", [(5, 0, "a.py"), (5, 0, "b.py")])])
        r = analyze(text)  # 默认 max_files=30
        s = r["summary"]
        self.assertEqual((s["total_commits"], s["mega_commits_excluded"],
                          s["analyzed_commits"]), (3, 1, 2))
        paths = {x["path"] for x in r["hotspots"]}
        self.assertNotIn("f0.py", paths)       # mega 不进统计
        self.assertIn("g0.py", paths)          # 恰好 30 个文件不排除
        r2 = analyze(text, max_files=31)
        self.assertEqual(r2["summary"]["mega_commits_excluded"], 0)

    def test_merge_commit_excluded_and_counted(self):
        text = make_log([
            ("a@e.c", "", [(5, 0, "a.py"), (5, 0, "b.py")]),
            ("a@e.c", "h0 other", [(99, 99, "a.py")]),  # merge，带 numstat 也排除
            ("a@e.c", "h1", [(5, 0, "a.py"), (5, 0, "b.py")]),
        ])
        r = analyze(text)
        s = r["summary"]
        self.assertEqual((s["total_commits"], s["merge_commits_excluded"],
                          s["analyzed_commits"]), (3, 1, 2))
        a = [x for x in r["hotspots"] if x["path"] == "a.py"][0]
        self.assertEqual(a["churn"], 10)

    def test_rename_plain_and_brace_forms_attributed_to_new_name(self):
        text = make_log([
            ("a@e.c", "", [(1, 1, "old.py => new.py")]),
            ("a@e.c", "h0", [(2, 0, "pkg/{util.py => helper.py}")]),
            ("a@e.c", "h1", [(0, 0, "src/{ => sub}/mod.py")]),
            ("a@e.c", "h2", [(1, 0, "{a => b}/c.py")]),
        ])
        r = analyze(text)
        self.assertEqual(r["summary"]["rename_entries"], 4)
        self.assertEqual({x["path"] for x in r["hotspots"]},
                         {"new.py", "pkg/helper.py", "src/sub/mod.py",
                          "b/c.py"})


class CouplingTest(unittest.TestCase):
    def test_degree_code_maat_formula_and_sort(self):
        # a 改 4 次、b 改 6 次、共变 4 次 → degree=4/avg(4,6)*100=80
        commits = [("a@e.c", "", [(1, 0, "a.py"), (1, 0, "b.py")])] * 4
        commits += [("a@e.c", "", [(1, 0, "b.py")])] * 2
        commits += [("a@e.c", "", [(1, 0, "c.py"), (1, 0, "d.py")])] * 3
        r = analyze(make_log(commits))
        # degree 降序：c/d 共变 3/3 degree=100 排第一，a/b degree=80 第二
        self.assertEqual((r["coupling"][0]["files"],
                          r["coupling"][0]["degree"]),
                         (["c.py", "d.py"], 100.0))
        second = r["coupling"][1]
        self.assertEqual((second["files"], second["shared"],
                          second["revisions"], second["degree"]),
                         (["a.py", "b.py"], 4, [4, 6], 80.0))

    def test_support_and_degree_double_threshold(self):
        # shared=2 < min_shared 默认 3 → 不报；调低后报
        r = analyze(cochange_log(2))
        self.assertEqual(r["coupling"], [])
        r = analyze(cochange_log(2), min_shared=2)
        self.assertEqual(len(r["coupling"]), 1)
        # degree 门槛：a 改 10 次 b 改 10 次共变 3 次 → degree=30
        commits = [("a@e.c", "", [(1, 0, "a.py"), (1, 0, "b.py")])] * 3
        commits += [("a@e.c", "", [(1, 0, "a.py")])] * 7
        commits += [("a@e.c", "", [(1, 0, "b.py")])] * 7
        text = make_log(commits)
        self.assertEqual(analyze(text, min_degree=30)["coupling"][0]["degree"],
                         30.0)
        self.assertEqual(analyze(text, min_degree=31)["coupling"], [])

    def test_limit_truncates_both_lists_totals_kept(self):
        commits = [("a@e.c", "", [(1, 0, "a.py"), (1, 0, "b.py"),
                                   (1, 0, "c.py")])] * 3
        r = analyze(make_log(commits), limit=1)
        self.assertEqual((len(r["hotspots"]), r["summary"]["hotspots_total"]),
                         (1, 3))
        self.assertEqual((len(r["coupling"]), r["summary"]["coupling_total"]),
                         (1, 3))


class HiddenTest(unittest.TestCase):
    def _graph_dir(self, td, files):
        root = Path(td)
        for rel, text in files.items():
            (root / rel).write_text(text, encoding="utf-8")
        return root

    def test_hidden_true_when_no_static_path(self):
        with tempfile.TemporaryDirectory() as td:
            root = self._graph_dir(td, {
                "a.py": "def fa():\n    return 1\n",
                "b.py": "def fb():\n    return 2\n"})
            adjacency, paths = history.static_file_adjacency(build_graph(root))
            r = analyze(cochange_log(), root=root,
                        static_adjacency=adjacency, graph_paths=paths,
                        hidden_status="determined", hidden_note="已判定")
            pair = r["coupling"][0]
            self.assertIs(pair["hidden"], True)
            self.assertEqual(r["summary"]["hidden_pairs"], 1)

    def test_hidden_false_when_imports_path_transitive(self):
        with tempfile.TemporaryDirectory() as td:
            root = self._graph_dir(td, {
                "a.py": "import b\n\ndef fa():\n    return b.fb()\n",
                "b.py": "import c\n\ndef fb():\n    return c.fc()\n",
                "c.py": "def fc():\n    return 3\n"})
            adjacency, paths = history.static_file_adjacency(build_graph(root))
            # a 与 c 共变：a->b->c 有 imports/calls 路径 → 非 hidden
            r = analyze(cochange_log(a="a.py", b="c.py"), root=root,
                        static_adjacency=adjacency, graph_paths=paths,
                        hidden_status="determined", hidden_note="已判定")
            self.assertIs(r["coupling"][0]["hidden"], False)

    def test_hidden_undetermined_file_not_in_graph(self):
        with tempfile.TemporaryDirectory() as td:
            root = self._graph_dir(td, {"a.py": "def fa():\n    return 1\n"})
            adjacency, paths = history.static_file_adjacency(build_graph(root))
            r = analyze(cochange_log(a="a.py", b="README.md"), root=root,
                        static_adjacency=adjacency, graph_paths=paths,
                        hidden_status="determined", hidden_note="已判定")
            pair = r["coupling"][0]
            self.assertIsNone(pair["hidden"])
            self.assertIn("README.md", pair["hidden_reason"])

    def test_git_log_mode_hidden_undetermined_lines_still_read(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.py").write_text("x\n" * 10, encoding="utf-8")
            (root / "b.py").write_text("y\n" * 10, encoding="utf-8")
            log = root / "history.log"
            log.write_text(cochange_log(), encoding="utf-8")
            r = history.analyze_history(root, git_log=log)
            self.assertEqual(r["hidden_status"], "undetermined")
            self.assertIsNone(r["coupling"][0]["hidden"])
            self.assertEqual(r["hotspots"][0]["lines"], 10)


class ValidationAndCliTest(unittest.TestCase):
    def test_invalid_params_raise(self):
        text = cochange_log()
        for kw in ({"max_files": 0}, {"min_shared": 0}, {"limit": 0},
                   {"min_degree": -1}, {"min_degree": 101},
                   {"min_degree": "x"}):
            with self.assertRaises(history.HistoryError, msg=str(kw)):
                analyze(text, **kw)

    def test_cli_illegal_params_exit_nonzero(self):
        for argv in (["history", ".", "--max-files", "0"],
                     ["history", ".", "--min-shared", "0"],
                     ["history", ".", "--min-degree", "101"],
                     ["history", ".", "--min-degree", "-5"],
                     ["history", ".", "--limit", "0"]):
            with redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    cli_main(argv)
            self.assertNotEqual(cm.exception.code, 0, argv)

    def test_cli_git_log_json_and_text(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.py").write_text("x\n" * 10, encoding="utf-8")
            (root / "b.py").write_text("y\n" * 10, encoding="utf-8")
            log = root / "history.log"
            log.write_text(cochange_log(), encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["history", str(root), "--git-log", str(log),
                               "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["summary"]["total_commits"], 4)
            self.assertEqual(data["coupling"][0]["degree"], 100.0)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["history", str(root), "--git-log", str(log)])
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            for needle in ("Hotspots", "Temporal coupling", "hidden 未判定",
                           "mega-commit 排除 0", "merge 排除 0"):
                self.assertIn(needle, out)

    def test_cli_non_repo_and_missing_log_exit_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            with redirect_stderr(io.StringIO()):
                self.assertEqual(cli_main(["history", td]), 2)
                self.assertEqual(
                    cli_main(["history", td, "--git-log",
                              str(Path(td) / "nope.log")]), 2)
                self.assertEqual(
                    cli_main(["history", str(Path(td) / "nope")]), 2)

    def test_git_missing_honest_error(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(history.shutil, "which",
                                   return_value=None):
                with self.assertRaises(history.HistoryError) as cm:
                    history.analyze_history(td)
            self.assertIn("git", str(cm.exception))


@unittest.skipUnless(GIT, "git 不可用，跳过真仓库测试")
class RealGitRepoTest(unittest.TestCase):
    def _repo(self, td):
        root = Path(td)
        def git(*args):
            subprocess.run([GIT, "-C", str(root), *args], check=True,
                           capture_output=True, text=True)
        git("init", "-q")
        git("config", "user.email", "alice@example.com")
        git("config", "user.name", "Alice")
        git("config", "commit.gpgsign", "false")
        return root, git

    def _commit(self, root, git, files, msg):
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            git("add", rel)
        git("commit", "-q", "-m", msg)

    def test_real_repo_hotspot_coupling_hidden(self):
        with tempfile.TemporaryDirectory() as td:
            root, git = self._repo(td)
            # a.py 与 b.py 无静态关系但共变 4 次 → hidden；
            # c.py import a.py 且与 a.py 共变 → 非 hidden
            for i in range(4):
                self._commit(root, git, {
                    "a.py": "def fa():\n    return %d\n" % i + "# pad\n" * 20,
                    "b.py": "def fb():\n    return %d\n" % i,
                    "c.py": "import a\n\ndef fc():\n    return a.fa() + %d\n" % i,
                }, f"change {i}")
            r = history.analyze_history(root)
            s = r["summary"]
            self.assertEqual((s["total_commits"], s["merge_commits_excluded"],
                              s["mega_commits_excluded"],
                              s["analyzed_commits"]), (4, 0, 0, 4))
            self.assertEqual(r["hidden_status"], "determined")
            pairs = {tuple(p["files"]): p for p in r["coupling"]}
            self.assertIs(pairs[("a.py", "b.py")]["hidden"], True)
            self.assertIs(pairs[("a.py", "c.py")]["hidden"], False)
            self.assertEqual(pairs[("a.py", "b.py")]["degree"], 100.0)
            top = r["hotspots"][0]
            self.assertEqual(top["path"], "a.py")
            self.assertEqual(top["score"], 100.0)
            self.assertGreater(top["lines"], 20)
            self.assertEqual(top["authors"], 1)
            # CLI 文本真跑
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli_main(["history", str(root)]), 0)
            self.assertIn("[hidden 隐藏耦合]", buf.getvalue())

    def test_real_repo_rename_and_merge_counted(self):
        with tempfile.TemporaryDirectory() as td:
            root, git = self._repo(td)
            self._commit(root, git,
                         {"old.py": "def f():\n    return 1\n" + "# x\n" * 10},
                         "init")
            git("mv", "old.py", "new.py")
            git("commit", "-q", "-m", "rename")
            # 造一个 merge：分支改 other.py 后合回
            git("checkout", "-q", "-b", "side")
            self._commit(root, git, {"other.py": "def g():\n    return 2\n"},
                         "side")
            git("checkout", "-q", "-")
            self._commit(root, git, {"main.py": "def h():\n    return 3\n"},
                         "main work")
            git("merge", "-q", "--no-ff", "-m", "merge side", "side")
            r = history.analyze_history(root)
            s = r["summary"]
            self.assertEqual(s["merge_commits_excluded"], 1)
            self.assertEqual(s["total_commits"],
                             s["non_merge_commits"] + 1)
            self.assertGreaterEqual(s["rename_entries"], 1)
            self.assertIn("new.py", {x["path"] for x in r["hotspots"]})


if __name__ == "__main__":
    unittest.main()
