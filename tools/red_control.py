"""反向对照：在临时副本里真的把实现改坏，跑真实 pytest 看断言是否变红。

做法：把 app / tests / README 复制到临时目录 -> 对源码做一处最小破坏 -> 真跑 pytest ->
捕获真实失败输出与退出码 -> 丢弃副本。五处破坏分别对应 AC1..AC5；全红说明检查抓得住。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def child_env(root: Path) -> dict[str, str]:
    """继承父进程环境（Windows 下缺 SystemRoot 会直接起不来），只覆盖编码与导入根。"""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = str(root)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env

ROOT = Path(__file__).resolve().parents[1]
COPY = ("app", "tests", "tools", "README.md", "pyproject.toml", "requirements-dev.txt")

MUTATIONS = [
    (
        "AC1",
        "把五步规范化退化成只去首尾空格",
        "app/imports/mapper.py",
        "    return text.lower()\n",
        "    return str(raw).strip()\n",
        "tests/test_match_columns.py::test_ac1_bracket_header_matches_same_field",
    ),
    (
        "AC2",
        "让 missing_required 永远为空",
        "app/imports/mapper.py",
        "        if item.required and item.name not in result.matched:",
        "        if False and item.required:",
        "tests/test_match_columns.py::test_ac2_missing_required_lists_field_name",
    ),
    (
        "AC3",
        "去掉注册表的重复登记检查",
        "app/imports/mapper.py",
        "    existing = _REGISTRY.get(source_type)",
        "    existing = None",
        "tests/test_registry.py::test_ac3_duplicate_registration_raises",
    ),
    (
        "AC4",
        "让别名永远压过批次级 override",
        "app/imports/mapper.py",
        "        target = exact_override.get(raw_header.strip()) or normalized_override.get(normalized)",
        "        target = None",
        "tests/test_match_columns.py::test_ac4_override_beats_alias",
    ),
    (
        "AC5",
        "往 README 步骤里注入第 11 条",
        "README.md",
        "\n## 列名匹配与批次覆盖\n",
        "\n11. 注入的第 11 条步骤。\n\n## 列名匹配与批次覆盖\n",
        "tests/test_readme_steps.py::test_ac5_steps_within_ten_lines",
    ),
    (
        "AC1",
        "把重复列又塞回 unmatched",
        "app/imports/mapper.py",
        "            result.duplicate_columns.append(raw_header)\n",
        "            result.unmatched.append(raw_header)\n",
        "tests/test_match_columns.py::test_ac1_plain_and_bracket_headers_share_one_field",
    ),
    (
        "AC1-就绪",
        "把 duplicate_columns 从 ok 的判定里去掉",
        "app/imports/mapper.py",
        "        return not self.unmatched and not self.missing_required and not self.duplicate_columns\n",
        "        return not self.unmatched and not self.missing_required\n",
        "tests/test_match_columns.py::test_duplicate_columns_block_readiness_without_polluting_unmatched",
    ),
]


def stage(tmp: Path) -> None:
    for name in COPY:
        source = ROOT / name
        target = tmp / name
        if source.is_dir():
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        else:
            shutil.copy2(source, target)


def run(tmp: Path, node: str) -> tuple[int, str]:
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", node, "-q", "--no-header", "-p", "no:cacheprovider"],
        cwd=str(tmp),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=child_env(tmp),
    )
    return completed.returncode, (completed.stdout or "") + (completed.stderr or "")


def main() -> int:
    print("反向对照：改坏实现后跑真实 pytest，确认对应 AC 用例会红")
    print("=" * 78)
    captured = 0
    for ac, title, rel, old, new, node in MUTATIONS:
        with tempfile.TemporaryDirectory(prefix="rc3033-") as tmpdir:
            tmp = Path(tmpdir)
            stage(tmp)
            target = tmp / rel
            text = target.read_text(encoding="utf-8")
            if old not in text:
                print(f"[跳过] {ac} 注入点已变化，无法应用破坏：{rel}")
                continue
            target.write_text(text.replace(old, new, 1), encoding="utf-8")
            code, output = run(tmp, node)
            # 断言型失败包括 assert 失败、pytest.raises 未抛（DID NOT RAISE）、取值失败（KeyError）
            markers = ("AssertionError", "DID NOT RAISE", "KeyError", "Failed:")
            assertion_failed = any(marker in output for marker in markers)
            tail = [line.strip() for line in output.splitlines() if line.strip()][-8:]
            print(f"[{ac}] 破坏：{title}（{rel}）")
            print(f"       命令：python -m pytest {node} -q   EXIT={code}   断言失败={assertion_failed}")
            for line in tail:
                print("       " + line)
            if code != 0 and assertion_failed:
                captured += 1
                print(f"[变红 OK] {ac} 断言失败，说明检查抓得住")
            else:
                print(f"[未变红 BAD] {ac} 改坏后没有出现断言失败（EXIT={code}），检查失效")
            print("-" * 78)
    print(f"变红 AC 数：{captured} / {len(MUTATIONS)}")
    return 0 if captured == len(MUTATIONS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
