"""CODEOWNERS 解析/覆盖分析测试（2026-12-30）：位置优先级、最后
匹配胜出、显式无人、pattern 语义（*.js 任意层级、/docs/ 与 docs/*
区别、apps/ 任意层级、**、锚定）、注释/内联注释、!/[ ] 不支持
警告、dead/shadowed 规则、覆盖率、knowledge 交叉 owner-mismatch、
CLI json/文本/无文件报错、临时目录真跑。
"""
import io, json, sys, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graphcore import codeowners
from graphcore.cli import main as cli_main

BASE = 1_767_225_600  # 2026-01-01 UTC


def owners_of(text, path):
    rule, _hits = codeowners.match_owners(
        codeowners.parse_codeowners(text)["rules"], path)
    return None if rule is None else rule.owners


def make_repo(td, files, codeowners_text=None, location="CODEOWNERS"):
    root = Path(td)
    for rel in files:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n", encoding="utf-8")
    if codeowners_text is not None:
        p = root / location
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(codeowners_text, encoding="utf-8")
    return root


def make_log(commits):
    out = []
    for i, (author, files) in enumerate(commits):
        out.append(f"commit\th{i}\t{author}\t\t{BASE + i * 86400}")
        for added, deleted, path in files:
            out.append(f"{added}\t{deleted}\t{path}")
        out.append("")
    return "\n".join(out)


class PatternSemanticsTest(unittest.TestCase):
    def test_last_match_wins_no_merge(self):
        text = "* @all\n*.js @js\n"
        self.assertEqual(owners_of(text, "a/b.js"), ["@js"])
        self.assertEqual(owners_of(text, "a/b.py"), ["@all"])

    def test_no_owners_is_explicit_no_owner(self):
        text = "* @all\n*.md\n"
        self.assertEqual(owners_of(text, "README.md"), [])
        self.assertEqual(owners_of(text, "a.py"), ["@all"])

    def test_star_js_any_level(self):
        self.assertEqual(owners_of("*.js @js\n", "x/y/z.js"), ["@js"])
        self.assertEqual(owners_of("*.js @js\n", "z.js"), ["@js"])
        self.assertIsNone(owners_of("*.js @js\n", "x/y/z.jsx"))

    def test_root_docs_vs_docs_star(self):
        self.assertEqual(owners_of("/docs/ @d\n", "docs/a/b.md"), ["@d"])
        self.assertIsNone(owners_of("/docs/ @d\n", "sub/docs/a.md"))
        self.assertEqual(owners_of("docs/* @d\n", "docs/a.md"), ["@d"])
        # docs/* 只直接子项，不向下钻子目录
        self.assertIsNone(owners_of("docs/* @d\n", "docs/sub/a.md"))

    def test_apps_dir_any_level(self):
        self.assertEqual(owners_of("apps/ @a\n", "x/y/apps/z.py"), ["@a"])
        self.assertEqual(owners_of("apps/ @a\n", "apps/z.py"), ["@a"])
        self.assertIsNone(owners_of("apps/ @a\n", "x/apps2/z.py"))

    def test_double_star(self):
        self.assertEqual(owners_of("**/logs @l\n", "a/b/logs/x.txt"),
                         ["@l"])
        self.assertEqual(owners_of("**/logs @l\n", "logs/x.txt"), ["@l"])
        self.assertEqual(owners_of("a/**/b.py @x\n", "a/b.py"), ["@x"])
        self.assertEqual(owners_of("a/**/b.py @x\n", "a/m/n/b.py"),
                         ["@x"])
        self.assertEqual(owners_of("src/** @s\n", "src/a/b.py"), ["@s"])
        self.assertEqual(owners_of("** @all\n", "a/b/c"), ["@all"])

    def test_middle_slash_anchored_and_question_mark(self):
        self.assertEqual(owners_of("src/*.py @s\n", "src/a.py"), ["@s"])
        self.assertIsNone(owners_of("src/*.py @s\n", "src/sub/a.py"))
        self.assertIsNone(owners_of("src/*.py @s\n", "x/src/a.py"))
        self.assertEqual(owners_of("foo?.py @q\n", "a/food.py"), ["@q"])
        self.assertIsNone(owners_of("foo?.py @q\n", "a/foo.py"))

    def test_case_sensitive(self):
        self.assertIsNone(owners_of("*.JS @u\n", "a.js"))
        self.assertEqual(owners_of("*.JS @u\n", "a.JS"), ["@u"])

    def test_comments_and_inline_comments(self):
        text = ("# 注释行\n\n*.js @js # 前端负责\n"
                "#*.py @py\n*.py @py-team\n")
        parsed = codeowners.parse_codeowners(text)
        self.assertEqual(parsed["comment_lines"], 2)
        self.assertEqual(parsed["blank_lines"], 1)
        self.assertEqual(owners_of(text, "a.js"), ["@js"])
        self.assertEqual(owners_of(text, "a.py"), ["@py-team"])

    def test_unsupported_negation_and_brackets_warn_not_match(self):
        text = "* @all\n!important.py @x\n*.[jp]s @y\n\\#hash @z\n"
        parsed = codeowners.parse_codeowners(text)
        self.assertEqual(len(parsed["warnings"]), 3)
        reasons = " ".join(w["reason"] for w in parsed["warnings"])
        self.assertIn("! 否定", reasons)
        self.assertIn("[ ]", reasons)
        # 不支持规则不参与匹配，important.py 仍归 @all，不被静默误匹配
        self.assertEqual(owners_of(text, "important.py"), ["@all"])
        self.assertEqual(owners_of(text, "a.js"), ["@all"])

    def test_bad_owner_line_counted_and_skipped(self):
        text = "*.py not-an-owner\n*.js @js\n"
        parsed = codeowners.parse_codeowners(text)
        self.assertEqual(len(parsed["bad_lines"]), 1)
        self.assertIsNone(owners_of(text, "a.py"))
        self.assertEqual(owners_of(text, "a.js"), ["@js"])

    def test_owner_kinds(self):
        self.assertEqual(codeowners.owner_kind("@alice"), "user")
        self.assertEqual(codeowners.owner_kind("@org/team"), "team")
        self.assertEqual(codeowners.owner_kind("a@b.com"), "email")
        self.assertEqual(codeowners.owner_kind("alice"), "invalid")


class DiscoveryAndCoverageTest(unittest.TestCase):
    def test_location_priority_only_first_used(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_repo(td, ["a.py"], "* @root\n")
            (root / ".github").mkdir()
            (root / ".github/CODEOWNERS").write_text(
                "* @github\n", encoding="utf-8")
            (root / "docs").mkdir()
            (root / "docs/CODEOWNERS").write_text(
                "* @docs\n", encoding="utf-8")
            r = codeowners.analyze_codeowners(root)
            self.assertEqual(r["source"]["discovered_as"],
                             ".github/CODEOWNERS")
            a = {f["path"]: f for f in r["files"]}["a.py"]
            self.assertEqual(a["owners"], ["@github"])

    def test_docs_location_used_when_only_one(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_repo(td, ["a.py"], "* @docs\n",
                             location="docs/CODEOWNERS")
            r = codeowners.analyze_codeowners(root)
            self.assertEqual(r["source"]["discovered_as"],
                             "docs/CODEOWNERS")

    def test_no_codeowners_honest_error(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_repo(td, ["a.py"])
            with self.assertRaises(codeowners.CodeownersError):
                codeowners.analyze_codeowners(root)
            with self.assertRaises(codeowners.CodeownersError):
                codeowners.analyze_codeowners(
                    root, codeowners_file=root / "nope")
            with self.assertRaises(codeowners.CodeownersError):
                codeowners.analyze_codeowners(root, limit=0)

    def test_coverage_dead_and_shadowed(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_repo(
                td, ["a.py", "b.js", "README.md", "docs/guide.md"],
                "*.py @py\n"          # 被末尾 * 完全遮蔽
                "*.rs @rust\n"        # dead：无 .rs 文件
                "*.md\n"              # 显式无人（也被 * 遮蔽）
                "* @all\n"
                "docs/ @docs\n")
            r = codeowners.analyze_codeowners(root, limit=50)
            s = r["summary"]
            # 文件含 CODEOWNERS 自身：5 个；docs/guide.md 归 @docs，
            # 其余 4 个归 @all（*.md 显式无人被 * 覆盖）
            self.assertEqual(s["files_total"], 5)
            self.assertEqual(s["owned_files"], 5)
            self.assertEqual(s["owned_ratio"], 1.0)
            self.assertEqual(s["explicit_no_owner_files"], 0)
            self.assertEqual(s["unmatched_files"], 0)
            self.assertEqual([d["pattern"] for d in r["dead_rules"]],
                             ["*.rs"])
            shadowed = {d["pattern"] for d in r["shadowed_rules"]}
            self.assertEqual(shadowed, {"*.py", "*.md"})
            owners = {o["owner"]: o["files"] for o in r["owners"]}
            self.assertEqual(owners, {"@all": 4, "@docs": 1})

    def test_coverage_three_way_split(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_repo(
                td, ["a.py", "b.md", "c.txt"],
                "*.py @py\n*.md\n")
            r = codeowners.analyze_codeowners(root, limit=50)
            s = r["summary"]
            self.assertEqual(s["files_total"], 4)  # 含 CODEOWNERS
            self.assertEqual(s["owned_files"], 1)
            self.assertEqual(s["explicit_no_owner_files"], 1)
            self.assertEqual(s["unmatched_files"], 2)  # c.txt + CODEOWNERS
            self.assertEqual(s["owned_ratio"], 0.25)
            by = {f["path"]: f for f in r["files"]}
            self.assertEqual(by["b.md"]["status"], "explicit-no-owner")
            self.assertEqual(by["b.md"]["rule_line_no"], 2)
            self.assertEqual(by["c.txt"]["status"], "unmatched")
            self.assertIsNone(by["c.txt"]["rule_line_no"])


class KnowledgeCrossTest(unittest.TestCase):
    def test_owner_mismatch_string_compare_and_team_not_judged(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_repo(
                td, ["a.py", "b.py", "c.py", "d.py"],
                "a.py alice@example.com\n"
                "b.py bob@example.com\n"
                "c.py @org/team\n"
                "d.py @dave\n")
            log = Path(td) / "history.log"
            log.write_text(make_log([
                ("alice@example.com", [(10, 0, "a.py")]),
                ("alice@example.com", [(10, 0, "b.py")]),
                ("alice@example.com", [(10, 0, "c.py")]),
                ("alice@example.com", [(10, 0, "d.py")]),
                ("alice@example.com", [(10, 0, "e.py")]),  # 无规则
            ]), encoding="utf-8")
            r = codeowners.analyze_codeowners(root, git_log=log, limit=50)
            self.assertEqual(r["summary"]["files_total"], 5)
            cross = r["cross_knowledge"]
            self.assertEqual(cross["main_author_is_email_owner"], 1)
            self.assertEqual(cross["team_owner_not_judged"], 1)
            self.assertEqual(cross["no_owner_with_main_author"], 1)
            mismatch = {m["path"]: m for m in cross["owner_mismatch"]}
            self.assertEqual(set(mismatch), {"b.py", "d.py"})
            self.assertTrue(mismatch["b.py"]["basis"].startswith("email"))
            self.assertTrue(mismatch["d.py"]["basis"].startswith("only-"))
            self.assertEqual(cross["mismatch_only_at_user"], 1)


class CliTest(unittest.TestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli_main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_cli_json_and_text_temp_repo(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_repo(td, ["src/app.js", "src/main.py"],
                             "* @all\n*.js @js # 前端\n")
            code, out, _ = self.run_cli(
                ["codeowners", str(root), "--json", "--limit", "50"])
            self.assertEqual(code, 0)
            data = json.loads(out)
            by = {f["path"]: f for f in data["files"]}
            self.assertEqual(by["src/app.js"]["owners"], ["@js"])
            self.assertEqual(by["src/app.js"]["rule_line_no"], 2)
            self.assertEqual(by["src/main.py"]["owners"], ["@all"])
            code, out, _ = self.run_cli(["codeowners", str(root)])
            self.assertEqual(code, 0)
            self.assertIn("有主", out)
            self.assertIn("Dead rules", out)

    def test_cli_no_codeowners_exit_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_repo(td, ["a.py"])
            code, _out, err = self.run_cli(["codeowners", str(root)])
            self.assertNotEqual(code, 0)
            self.assertIn("没找到 CODEOWNERS", err)

    def test_cli_invalid_limit_exit_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_repo(td, ["a.py"], "* @all\n")
            with self.assertRaises(SystemExit) as ctx:
                with redirect_stderr(io.StringIO()):
                    cli_main(["codeowners", str(root), "--limit", "0"])
            self.assertNotEqual(ctx.exception.code, 0)

    def test_cli_explicit_codeowners_and_git_log(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_repo(td, ["a.py"])
            co = Path(td) / "owners.txt"
            co.write_text("*.py alice@example.com\n", encoding="utf-8")
            log = Path(td) / "history.log"
            log.write_text(make_log([
                ("bob@example.com", [(5, 0, "a.py")])]),
                encoding="utf-8")
            code, out, _ = self.run_cli(
                ["codeowners", str(root), "--codeowners", str(co),
                 "--git-log", str(log), "--json"])
            self.assertEqual(code, 0)
            data = json.loads(out)
            self.assertEqual(data["source"]["discovered_as"], "explicit")
            self.assertEqual(
                data["cross_knowledge"]["owner_mismatch_total"], 1)


if __name__ == "__main__":
    unittest.main()
