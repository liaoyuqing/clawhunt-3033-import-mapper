"""列名匹配：AC1 / AC2 / AC4 与匹配结果三段式输出。"""

from __future__ import annotations

import pytest

from app.imports.batch import ImportBatch, apply_override
from app.imports.mapper import (
    FieldType,
    InvalidOverride,
    Issue,
    Severity,
    TargetField,
    match_columns,
)
from app.imports.mappers.demo import DemoMapper


@pytest.fixture()
def mapper() -> DemoMapper:
    return DemoMapper()


# --- AC1：带括号说明与不带括号说明的两个表头命中同一目标字段 -------------------


def test_ac1_bracket_header_matches_same_field(mapper: DemoMapper) -> None:
    a = match_columns(["联系电话（手机）"], mapper)
    b = match_columns([" 联系电话（手机）"], mapper)
    assert a.matched == {"mobile": "联系电话（手机）"}
    assert b.matched == {"mobile": " 联系电话（手机）"}
    assert list(a.matched.values())


def test_ac1_plain_and_bracket_headers_share_one_field(mapper: DemoMapper) -> None:
    """「联系电话（手机）」与「 联系 电话 （ 手机 ）」规范化后同形，落在同一个 mobile 上。"""
    result = match_columns(["联系电话（手机）", " 联系 电话 （ 手机 ）"], mapper)
    assert result.matched == {"mobile": "联系电话（手机）"}
    assert result.duplicate_columns == [" 联系 电话 （ 手机 ）"]
    assert result.unmatched == []
    assert result.normalized[" 联系 电话 （ 手机 ）"] == result.normalized["联系电话（手机）"]
    assert any(issue.code == "duplicate_header" for issue in result.issues)
    assert not result.ok


def test_ac1_both_headers_point_to_the_same_target_field(mapper: DemoMapper) -> None:
    """两个表头归一后同形，必须落到同一个目标字段 mobile。"""
    result = match_columns(["联系电话（手机）", " 联系 电话 （ 手机 ）"], mapper)
    # 只有一个目标字段被占用，且它就是 mobile
    assert list(result.matched) == ["mobile"]
    # 两个原始表头归一后完全相同
    assert result.normalized["联系电话（手机）"] == result.normalized[" 联系 电话 （ 手机 ）"]
    # 重复的是"同一列的两种写法"，不是"没匹配上"
    assert result.unmatched == []
    assert result.duplicate_columns == [" 联系 电话 （ 手机 ）"]


def test_two_distinct_headers_on_one_target_take_the_first(mapper: DemoMapper) -> None:
    """两个**不同**写法经别名都指向 mobile 时取第一个，第二个记 warning 而不是静默覆盖。"""
    result = match_columns(["联系电话", "手机号"], mapper)
    assert result.matched == {"mobile": "联系电话"}
    # 这两个表头归一后不同，但都命中同一目标字段 -> duplicate_target，不是 duplicate_header
    assert result.unmatched == ["手机号"]
    assert result.duplicate_columns == []
    dup = [i for i in result.issues if i.code == "duplicate_target"]
    assert len(dup) == 1 and dup[0].field == "mobile"


def test_ac1_fullwidth_and_spacing_variants(mapper: DemoMapper) -> None:
    for header in ("联系电话（手机）", "联系电话(手机)", " 联系电话（手机） ", "联系电话（手机）："):
        result = match_columns([header], mapper)
        assert result.matched.get("mobile") == header, header


# --- AC2：缺必填列时 missing_required 含该字段名 -----------------------------


def test_ac2_missing_required_lists_field_name(mapper: DemoMapper) -> None:
    result = match_columns(["姓名", "邮箱"], mapper)
    assert result.missing_required == ["mobile"]
    assert result.matched == {"name": "姓名", "email": "邮箱"}
    assert result.ok is False


def test_ac2_missing_required_is_empty_when_all_present(mapper: DemoMapper) -> None:
    result = match_columns(["姓名", "手机号"], mapper)
    assert result.missing_required == []
    assert result.unmatched == []
    assert result.ok is True


def test_ac2_missing_required_reports_every_required_field(mapper: DemoMapper) -> None:
    result = match_columns(["邮箱"], mapper)
    assert result.missing_required == ["name", "mobile"]
    severities = {(i.field, i.code, i.severity) for i in result.issues}
    assert ("name", "missing_required", Severity.ERROR) in severities
    assert ("mobile", "missing_required", Severity.ERROR) in severities


def test_ac2_unknown_header_goes_to_unmatched(mapper: DemoMapper) -> None:
    result = match_columns(["姓名", "手机", "备注栏", "经办人"], mapper)
    assert result.unmatched == ["备注栏", "经办人"]
    assert result.missing_required == []


# --- AC4：批次级 mapping_override 优先于别名 -------------------------------


def test_ac4_override_beats_alias(mapper: DemoMapper) -> None:
    """别名本会把「联系电话」映射到 mobile，override 改指 name 后必须服从 override。"""
    baseline = match_columns(["联系电话", "姓名"], mapper)
    assert baseline.matched == {"mobile": "联系电话", "name": "姓名"}
    overridden = match_columns(["联系电话", "姓名"], mapper, {"联系电话": "company_name"})
    assert overridden.matched["company_name"] == "联系电话"
    assert "mobile" not in overridden.matched


def test_ac4_override_works_when_alias_absent(mapper: DemoMapper) -> None:
    assert match_columns(["业务编号"], mapper).unmatched == ["业务编号"]
    result = match_columns(["业务编号"], mapper, {"业务编号": "member_identity"})
    assert result.matched == {"member_identity": "业务编号"}
    assert result.unmatched == []


def test_ac4_override_matches_raw_name_before_normalization(mapper: DemoMapper) -> None:
    """override 的源列名按原始写法命中，规范化后也命中。"""
    result = match_columns(["联系电话（手机）"], mapper, {"联系电话（手机）": "company_name"})
    assert result.matched == {"company_name": "联系电话（手机）"}


def test_ac4_invalid_override_target_raises(mapper: DemoMapper) -> None:
    with pytest.raises(InvalidOverride, match="不存在的目标字段"):
        match_columns(["联系电话"], mapper, {"联系电话": "not_a_field"})


def test_ac4_override_with_two_sources_on_one_target_raises(mapper: DemoMapper) -> None:
    batch = ImportBatch(
        batch_id="b-override",
        source_type="demo_member_roster",
        org_id="org-demo",
        site_id="site-demo",
        headers=["联系电话", "手机号", "姓名"],
    )
    with pytest.raises(InvalidOverride, match="映射到"):
        apply_override(batch, {"联系电话": "email", "手机号": "email"}, mapper)


def test_ac4_override_written_back_to_batch(mapper: DemoMapper) -> None:
    batch = ImportBatch(
        batch_id="b-writeback",
        source_type="demo_member_roster",
        org_id="org-demo",
        site_id="site-demo",
        headers=["联系电话", "姓名", "业务编号"],
    )
    applied = apply_override(batch, {"业务编号": "member_identity"}, mapper)
    assert applied == {"业务编号": "member_identity"}
    assert batch.mapping_override == {"业务编号": "member_identity"}
    result = batch.match(mapper)
    assert result.matched["member_identity"] == "业务编号"
    assert batch.stage == "matched"


def test_ac4_batch_override_survives_repeat_match(mapper: DemoMapper) -> None:
    """写回后再跑一次匹配，结果与首次一致（可重放）。"""
    batch = ImportBatch(
        batch_id="b-replay",
        source_type="demo_member_roster",
        org_id="org-demo",
        site_id="site-demo",
        headers=["联系电话", "姓名"],
        mapping_override={"联系电话": "email"},
    )
    first = batch.match(mapper)
    second = batch.match(mapper)
    assert first.matched == second.matched
    assert first.unmatched == second.unmatched


def test_override_flag_is_reported_as_warning(mapper: DemoMapper) -> None:
    result = match_columns(["联系电话"], mapper, {"联系电话": "company_name"})
    codes = [(i.code, i.severity) for i in result.issues]
    assert ("override_applied", Severity.WARNING) in codes


# --- 三段式输出的完整性 ------------------------------------------------------


def test_every_header_lands_in_matched_or_unmatched(mapper: DemoMapper) -> None:
    headers = ["姓名", "联系电话（手机）", "邮箱", "会员身份", "所属企业", "备注", "联系人"]
    result = match_columns(headers, mapper)
    accounted = list(result.matched.values()) + result.unmatched
    assert sorted(accounted) == sorted(headers)
    assert len(accounted) == len(headers)


def test_duplicate_header_counted_once(mapper: DemoMapper) -> None:
    result = match_columns(["姓名", " 姓名 "], mapper)
    assert result.matched == {"name": "姓名"}
    assert result.duplicate_columns == [" 姓名 "]
    assert result.unmatched == []
    assert any(issue.code == "duplicate_header" for issue in result.issues)


def test_match_result_summary_counts(mapper: DemoMapper) -> None:
    result = match_columns(["姓名", "备注"], mapper)
    assert result.summary() == "matched=1 unmatched=1 duplicate=0 missing_required=1 issues=1"


def test_duplicate_columns_block_readiness_without_polluting_unmatched(mapper: DemoMapper) -> None:
    """重复列单独可观测（duplicate_columns）且仍然阻断就绪（ok 为 False）。"""
    result = match_columns(["姓名", "手机", " 手机 "], mapper)
    assert result.matched == {"name": "姓名", "mobile": "手机"}
    assert result.unmatched == []
    assert result.duplicate_columns == [" 手机 "]
    assert result.missing_required == []
    assert result.ok is False


def test_match_columns_accepts_generator(mapper: DemoMapper) -> None:
    result = match_columns((h for h in ("姓名", "手机")), mapper)
    assert result.matched == {"name": "姓名", "mobile": "手机"}


def test_match_columns_rejects_non_string_header(mapper: DemoMapper) -> None:
    with pytest.raises(TypeError, match="表头必须是字符串"):
        match_columns([123], mapper)  # type: ignore[list-item]
