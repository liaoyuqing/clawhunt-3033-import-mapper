"""DemoMapper 端到端用例：映射、清洗、校验、幂等自然键、upsert 与对账。"""

from __future__ import annotations

import pytest

from app.imports.batch import ImportBatch, apply_override, issues_to_dicts
from app.imports.mapper import ChangeRecord, CheckItem, Severity, match_columns
from app.imports.mappers.demo import DemoMapper, DemoMemberStore, MEMORY_SESSION


RAW_ROWS = [
    {
        "姓名": " 张一鸣 ",
        "联系电话（手机）": "138-0013-8000",
        "邮箱": "ZHANG.YIMING@Example.COM",
        "会员身份": "理事单位",
        "所属企业": "星河智造科技有限公司",
    },
    {
        "姓名": "李四明",
        "联系电话（手机）": "139 0013 9000",
        "邮箱": "li.siming@example.com",
        "会员身份": "普通会员",
        "所属企业": "云栖数据服务有限公司",
    },
]


@pytest.fixture()
def mapper() -> DemoMapper:
    return DemoMapper()


def test_map_row_projects_target_fields(mapper: DemoMapper) -> None:
    mapped = mapper.map_row(RAW_ROWS[0])
    assert set(mapped) == set(mapper.field_names)
    assert mapped["name"] == " 张一鸣 "
    assert mapped["mobile"] == "138-0013-8000"


def test_map_row_leaves_missing_alias_as_none(mapper: DemoMapper) -> None:
    mapped = mapper.map_row({"姓名": "王五"})
    assert mapped["name"] == "王五"
    assert mapped["mobile"] is None


def test_clean_strips_whitespace_and_mobile_separators(mapper: DemoMapper) -> None:
    cleaned, issues = mapper.clean(mapper.map_row(RAW_ROWS[0]))
    assert cleaned["name"] == "张一鸣"
    assert cleaned["mobile"] == "13800138000"
    assert cleaned["email"] == "zhang.yiming@example.com"
    assert cleaned["member_identity"] == "理事单位"
    assert issues == []


def test_clean_normalizes_fullwidth_space(mapper: DemoMapper) -> None:
    cleaned, _issues = mapper.clean({"name": "\u3000李四明\u3000", "mobile": "13800138001"})
    assert cleaned["name"] == "李四明"


def test_clean_strips_country_code(mapper: DemoMapper) -> None:
    cleaned, _issues = mapper.clean({"name": "赵六", "mobile": "8613800138002"})
    assert cleaned["mobile"] == "13800138002"


def test_clean_warns_on_non_digit_mobile(mapper: DemoMapper) -> None:
    cleaned, issues = mapper.clean({"name": "钱七", "mobile": "138abcd8003"})
    assert any(issue.code == "mobile_not_digits" for issue in issues)
    assert all(issue.severity is Severity.WARNING for issue in issues)
    assert cleaned["name"] == "钱七"


def test_clean_returns_blank_as_none(mapper: DemoMapper) -> None:
    cleaned, _issues = mapper.clean({"name": "孙八", "mobile": "   "})
    assert cleaned["mobile"] is None


def test_validate_flags_required_missing(mapper: DemoMapper) -> None:
    issues = mapper.validate({"name": None, "mobile": None})
    codes = {(item.field, item.code, item.severity) for item in issues}
    assert ("name", "required_missing", Severity.ERROR) in codes
    assert ("mobile", "required_missing", Severity.ERROR) in codes


def test_validate_warns_on_short_mobile(mapper: DemoMapper) -> None:
    issues = mapper.validate({"name": "周九", "mobile": "1380013"})
    assert [(item.field, item.severity) for item in issues] == [("mobile", Severity.WARNING)]


def test_validate_warns_on_bad_email(mapper: DemoMapper) -> None:
    issues = mapper.validate({"name": "吴十", "mobile": "13800138004", "email": "wu.example.com"})
    assert [(item.field, item.code) for item in issues] == [("email", "email_format")]


def test_validate_clean_row_has_no_issues(mapper: DemoMapper) -> None:
    cleaned, _issues = mapper.clean(mapper.map_row(RAW_ROWS[1]))
    assert mapper.validate(cleaned) == []


def test_natural_key_is_mobile_pipe_name(mapper: DemoMapper) -> None:
    assert mapper.natural_key({"name": "张一鸣", "mobile": "13800138000"}) == "13800138000|张一鸣"
    assert mapper.natural_key({"name": " 张一鸣 ", "mobile": "13800138000 "}) == "13800138000|张一鸣"
    assert mapper.natural_key({}) == "|"


def test_upsert_insert_then_update_is_idempotent(mapper: DemoMapper) -> None:
    session = MEMORY_SESSION()
    first = mapper.upsert(session, {"name": "张一鸣", "mobile": "13800138000"})
    assert isinstance(first, ChangeRecord)
    assert first.op == "insert"
    assert first.target_table == "demo_member"
    assert first.before is None
    second = mapper.upsert(session, {"name": "张一鸣", "mobile": "13800138000", "email": "z@example.com"})
    assert second.op == "update"
    assert second.target_id == first.target_id
    assert second.before is not None and second.before["name"] == "张一鸣"
    assert second.after is not None and second.after["email"] == "z@example.com"
    assert len(mapper.store) == 1


def test_upsert_two_key_pairs_keep_two_rows(mapper: DemoMapper) -> None:
    session = MEMORY_SESSION()
    mapper.upsert(session, {"name": "张一鸣", "mobile": "13800138000"})
    mapper.upsert(session, {"name": "李四明", "mobile": "13900139000"})
    assert len(mapper.store) == 2
    assert session.committed == 0


def test_upsert_uses_session_hooks(mapper: DemoMapper) -> None:
    session = MEMORY_SESSION()
    mapper.upsert(session, {"name": "张一鸣", "mobile": "13800138000"})
    assert [kind for kind, _payload in session.staged] == ["add", "flush"]


def test_upsert_accepts_none_session(mapper: DemoMapper) -> None:
    record = mapper.upsert(None, {"name": "张一鸣", "mobile": "13800138000"})
    assert record.op == "insert"
    assert len(mapper.store) == 1


def test_reconcile_returns_two_source_specific_items(mapper: DemoMapper) -> None:
    batch = ImportBatch(
        batch_id="b-rec",
        source_type="demo_member_roster",
        org_id="org-demo",
        site_id="site-demo",
        headers=["姓名", "联系电话（手机）"],
        rows=list(RAW_ROWS),
    )
    result = batch.match(mapper)
    mapper.bind_match(result.matched)
    items = mapper.reconcile(batch)
    assert len(items) == 2
    assert all(isinstance(item, CheckItem) for item in items)
    by_code = {item.code: item for item in items}
    assert by_code["required_columns_covered"].passed is True
    assert by_code["required_columns_covered"].actual == ["name", "mobile"]
    assert by_code["duplicate_natural_key"].actual == 0
    assert by_code["duplicate_natural_key"].passed is True


def test_reconcile_detects_duplicate_natural_key(mapper: DemoMapper) -> None:
    duplicated = [RAW_ROWS[0], dict(RAW_ROWS[0]), dict(RAW_ROWS[0], **{"邮箱": "other@example.com"})]
    batch = ImportBatch(
        batch_id="b-dup",
        source_type="demo_member_roster",
        org_id="org-demo",
        site_id="site-demo",
        headers=["姓名", "联系电话（手机）"],
        rows=duplicated,
    )
    result = batch.match(mapper)
    mapper.bind_match(result.matched)
    items = {item.code: item for item in mapper.reconcile(batch)}
    assert items["duplicate_natural_key"].actual == 2
    assert items["duplicate_natural_key"].passed is False


def test_reconcile_flags_missing_required_column(mapper: DemoMapper) -> None:
    batch = ImportBatch(
        batch_id="b-gap",
        source_type="demo_member_roster",
        org_id="org-demo",
        site_id="site-demo",
        headers=["姓名"],
        rows=[{"姓名": "张一鸣"}],
    )
    result = batch.match(mapper)
    mapper.bind_match(result.matched)
    items = {item.code: item for item in mapper.reconcile(batch)}
    assert items["required_columns_covered"].passed is False
    assert items["required_columns_covered"].actual == ["name"]


def test_full_pipeline_end_to_end(mapper: DemoMapper) -> None:
    """表头匹配 -> 覆盖 -> 逐行清洗校验 -> upsert，行数、问题数与变更数都可数。"""
    batch = ImportBatch(
        batch_id="b-e2e",
        source_type="demo_member_roster",
        org_id="org-demo",
        site_id="site-demo",
        headers=["姓名", "联系电话（手机）", "邮箱", "会员身份单列"],
        rows=list(RAW_ROWS),
    )
    apply_override(batch, {"会员身份单列": "member_identity"}, mapper)
    result = batch.match(mapper)
    assert result.missing_required == []
    assert result.unmatched == []
    session = MEMORY_SESSION()
    changes = []
    problems = []
    for raw in batch.rows:
        projected = mapper.map_row(raw)
        projected["member_identity"] = raw.get("会员身份单列")
        cleaned, clean_issues = mapper.clean(projected)
        problems.extend(mapper.validate(cleaned))
        problems.extend(clean_issues)
        changes.append(mapper.upsert(session, cleaned))
    assert [record.op for record in changes] == ["insert", "insert"]
    assert problems == []
    assert len(mapper.store) == 2
    assert sorted(row["mobile"] for row in mapper.store.rows.values()) == [
        "13800138000",
        "13900139000",
    ]


def test_issues_serialize_to_dicts(mapper: DemoMapper) -> None:
    issues = mapper.validate({"name": None, "mobile": None})
    serialized = issues_to_dicts(issues)
    assert serialized[0]["severity"] == "error"
    assert set(serialized[0]) == {"field", "severity", "code", "message"}


def test_store_is_per_instance(mapper: DemoMapper) -> None:
    mapper.upsert(None, {"name": "张一鸣", "mobile": "13800138000"})
    other = DemoMapper()
    assert len(other.store) == 0
    shared = DemoMemberStore()
    assert len(DemoMapper(shared).store) == 0


def test_upsert_is_serialized_by_store_lock(mapper: DemoMapper) -> None:
    """同一自然键并发 upsert 只产生一行：一把锁包住"读 -> 判 -> 写"。"""
    import threading as _threading

    results: list[str] = []
    start = _threading.Barrier(8)

    def worker() -> None:
        start.wait()
        record = mapper.upsert(None, {"name": "张一鸣", "mobile": "13800138000"})
        results.append(record.op)

    threads = [_threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(mapper.store) == 1
    assert results.count("insert") == 1
    assert results.count("update") == 7
