from __future__ import annotations

from flowsync.core.ignore_rules import IgnoreMatcher, normalize_rel, validate_rules
from flowsync.core.models import DEFAULT_GLOBAL_IGNORE


def test_default_rules_and_normalize():
    m = IgnoreMatcher(DEFAULT_GLOBAL_IGNORE, "")
    assert m.is_ignored("Thumbs.db")
    assert m.is_ignored("sub/dir/desktop.ini")
    assert m.is_ignored("a.tmp")
    assert m.is_ignored("logs/app.temp")
    assert m.is_ignored("~$report.docx")
    assert not m.is_ignored("report.txt")
    assert not m.is_ignored("src/main.py")
    assert normalize_rel(r".\src\app.py") == "src/app.py"
    assert normalize_rel("/logs/a.txt") == "logs/a.txt"
    assert validate_rules("*.log\nbuild/\n!keep.log") is None


def test_global_then_project_negation():
    m = IgnoreMatcher("*.log\n*.bak\n", "!keep.log\n")
    assert m.is_ignored("a.log")
    assert m.is_ignored("sub/a.log")
    assert m.is_ignored("x.bak")
    assert not m.is_ignored("keep.log")
    assert not m.is_ignored("sub/keep.log")


def test_project_rules_independent_from_global():
    global_rules = "*.log\n"
    p1 = IgnoreMatcher(global_rules, "build/\ncache/\n")
    p2 = IgnoreMatcher(global_rules, "*.tmp\nnode_modules/\n")
    assert p1.is_ignored("build/a.js")
    assert not p1.is_ignored("node_modules/a.js")
    assert p2.is_ignored("node_modules/x/y.js")
    assert not p2.is_ignored("build/a.js")


def test_directory_patterns_and_anchoring():
    m = IgnoreMatcher("build/\n/logs/\n/data\n*.min.js\n", "")
    # 目录事件（带尾部 /）
    assert m.is_ignored("build", is_dir=True)
    assert m.is_ignored("sub/build", is_dir=True)
    assert m.is_ignored("build", is_dir=False) is False  # 仅目录规则不匹配同名文件
    # 目录内文件
    assert m.is_ignored("build/app.js")
    assert m.is_ignored("sub/build/x/y.bin")
    # 根目录锚定
    assert m.is_ignored("logs/a.txt")
    assert not m.is_ignored("sub/logs/a.txt")
    # 无斜杠结尾规则匹配文件与目录
    assert m.is_ignored("data")
    assert not m.is_ignored("sub/data", is_dir=True)  # /data 仅锚定根目录
    assert IgnoreMatcher("data\n", "").is_ignored("sub/data", is_dir=True)
    assert IgnoreMatcher("data\n", "").is_ignored("a/b/data/c.txt")
    assert m.is_ignored("assets/app.min.js")


def test_comments_blank_lines_and_trailing_spaces():
    m = IgnoreMatcher("# comment\n\n   \n*.log\n", "# project comment\n!app.log\n")
    assert m.is_ignored("x.log")
    assert not m.is_ignored("app.log")
    assert not m.is_ignored("comment")


def test_ignored_parent_cannot_reinclude_child_per_git_semantics():
    m = IgnoreMatcher("build/\n!build/keep.txt\n", "")
    assert m.is_ignored("build/keep.txt")
