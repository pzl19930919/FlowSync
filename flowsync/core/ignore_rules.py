"""全局忽略规则与项目级忽略规则（.gitignore 语法）。"""

from __future__ import annotations

from pathspec import GitIgnoreSpec


class IgnoreRuleError(ValueError):
    pass


def normalize_rel(rel_path: str) -> str:
    """转换为 / 分隔、无首尾斜杠、无重复斜杠的相对路径。"""
    p = rel_path.replace("\\", "/")
    while "//" in p:
        p = p.replace("//", "/")
    while p.startswith("./"):
        p = p[2:]
    return p.strip("/")


class IgnoreMatcher:
    """将全局规则与项目规则合并为一个 gitignore 匹配器。

    项目规则追加在全局规则之后，因此项目内可以用 !pattern 取消全局规则的忽略。
    """

    def __init__(self, global_rules: str = "", project_rules: str = ""):
        lines: list[str] = []
        if global_rules:
            lines.extend(global_rules.splitlines())
        if project_rules:
            lines.append("")
            lines.extend(project_rules.splitlines())
        try:
            self._spec = GitIgnoreSpec.from_lines(lines)
        except Exception as exc:  # 非法模式不阻止监听启动，退化为仅使用有效行
            raise IgnoreRuleError(f"忽略规则格式有误：{exc}") from exc

    def _match(self, path: str) -> bool:
        try:
            return bool(self._spec.match_file(path))
        except Exception:
            return False

    def is_ignored(self, rel_path: str, is_dir: bool = False) -> bool:
        p = normalize_rel(rel_path)
        if not p:
            return False
        # 与 git 语义一致：父目录已被忽略时，子文件无法再通过 ! 重新包含
        parts = p.split("/")
        for i in range(1, len(parts)):
            if self._match("/".join(parts[:i]) + "/"):
                return True
        if is_dir:
            return self._match(p + "/")
        return self._match(p)


def validate_rules(*rule_texts: str) -> str | None:
    """校验规则是否可解析；返回错误信息或 None。"""
    lines: list[str] = []
    for text in rule_texts:
        lines.extend((text or "").splitlines())
    try:
        GitIgnoreSpec.from_lines(lines)
        return None
    except Exception as exc:
        return str(exc)
