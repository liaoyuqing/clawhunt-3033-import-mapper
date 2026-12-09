"""五步表头规范化的单元用例。"""

from __future__ import annotations

import pytest

from app.imports.mapper import FieldType, TargetField, normalize_header


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("联系电话", "联系电话"),
        ("  联系电话  ", "联系电话"),
        ("\u3000联系电话\u3000", "联系电话"),
        ("联系电话（手机）", "联系电话"),
        ("联系电话(手机)", "联系电话"),
        ("联系电话（手机号码）", "联系电话"),
        ("联系电话[备用]", "联系电话"),
        ("联系电话<旧系统>", "联系电话"),
        ("联系电话【备用】", "联系电话"),
        ("联系 电话", "联系电话"),
        ("联系-电话", "联系电话"),
        ("联系_电话", "联系电话"),
        ("联系\t电话", "联系电话"),
        ("Ｍｏｂｉｌｅ", "mobile"),
        ("Mobile", "mobile"),
        ("  MOBILE  ", "mobile"),
        ("手机号/联系方式", "手机号联系方式"),
        ("单位名称（全称）", "单位名称"),
        ("", ""),
    ],
)
def test_normalize_header_five_steps(raw: str, expected: str) -> None:
    assert normalize_header(raw) == expected


def test_normalize_header_is_idempotent() -> None:
    """规范化两次与一次相同，否则别名索引与表头会互相错位。"""
    for raw in ("联系电话（手机）", "  Ｍｏｂｉｌｅ ", "姓名【必填】", "单位/名称"):
        once = normalize_header(raw)
        assert normalize_header(once) == once


def test_normalize_header_rejects_non_string() -> None:
    with pytest.raises(TypeError, match="表头必须是字符串"):
        normalize_header(None)  # type: ignore[arg-type]


def test_normalize_header_strips_nested_brackets() -> None:
    """括号里还套括号时也要一次剥干净。"""
    assert normalize_header("联系电话（手机（主号））") == "联系电话"


def test_target_field_requires_label() -> None:
    with pytest.raises(ValueError, match="label 不能为空"):
        TargetField("name", FieldType.STR, True, "  ")


def test_target_field_requires_field_type_enum() -> None:
    with pytest.raises(ValueError, match="必须是 FieldType"):
        TargetField("name", "str", True, "姓名")  # type: ignore[arg-type]
