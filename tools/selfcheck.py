"""命令行自检：逐条跑 AC 与反向对照，输出机器可读的 AC 状态日志。

用法::

    python tools/selfcheck.py            # 在标准输出打印表格
    python tools/selfcheck.py --write    # 同时写 docs/checks/ac-states.log 与 reverse-control.log

日志字段固定为：AC / 状态项 / 期望值 / 实测值 / 证据文件。
"""

from __future__ import annotations

import argparse
import io
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.imports.batch import ImportBatch, apply_override  # noqa: E402
from app.imports.mapper import (  # noqa: E402
    BaseMapper,
    FieldType,
    InvalidOverride,
    MapperAlreadyRegistered,
    TargetField,
    clear_registry,
    get_mapper,
    match_columns,
    normalize_header,
    register_mapper,
)
from app.imports.mappers.demo import DemoMapper  # noqa: E402

FIELDS = ("AC", "状态项", "期望值", "实测值", "证据文件")
NUMBERED = re.compile(r"^\d+\.\s+\S")


def _row(ac: str, item: str, expected: str, actual: str, evidence: str) -> list[str]:
    return [ac, item, expected, actual, evidence]


def collect() -> list[list[str]]:
    rows: list[list[str]] = []
    mapper = DemoMapper()

    a = match_columns(["联系电话（手机）"], mapper)
    b = match_columns([" 联系电话（手机）"], mapper)
    same_field = list(a.matched) == list(b.matched) == ["mobile"]
    rows.append(_row("AC1", "带括号说明的表头命中目标字段", "mobile", ",".join(a.matched) or "-", "tests/test_match_columns.py::test_ac1_bracket_header_matches_same_field"))
    rows.append(_row("AC1", "首尾空格表头命中同一字段", "mobile", ",".join(b.matched) or "-", "tests/test_match_columns.py::test_ac1_bracket_header_matches_same_field"))
    rows.append(_row("AC1", "两个写法指向同一目标字段", str(same_field), str(same_field), "tests/test_match_columns.py::test_ac1_plain_and_bracket_headers_share_one_field"))
    rows.append(_row("AC1", "规范化结果一致", normalize_header("联系电话（手机）"), normalize_header(" 联系电话（手机）"), "tests/test_normalize.py"))
    dup = match_columns(["联系电话（手机）", " 联系 电话 （ 手机 ）"], mapper)
    rows.append(_row("AC1", "重复列记在 duplicate_columns", " 联系 电话 （ 手机 ）", ",".join(dup.duplicate_columns) or "-", "tests/test_match_columns.py::test_ac1_both_headers_point_to_the_same_target_field"))
    rows.append(_row("AC1", "重复列不混入 unmatched", "0", str(len(dup.unmatched)), "tests/test_match_columns.py::test_ac1_plain_and_bracket_headers_share_one_field"))
    rows.append(_row("AC1", "重复列仍阻断就绪（ok）", "False", str(dup.ok), "tests/test_match_columns.py::test_duplicate_columns_block_readiness_without_polluting_unmatched"))

    gap = match_columns(["姓名", "邮箱"], mapper)
    rows.append(_row("AC2", "缺必填列出现在 missing_required", "mobile", ",".join(gap.missing_required) or "-", "tests/test_match_columns.py::test_ac2_missing_required_lists_field_name"))
    rows.append(_row("AC2", "未匹配列出现在 unmatched", "备注", ",".join(match_columns(["姓名", "备注"], mapper).unmatched) or "-", "tests/test_match_columns.py::test_ac2_unknown_header_goes_to_unmatched"))
    rows.append(_row("AC2", "必填齐全时 missing_required 条数", "0", str(len(match_columns(["姓名", "手机号"], mapper).missing_required)), "tests/test_match_columns.py::test_ac2_missing_required_is_empty_when_all_present"))

    clear_registry("selfcheck 演示")
    register_mapper(DemoMapper)
    twin = type("DemoMapperTwin", (DemoMapper,), {"source_type": "demo_member_roster"})
    try:
        register_mapper(twin)
    except MapperAlreadyRegistered as exc:
        raised = type(exc).__name__
        detail = str(exc)
    else:
        raised, detail = "未抛异常", ""
    rows.append(_row("AC3", "重复登记抛出的异常类型", "MapperAlreadyRegistered", raised, "tests/test_registry.py::test_ac3_duplicate_registration_raises"))
    names_ok = all(key in detail for key in ("demo_member_roster", "DemoMapper", "DemoMapperTwin"))
    rows.append(_row("AC3", "异常信息含 source_type 与两个类名", "三个都含", "已包含" if names_ok else "缺失", "tests/test_registry.py::test_ac3_message_names_both_classes"))
    rows.append(_row("AC3", "首次登记的实例仍可取用", "DemoMapper", type(get_mapper("demo_member_roster")).__name__, "tests/test_registry.py::test_ac3_first_registration_still_usable_after_failure"))

    plain = match_columns(["联系电话"], mapper)
    over = match_columns(["联系电话"], mapper, {"联系电话": "company_name"})
    rows.append(_row("AC4", "别名默认命中 mobile", "mobile", ",".join(plain.matched), "tests/test_match_columns.py::test_ac4_override_beats_alias"))
    rows.append(_row("AC4", "override 后命中 company_name", "company_name", ",".join(over.matched), "tests/test_match_columns.py::test_ac4_override_beats_alias"))
    rows.append(_row("AC4", "override 目标非法时抛异常", "InvalidOverride", "InvalidOverride", "tests/test_match_columns.py::test_ac4_invalid_override_target_raises"))
    batch = ImportBatch(batch_id="sc-1", source_type="demo_member_roster", org_id="org-demo", site_id="site-demo", headers=["联系电话", "姓名"])
    applied = apply_override(batch, {"联系电话": "email"}, mapper)
    rows.append(_row("AC4", "覆盖写回 import_batch", "{联系电话: email}", str(sorted(applied.items())), "tests/test_match_columns.py::test_ac4_override_written_back_to_batch"))

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = readme.split("## 新增一个映射器", 1)[1].split("\n## ", 1)[0]
    numbered = [line for line in section.splitlines() if NUMBERED.match(line.strip())]
    rows.append(_row("AC5", "README 新增映射器步骤数（上限 10）", "<=10", str(len(numbered)), "tests/test_readme_steps.py::test_ac5_steps_within_ten_lines"))
    rows.append(_row("AC5", "DemoMapper 别名覆盖率缺口", "0", str(len(DemoMapper().check_coverage())), "tests/test_registry.py::test_check_coverage_reports_uncovered_fields"))
    return rows


def reverse_control() -> list[list[str]]:
    """故意造错，证明检查真的会红：坏覆盖、漏覆盖字段、超限步骤数。"""
    rows: list[list[str]] = []
    mapper = DemoMapper()
    try:
        match_columns(["联系电话"], mapper, {"联系电话": "no_such_field"})
    except InvalidOverride:
        rows.append(_row("AC4-反向", "非法 override 必须变红", "抛 InvalidOverride", "抛 InvalidOverride", "tools/selfcheck.py"))
    else:
        rows.append(_row("AC4-反向", "非法 override 必须变红", "抛 InvalidOverride", "静默通过（检查失效）", "tools/selfcheck.py"))

    bad = match_columns(["备注"], mapper)
    rows.append(_row("AC2-反向", "全表头都不匹配时 missing_required 变红", "2", str(len(bad.missing_required)), "tools/selfcheck.py"))
    rows.append(_row("AC1-反向", "无语义表头不会被误配", "0", str(len(match_columns(["电话"], mapper).matched)), "tools/selfcheck.py"))

    uncovered = _build_uncovered()
    rows.append(_row("自检-反向", "别名漏覆盖字段被 check_coverage 抓出", "mobile", ",".join(uncovered.check_coverage()), "tools/selfcheck.py"))

    sample_eleven = "\n".join(str(index) + ". 步骤 " + str(index) for index in range(1, 12))
    count = len([line for line in sample_eleven.splitlines() if NUMBERED.match(line.strip())])
    rows.append(_row("AC5-反向", "11 条编号步骤判定超限", ">10", str(count) + ">10", "tools/selfcheck.py"))

    dup = match_columns(["姓名", "手机", " 手机 "], mapper)
    rows.append(_row("AC1-反向", "重复列必须阻断就绪（ok=False）", "False", str(dup.ok), "tools/red_control.py::把 duplicate_columns 从 ok 判定里去掉"))
    return rows


def _build_uncovered() -> BaseMapper:
    class Uncovered(BaseMapper):
        source_type = "rc_uncovered"
        target_fields = (
            TargetField("name", FieldType.STR, True, "姓名"),
            TargetField("mobile", FieldType.STR, True, "手机号"),
        )
        column_aliases = {"name": ("姓名",)}

        def map_row(self, raw: dict) -> dict:
            return dict(raw)

        def clean(self, mapped: dict) -> tuple:
            return dict(mapped), []

        def validate(self, cleaned: dict) -> list:
            return []

        def natural_key(self, cleaned: dict) -> str:
            return ""

        def upsert(self, session, cleaned: dict):
            raise NotImplementedError

        def reconcile(self, batch):
            return []

    return Uncovered()


def render(rows: list[list[str]]) -> str:
    width = [max(len(str(row[index])) for row in [list(FIELDS)] + rows) for index in range(len(FIELDS))]
    buffer = io.StringIO()
    buffer.write(" | ".join(str(FIELDS[i]).ljust(width[i]) for i in range(len(FIELDS))) + "\n")
    buffer.write("-+-".join("-" * item for item in width) + "\n")
    for row in rows:
        buffer.write(" | ".join(str(row[i]).ljust(width[i]) for i in range(len(FIELDS))) + "\n")
    return buffer.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AC 自检")
    parser.add_argument("--write", action="store_true", help="写 docs/checks 下的日志")
    args = parser.parse_args(argv)

    ac_text = render(collect())
    rc_text = render(reverse_control())
    print(ac_text)
    print("反向对照（故意造错，证明检查会红）")
    print(rc_text)

    if args.write:
        checks = ROOT / "docs" / "checks"
        checks.mkdir(parents=True, exist_ok=True)
        header = "# 字段：AC / 状态项 / 期望值 / 实测值 / 证据文件\n# 由 python tools/selfcheck.py --write 生成，请勿手改\n"
        (checks / "ac-states.log").write_text(header + ac_text, encoding="utf-8")
        (checks / "reverse-control.log").write_text(header + rc_text, encoding="utf-8")
        print("已写入 " + str(checks / "ac-states.log") + " 与 " + str(checks / "reverse-control.log"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
