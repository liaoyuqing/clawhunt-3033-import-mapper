"""AC5：README「新增一个映射器」一节为编号列表且不超过 10 条。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.imports.mappers.demo import DemoMapper

README = Path(__file__).resolve().parents[1] / "README.md"
SECTION_TITLE = "## 新增一个映射器"
NUMBERED = re.compile(r"^\d+\.\s+\S")


def readme_text() -> str:
    assert README.is_file(), f"缺少 README：{README}"
    return README.read_text(encoding="utf-8")


def mapper_steps(text: str) -> list[str]:
    """取「## 新增一个映射器」到下一个二级标题之间的编号条目。"""
    lines = text.splitlines()
    try:
        start = next(index for index, line in enumerate(lines) if line.strip() == SECTION_TITLE)
    except StopIteration:  # pragma: no cover - 说明章节被改名
        raise AssertionError(f"README 缺少章节标题 {SECTION_TITLE!r}") from None
    collected: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        if NUMBERED.match(line.strip()):
            collected.append(line.strip())
    return collected


def test_ac5_section_exists() -> None:
    assert SECTION_TITLE in readme_text()


def test_ac5_steps_are_numbered_list() -> None:
    steps = mapper_steps(readme_text())
    assert steps, "「新增一个映射器」一节没有编号条目"
    assert [int(item.split(".", 1)[0]) for item in steps] == list(range(1, len(steps) + 1))


def test_ac5_steps_within_ten_lines() -> None:
    steps = mapper_steps(readme_text())
    assert len(steps) <= 10, f"新增映射器步骤为 {len(steps)} 条，超过 10 条上限"


def test_ac5_steps_mention_key_contract_points() -> None:
    """步骤必须实际提到契约要点，避免用空话凑行数。"""
    joined = "\n".join(mapper_steps(readme_text()))
    for keyword in ("source_type", "target_fields", "column_aliases", "map_row", "clean", "validate"):
        assert keyword in joined, f"步骤里没有提到 {keyword}"


def test_ac5_reverse_control_eleven_steps_is_rejected() -> None:
    """反向对照：故意造 11 条，证明检查真的会变红而不是永远绿。"""
    ten = "\n".join(f"{i}. 步骤 {i}" for i in range(1, 11))
    eleven = "\n".join(f"{i}. 步骤 {i}" for i in range(1, 12))
    sample_ten = f"## 前置\n\n{SECTION_TITLE}\n\n{ten}\n\n## 后续\n"
    sample_eleven = f"## 前置\n\n{SECTION_TITLE}\n\n{eleven}\n\n## 后续\n"
    assert len(mapper_steps(sample_ten)) == 10
    assert len(mapper_steps(sample_eleven)) == 11
    assert len(mapper_steps(sample_eleven)) > 10


def test_ac5_demo_mapper_registered_and_usable() -> None:
    """AC5 的第二个要求：DemoMapper 测试通过，且它是可直接取用的样例。"""
    from app.imports.mapper import get_mapper

    mapper = get_mapper("demo_member_roster")
    assert isinstance(mapper, DemoMapper)
    assert mapper.check_coverage() == []
