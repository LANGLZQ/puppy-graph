"""知识/所有权分析测试（2026-12-29）：作者分布/island/active/
former/island×hotspot。夹具为构造的 git log 文本（带 committer
时间），另有临时 git 仓库真跑（git 不可用时跳过该组）。
"""
import io, json, os, shutil, subprocess, sys, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graphcore import history, knowledge
from graphcore.cli import main as cli_main

GIT = shutil.which("git")
DAY = 86400
BASE = 1_767_225_600  # 2026-01-01 UTC


def make_log(commits):
    """commits: [(author, parents_str, timestamp|None,
    [(added, deleted, path), ...]), ...]"""
    out = []
    for i, (author, parents, ts, files) in enumerate(commits):
        header = f"commit\th{i}\t{author}\t{parents}"
        if ts is not None:
            header += f"\t{ts}"
        out.append(header)
        for added, deleted, path in files:
            out.append(f"{added}\t{deleted}\t{path}")
        out.append("")
    return "\n".join(out)


def analyze(text, root=None, **kw):
    return knowledge.analyze_commits_knowledge(
        history.parse_git_log(text), root=root, **kw)


def by_path(result):
    return {f["path"]: f for f in result["files"]}


class DistributionAndIslandTest(unittest.TestCase):
    def test_dual_share_distribution_and_main_author(self):
        # a.py: alice churn 80（2 提交），bob churn 20（1 提交）
        text = make_log([
            ("alice@example.com", "", BASE, [(50, 0, "a.py")]),
            ("alice@example.com", "h0", BASE + DAY, [(20, 10, "a.py")]),
            ("bob@example.com", "h1", BASE + 2 * DAY, [(10, 10, "a.py")]),
        ])
        f = by_path(analyze(text))["a.py"]
        self.assertEqual(f["main_author"], "alice@example.com")
        self.assertEqual(f["main_churn_share"], 0.8)
        self.assertAlmostEqual(f["main_commit_share"], 2 / 3, places=4)
        alice, bob = f["authors"]
        self.assertEqual((alice["churn"], alice["commits"],
                          alice["churn_share"]), (80, 2, 0.8))
        self.assertEqual((bob["churn"], bob["churn_share"]), (20, 0.2))
        self.assertTrue(f["island"])  # 恰好 0.8 达到阈值
        self.assertEqual(f["island_basis"], "churn")

    def test_island_threshold_boundary_and_custom(self):
        text = make_log([
            ("alice@example.com", "", BASE, [(79, 0, "a.py")]),
            ("bob@example.com", "h0", BASE, [(21, 0, "a.py")]),
        ])
        self.assertFalse(by_path(analyze(text))["a.py"]["island"])
        self.assertTrue(by_path(analyze(
            text, island_threshold=0.79))["a.py"]["island"])
        self.assertFalse(by_path(analyze(
            text, island_threshold=1.0))["a.py"]["island"])

    def test_zero_churn_falls_back_to_commit_share(self):
        # 二进制文件 churn 全 0：退用提交占比并明示 basis
        text = make_log([
            ("alice@example.com", "", BASE, [("-", "-", "img.png")]),
            ("alice@example.com", "h0", BASE, [("-", "-", "img.png")]),
            ("alice@example.com", "h1", BASE, [("-", "-", "img.png")]),
            ("bob@example.com", "h2", BASE, [("-", "-", "img.png")]),
        ])
        f = by_path(analyze(text))["img.png"]
        self.assertIsNone(f["main_churn_share"])
        self.assertEqual(f["main_commit_share"], 0.75)
        self.assertEqual(f["island_basis"], "commits")
        self.assertFalse(f["island"])  # 0.75 < 0.8
        self.assertTrue(by_path(analyze(
            text, island_threshold=0.75))["img.png"]["island"])

    def test_summary_island_file_and_line_ratios_unknown_lines(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.py").write_text("x\n" * 30, encoding="utf-8")
            (root / "b.py").write_text("y\n" * 10, encoding="utf-8")
            text = make_log([
                ("alice@example.com", "", BASE,
                 [(90, 0, "a.py"), (50, 0, "b.py"), (10, 0, "gone.py")]),
                ("bob@example.com", "h0", BASE,
                 [(10, 0, "a.py"), (50, 0, "b.py")]),
            ])
            r = analyze(text, root=root)
            s = r["summary"]
            # a.py island（90%），b.py 50/50 非 island，gone.py 单人 island
            self.assertEqual((s["island_files"], s["files_seen"]), (2, 3))
            self.assertAlmostEqual(s["island_file_ratio"], 2 / 3, places=4)
            # 行数口径只算已知：island 已知行 30 / 总已知 40
            self.assertEqual((s["island_lines"], s["known_lines_total"]),
                             (30, 40))
            self.assertEqual(s["island_line_ratio"], 0.75)
            self.assertEqual(s["files_lines_unknown"], 1)
            self.assertEqual(s["island_files_lines_unknown"], 1)
            self.assertIsNone(by_path(r)["gone.py"]["lines"])

    def test_multiple_active_developers_pattern(self):
        text = make_log([
            ("alice@example.com", "", BASE, [(50, 0, "a.py")]),
            ("bob@example.com", "h0", BASE + DAY, [(50, 0, "a.py")]),
        ])
        f = by_path(analyze(text))["a.py"]
        self.assertFalse(f["island"])
        self.assertEqual(f["pattern"], "multiple-active-developers")
        self.assertEqual(f["active_author_count"], 2)


class ActiveAndFormerTest(unittest.TestCase):
    def _log(self):
        # alice 最后提交在 BASE；bob 在 BASE+200 天（基准日）
        return make_log([
            ("alice@example.com", "", BASE, [(90, 0, "old.py")]),
            ("bob@example.com", "h0", BASE + 200 * DAY,
             [(10, 0, "old.py"), (50, 0, "new.py")]),
        ])

    def test_former_contributor_risk_and_active_main(self):
        r = analyze(self._log(), active_days=180)
        files = by_path(r)
        self.assertEqual(r["summary"]["baseline_date"], "2026-07-20")
        self.assertFalse(files["old.py"]["main_author_active"])
        self.assertTrue(files["old.py"]["former_contributor_risk"])
        self.assertIn("former-contributor", files["old.py"]["risks"])
        self.assertTrue(files["new.py"]["main_author_active"])
        self.assertFalse(files["new.py"]["former_contributor_risk"])
        self.assertEqual([f["path"] for f in r["former_contributor"]],
                         ["old.py"])
        self.assertEqual(r["summary"]["former_contributor_files"], 1)

    def test_active_boundary_inclusive(self):
        # alice 距基准日恰好 180 天 → active（含边界）；181 天 → 不活跃
        text = make_log([
            ("alice@example.com", "", BASE, [(90, 0, "a.py")]),
            ("bob@example.com", "h0", BASE + 180 * DAY, [(10, 0, "a.py")]),
        ])
        self.assertTrue(by_path(analyze(
            text, active_days=180))["a.py"]["main_author_active"])
        self.assertFalse(by_path(analyze(
            text, active_days=179))["a.py"]["main_author_active"])

    def test_no_timestamp_active_undetermined_not_fabricated(self):
        text = make_log([
            ("alice@example.com", "", None, [(90, 0, "a.py")]),
            ("bob@example.com", "h0", None, [(10, 0, "a.py")]),
        ])
        r = analyze(text)
        f = by_path(r)["a.py"]
        self.assertIsNone(r["summary"]["baseline_date"])
        self.assertIsNone(f["main_author_active"])
        self.assertIsNone(f["former_contributor_risk"])
        self.assertEqual(r["former_contributor"], [])
        self.assertTrue(any("未判定" in n for n in r["notes"]))


class IslandHotspotCrossTest(unittest.TestCase):
    def test_island_in_hotspot_priority_list(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "hot.py").write_text("x\n" * 100, encoding="utf-8")
            (root / "cold.py").write_text("y\n" * 5, encoding="utf-8")
            (root / "shared.py").write_text("z\n" * 100, encoding="utf-8")
            text = make_log([
                ("alice@example.com", "", BASE,
                 [(100, 0, "hot.py"), (5, 0, "cold.py"),
                  (50, 0, "shared.py")]),
                ("bob@example.com", "h0", BASE,
                 [(5, 0, "hot.py"), (50, 0, "shared.py")]),
            ])
            r = analyze(text, root=root)
            files = by_path(r)
            self.assertEqual(files["hot.py"]["hotspot_score"], 100.0)
            self.assertIn("knowledge-island-in-hotspot",
                          files["hot.py"]["risks"])
            self.assertEqual(files["hot.py"]["pattern"],
                             "knowledge-island-in-hotspot")
            # cold.py 是 island 但 score 低，不进优先清单
            self.assertTrue(files["cold.py"]["island"])
            self.assertNotIn("knowledge-island-in-hotspot",
                             files["cold.py"]["risks"])
            # shared.py 分高但非 island，不进清单
            self.assertFalse(files["shared.py"]["island"])
            self.assertEqual([f["path"] for f in r["island_in_hotspot"]],
                             ["hot.py"])

    def test_island_hotspot_churn_fallback_when_lines_unknown(self):
        text = make_log([
            ("alice@example.com", "", BASE,
             [(100, 0, "big.py"), (10, 0, "small.py")]),
        ])
        r = analyze(text)  # 无 root，行数未知 score 为 null
        files = by_path(r)
        self.assertIsNone(files["big.py"]["hotspot_score"])
        self.assertIn("churn-fallback", files["big.py"]["hotspot_basis"])
        self.assertEqual([f["path"] for f in r["island_in_hotspot"]],
                         ["big.py"])


class ExclusionAndAuthorsTest(unittest.TestCase):
    def test_merge_and_mega_excluded_counted_like_history(self):
        mega = [(1, 0, f"f{i}.py") for i in range(31)]
        text = make_log([
            ("alice@example.com", "", BASE, [(90, 0, "a.py")]),
            ("mallory@example.com", "h0 other", BASE + DAY,
             [(999, 0, "a.py")]),  # merge，排除
            ("mallory@example.com", "h1", BASE + DAY, mega),  # mega，排除
            ("bob@example.com", "h2", BASE + DAY, [(10, 0, "a.py")]),
        ])
        r = analyze(text)
        s = r["summary"]
        self.assertEqual((s["total_commits"],
                          s["merge_commits_excluded"],
                          s["mega_commits_excluded"],
                          s["analyzed_commits"]), (4, 1, 1, 2))
        f = by_path(r)["a.py"]
        self.assertEqual(f["main_author"], "alice@example.com")
        self.assertEqual(f["main_churn_share"], 0.9)
        self.assertNotIn("mallory@example.com",
                         {a["author"] for a in r["authors"]})

    def test_author_summary_table(self):
        text = make_log([
            ("alice@example.com", "", BASE,
             [(90, 0, "a.py"), (90, 0, "b.py")]),
            ("bob@example.com", "h0", BASE + 200 * DAY,
             [(10, 0, "a.py"), (60, 0, "c.py")]),
            ("alice@example.com", "h1", BASE + DAY, [(10, 0, "b.py")]),
        ])
        r = analyze(text, active_days=180)
        authors = {a["author"]: a for a in r["authors"]}
        alice, bob = authors["alice@example.com"], authors["bob@example.com"]
        self.assertEqual((alice["files_touched"],
                          alice["main_author_files"],
                          alice["island_files"], alice["commits"]),
                         (2, 2, 2, 2))
        self.assertFalse(alice["active"])
        self.assertEqual(alice["last_commit"], "2026-01-02")
        self.assertEqual((bob["files_touched"], bob["main_author_files"],
                          bob["island_files"]), (2, 1, 1))
        self.assertTrue(bob["active"])


class ValidationAndCliTest(unittest.TestCase):
    def test_invalid_params_raise(self):
        text = make_log([("a@e.c", "", BASE, [(1, 0, "a.py")])])
        for kw in ({"island_threshold": 0}, {"island_threshold": 1.5},
                   {"island_threshold": 80}, {"island_threshold": "x"},
                   {"active_days": -1}, {"active_days": 1.5},
                   {"limit": 0}, {"max_files": 0}):
            with self.assertRaises(knowledge.KnowledgeError, msg=str(kw)):
                analyze(text, **kw)

    def test_cli_illegal_params_exit_nonzero(self):
        for argv in (["knowledge", ".", "--island-threshold", "0"],
                     ["knowledge", ".", "--island-threshold", "80"],
                     ["knowledge", ".", "--island-threshold", "1.5"],
                     ["knowledge", ".", "--active-days", "-1"],
                     ["knowledge", ".", "--limit", "0"],
                     ["knowledge", ".", "--max-files", "0"]):
            with redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    cli_main(argv)
            self.assertNotEqual(cm.exception.code, 0, argv)

    def test_cli_git_log_json_and_text(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.py").write_text("x\n" * 20, encoding="utf-8")
            log = root / "history.log"
            log.write_text(make_log([
                ("alice@example.com", "", BASE, [(90, 0, "a.py")]),
                ("bob@example.com", "h0", BASE + 200 * DAY,
                 [(10, 0, "a.py")]),
            ]), encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["knowledge", str(root), "--git-log",
                               str(log), "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["summary"]["island_files"], 1)
            self.assertEqual(data["files"][0]["main_author"],
                             "alice@example.com")
            self.assertTrue(data["files"][0]["former_contributor_risk"])
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["knowledge", str(root), "--git-log",
                               str(log)])
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            for needle in ("Knowledge islands", "Island-in-hotspot",
                           "Former-contributor", "作者汇总",
                           "非 blame", "CODEOWNERS"):
                self.assertIn(needle, out)

    def test_cli_non_repo_and_missing_log_exit_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            with redirect_stderr(io.StringIO()):
                self.assertEqual(cli_main(["knowledge", td]), 2)
                self.assertEqual(
                    cli_main(["knowledge", td, "--git-log",
                              str(Path(td) / "nope.log")]), 2)


@unittest.skipUnless(GIT, "git 不可用，跳过真仓库测试")
class RealGitRepoTest(unittest.TestCase):
    def test_real_repo_island_and_former(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            def git(*args, email=None, date=None):
                env = dict(os.environ)
                if email:
                    env["GIT_AUTHOR_EMAIL"] = email
                    env["GIT_COMMITTER_EMAIL"] = email
                    env["GIT_AUTHOR_NAME"] = email.split("@")[0]
                    env["GIT_COMMITTER_NAME"] = email.split("@")[0]
                if date:
                    env["GIT_AUTHOR_DATE"] = date
                    env["GIT_COMMITTER_DATE"] = date
                subprocess.run([GIT, "-C", str(root), *args], check=True,
                               capture_output=True, text=True, env=env)

            git("init", "-q")
            git("config", "commit.gpgsign", "false")
            # alice 在 2025-01-01 写 old.py（大文件多行），之后再无提交
            (root / "old.py").write_text(
                "def f():\n    return 1\n" + "# pad\n" * 60,
                encoding="utf-8")
            git("add", "old.py")
            git("commit", "-q", "-m", "alice old",
                email="alice@example.com", date="2025-01-01T00:00:00Z")
            # bob 在 2026-01-01 改 new.py 并小改 old.py
            (root / "new.py").write_text("def g():\n    return 2\n",
                                         encoding="utf-8")
            with open(root / "old.py", "a", encoding="utf-8") as fh:
                fh.write("# bob tweak\n")
            git("add", "new.py", "old.py")
            git("commit", "-q", "-m", "bob new",
                email="bob@example.com", date="2026-01-01T00:00:00Z")

            r = knowledge.analyze_knowledge(root, active_days=180)
            files = by_path(r)
            self.assertEqual(files["old.py"]["main_author"],
                             "alice@example.com")
            self.assertTrue(files["old.py"]["island"])
            self.assertTrue(files["old.py"]["former_contributor_risk"])
            self.assertEqual(files["new.py"]["main_author"],
                             "bob@example.com")
            self.assertTrue(files["new.py"]["main_author_active"])
            self.assertEqual(r["summary"]["baseline_date"], "2026-01-01")
            # CLI 文本真跑
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli_main(["knowledge", str(root)]), 0)
            self.assertIn("Knowledge islands", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
