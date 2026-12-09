"""注册表：AC3 重复登记抛异常、查找与自检。"""

from __future__ import annotations

import sys

import pytest

from app.imports.mapper import (
    BaseMapper,
    import_mapper,
    FieldType,
    MapperAlreadyRegistered,
    MapperNotFound,
    TargetField,
    clear_registry,
    get_mapper,
    list_mappers,
    register_mapper,
)
from app.imports.mappers.demo import DemoMapper


class _Bare(BaseMapper):
    """最小可用的映射器，供注册表用例复用。"""

    source_type = "bare_source"
    version = "9.9.9"
    target_fields = (TargetField("name", FieldType.STR, True, "姓名"),)
    column_aliases = {"name": ("姓名",)}

    def map_row(self, raw):  # noqa: ANN001, ANN201 - 测试桩
        return {"name": raw.get("姓名")}

    def clean(self, mapped):  # noqa: ANN001, ANN201 - 测试桩
        return dict(mapped), []

    def validate(self, cleaned):  # noqa: ANN001, ANN201 - 测试桩
        return []

    def natural_key(self, cleaned):  # noqa: ANN001, ANN201 - 测试桩
        return str(cleaned.get("name"))

    def upsert(self, session, cleaned):  # noqa: ANN001, ANN201 - 测试桩
        raise NotImplementedError

    def reconcile(self, batch):  # noqa: ANN001, ANN201 - 测试桩
        return []


@pytest.fixture(autouse=True)
def _isolated_registry():
    """每个用例前后清空注册表，避免相互污染。"""
    clear_registry("pytest 用例隔离")
    yield
    clear_registry("pytest 用例隔离")


def test_demo_mapper_is_registered_on_import() -> None:
    """导入映射器模块这个动作本身就完成登记，调用方不需要手写 register。"""
    sys.modules.pop("app.imports.mappers.demo", None)
    import_mapper("app.imports.mappers.demo")
    mapper = get_mapper("demo_member_roster")
    assert isinstance(mapper, BaseMapper)
    assert type(mapper).__name__ == "DemoMapper"
    assert mapper.version == "1.0.0"


# --- AC3：同一 source_type 重复登记抛异常 -----------------------------------


def test_ac3_duplicate_registration_raises() -> None:
    register_mapper(DemoMapper)

    class DuplicateDemoMapper(DemoMapper):
        source_type = "demo_member_roster"

    with pytest.raises(MapperAlreadyRegistered) as excinfo:
        register_mapper(DuplicateDemoMapper)
    message = str(excinfo.value)
    assert "demo_member_roster" in message
    assert "DuplicateDemoMapper" in message
    assert "DemoMapper" in message


def test_ac3_first_registration_still_usable_after_failure() -> None:
    register_mapper(DemoMapper)
    first = get_mapper("demo_member_roster")
    try:
        register_mapper(_Bare)
        register_mapper(_Bare)
    except MapperAlreadyRegistered:
        pass
    else:  # pragma: no cover - 说明重复登记没报错
        raise AssertionError("第二次登记没有抛 MapperAlreadyRegistered")
    assert get_mapper("demo_member_roster") is first
    assert list_mappers()["bare_source"] == "9.9.9"


def test_ac3_message_names_both_classes() -> None:
    register_mapper(_Bare)

    class Second(_Bare):
        source_type = "bare_source"

    with pytest.raises(MapperAlreadyRegistered, match="Second") :
        register_mapper(Second)


def test_register_instance_directly() -> None:
    instance = _Bare()
    returned = register_mapper(instance)
    assert returned is instance
    assert get_mapper("bare_source") is instance


def test_register_non_mapper_raises_type_error() -> None:
    with pytest.raises(TypeError, match="只接受 BaseMapper"):
        register_mapper(object())


def test_get_mapper_unknown_lists_registered() -> None:
    register_mapper(DemoMapper)
    with pytest.raises(MapperNotFound) as excinfo:
        get_mapper("contract_ledger")
    message = str(excinfo.value)
    assert "contract_ledger" in message
    assert "demo_member_roster" in message


def test_list_mappers_keeps_registration_order() -> None:
    class Alpha(_Bare):
        source_type = "alpha"
        version = "1"

    class Beta(_Bare):
        source_type = "beta"
        version = "2"

    register_mapper(Alpha)
    register_mapper(Beta)
    assert list(list_mappers()) == ["alpha", "beta"]


def test_clear_registry_allows_reregistration() -> None:
    register_mapper(_Bare)
    removed = clear_registry("用例显式清理")
    assert removed == 1
    assert list_mappers() == {}
    register_mapper(_Bare)
    assert get_mapper("bare_source").version == "9.9.9"


def test_clear_registry_without_reason_warns(caplog) -> None:  # noqa: ANN001 - pytest fixture
    register_mapper(_Bare)
    with caplog.at_level("WARNING", logger="app.imports.mapper"):
        clear_registry()
    assert any("clear_registry" in record.message for record in caplog.records)


# --- __init_subclass__ 与自检 -------------------------------------------------


def test_subclass_without_source_type_raises_type_error() -> None:
    with pytest.raises(TypeError, match="必须声明非空 source_type"):

        class Missing(BaseMapper):
            source_type = ""
            target_fields = ()


def test_subclass_without_source_type_attribute_raises() -> None:
    with pytest.raises(TypeError, match="必须声明非空 source_type"):

        class Missing2(BaseMapper):  # noqa: D101 - 测试桩
            target_fields = ()


def test_alias_on_unknown_field_raises_value_error() -> None:
    with pytest.raises(ValueError, match="不是已声明的目标字段"):

        class BadAlias(BaseMapper):
            source_type = "bad_alias"
            target_fields = (TargetField("name", FieldType.STR, True, "姓名"),)
            column_aliases = {"mobile": ("手机",)}


def test_target_fields_must_be_target_field_instances() -> None:
    with pytest.raises(TypeError, match="只能放 TargetField"):

        class BadFields(BaseMapper):
            source_type = "bad_fields"
            target_fields = ("name",)


def test_check_coverage_reports_uncovered_fields() -> None:
    class Partial(_Bare):
        source_type = "partial"
        target_fields = (
            TargetField("name", FieldType.STR, True, "姓名"),
            TargetField("mobile", FieldType.STR, True, "手机号"),
        )
        column_aliases = {"name": ("姓名",)}

    assert Partial().check_coverage() == ["mobile"]
    assert DemoMapper().check_coverage() == []


def test_required_fields_and_field_names() -> None:
    mapper = DemoMapper()
    assert mapper.field_names == ("name", "mobile", "email", "member_identity", "company_name")
    assert [item.name for item in mapper.required_fields] == ["name", "mobile"]


def test_field_lookup_raises_key_error() -> None:
    with pytest.raises(KeyError):
        DemoMapper().field("nope")


def test_alias_conflicts_detected_across_fields() -> None:
    class Clashing(_Bare):
        source_type = "clashing"
        target_fields = (
            TargetField("name", FieldType.STR, True, "姓名"),
            TargetField("company_name", FieldType.STR, False, "所属企业"),
        )
        column_aliases = {"name": ("姓名",), "company_name": ("姓名", "公司")}

    conflicts = Clashing().alias_conflicts()
    assert conflicts == [("姓名", "name", "company_name")]


def test_describe_exports_field_metadata() -> None:
    rows = {row["name"]: row for row in DemoMapper().describe()}
    assert rows["mobile"]["type"] == "str"
    assert rows["mobile"]["required"] is True
    assert rows["mobile"]["label"] == "手机号"
    assert "手机号" in rows["mobile"]["aliases"]
