"""会员名册来源的示例映射器：后续五个映射器照此写法实现。"""

from __future__ import annotations

import re
import threading
from typing import Any, Mapping

from app.imports.mapper import (
    BaseMapper,
    ChangeRecord,
    CheckItem,
    FieldType,
    Issue,
    Severity,
    TargetField,
    normalize_header,
    register_mapper,
)

_MOBILE_SEPARATORS = re.compile(r"[\s\-()（）]")


class DemoMemberStore:
    """内存版目标表，替代真实 PostgreSQL 业务表；按自然键去重。

    ``lock`` 保护"读 existing -> 算 op -> 写"这组 check-then-act：同一进程内多个线程
    并发 upsert 同一自然键时不会交错。真实业务表由 PostgreSQL 的唯一索引与
    ``INSERT ... ON CONFLICT DO UPDATE`` 保证同样的原子性，不依赖应用层。
    """

    table_name = "demo_member"

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.seq = 0
        self.lock = threading.RLock()

    def get(self, key: str) -> dict[str, Any] | None:
        row = self.rows.get(key)
        return dict(row) if row is not None else None

    def put(self, key: str, row: dict[str, Any]) -> dict[str, Any] | None:
        before = self.get(key)
        if before is None:
            self.seq += 1
            row = dict(row, id=f"demo-{self.seq:04d}")
        else:
            row = dict(row, id=before["id"])
        self.rows[key] = row
        return before

    def __len__(self) -> int:
        return len(self.rows)


class _MemorySession:
    """模拟 SQLAlchemy Session 的最小接口：add/execute/commit/rollback。"""

    def __init__(self) -> None:
        self.staged: list[tuple[str, dict[str, Any]]] = []
        self.committed = 0
        self.rolled_back = 0

    def add(self, item: Any) -> None:
        self.staged.append(("add", item))

    def execute(self, statement: Any) -> None:
        self.staged.append(("execute", {"statement": statement}))

    def flush(self) -> None:
        self.staged.append(("flush", {}))

    def commit(self) -> None:
        self.committed += 1

    def rollback(self) -> None:
        self.rolled_back += 1


@register_mapper
class DemoMapper(BaseMapper):
    """会员名册：姓名、手机号必填，邮箱、会员身份、所属企业选填。"""

    source_type = "demo_member_roster"
    version = "1.0.0"
    target_table = DemoMemberStore.table_name

    target_fields = (
        TargetField("name", FieldType.STR, True, "姓名"),
        TargetField("mobile", FieldType.STR, True, "手机号"),
        TargetField("email", FieldType.STR, False, "电子邮箱"),
        TargetField("member_identity", FieldType.STR, False, "会员身份"),
        TargetField("company_name", FieldType.STR, False, "所属企业"),
    )

    column_aliases = {
        "name": ("姓名", "会员姓名", "联系人", "名字", "Name"),
        "mobile": ("联系电话", "联系电话(手机)", "手机号", "手机", "移动电话", "Mobile"),
        "email": ("邮箱", "电子邮箱", "邮件", "Email"),
        "member_identity": ("会员身份", "身份", "会员类别", "会员等级"),
        "company_name": ("所属企业", "企业名称", "公司名称", "单位名称", "公司"),
    }

    def __init__(self, store: DemoMemberStore | None = None) -> None:
        self.store = store if store is not None else DemoMemberStore()
        self.matched: dict[str, str] = {}

    # --- 映射 -----------------------------------------------------------

    def map_row(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        """按别名把原始行投影到目标字段。

        原始行的键与别名都先走五步规范化再比对，因此「联系电话（手机）」这类带说明的
        表头与别名里写的半角写法能够对上；同名字段取第一个非空命中值。
        """
        normalized_raw: dict[str, Any] = {}
        for key, value in raw.items():
            normalized_raw.setdefault(normalize_header(str(key)), value)
        mapped: dict[str, Any] = {}
        for item in self.target_fields:
            mapped[item.name] = None
            for alias in self.column_aliases.get(item.name, ()):
                value = normalized_raw.get(normalize_header(alias))
                if value not in (None, ""):
                    mapped[item.name] = value
                    break
        return mapped

    def clean(self, mapped: Mapping[str, Any]) -> tuple[dict[str, Any], list[Issue]]:
        """去空白、手机号去分隔符、邮箱转小写。"""
        cleaned: dict[str, Any] = {}
        issues: list[Issue] = []
        for item in self.target_fields:
            value = mapped.get(item.name)
            if value is None:
                cleaned[item.name] = None
                continue
            text = str(value).replace("\u3000", " ").strip()
            if text == "":
                cleaned[item.name] = None
                continue
            if item.name == "mobile":
                text = _MOBILE_SEPARATORS.sub("", text)
                if not text.isdigit():
                    issues.append(
                        Issue(item.name, Severity.WARNING, "mobile_not_digits", f"手机号含非数字字符：{value!r}")
                    )
                if len(text) == 13 and text.startswith("86"):
                    text = text[2:]
            elif item.name == "email":
                text = text.lower()
            elif item.name == "member_identity":
                text = text.replace(" ", "")
            cleaned[item.name] = text
        return cleaned, issues

    # --- 校验 -----------------------------------------------------------

    def validate(self, cleaned: Mapping[str, Any]) -> list[Issue]:
        """必填缺失为 error，手机号段与邮箱形态为 warning。"""
        issues: list[Issue] = []
        for item in self.required_fields:
            if not cleaned.get(item.name):
                issues.append(
                    Issue(item.name, Severity.ERROR, "required_missing", f"{item.label}不能为空")
                )
        mobile = cleaned.get("mobile")
        if mobile:
            if not (len(mobile) == 11 and mobile.startswith("1")):
                issues.append(
                    Issue("mobile", Severity.WARNING, "mobile_format", f"手机号应为 11 位且以 1 开头：{mobile}")
                )
        email = cleaned.get("email")
        if email and ("@" not in email or "." not in email.split("@")[-1]):
            issues.append(
                Issue("email", Severity.WARNING, "email_format", f"邮箱形态可疑：{email}")
            )
        return issues

    # --- 幂等与落库 ------------------------------------------------------

    def natural_key(self, cleaned: Mapping[str, Any]) -> str:
        """``规范化手机号|规范化姓名``，与业务表唯一索引一致。"""
        mobile = str(cleaned.get("mobile") or "").strip()
        name = str(cleaned.get("name") or "").strip()
        return f"{mobile}|{name}"

    def upsert(self, session: Any, cleaned: Mapping[str, Any]) -> ChangeRecord:
        """按自然键写入内存目标表，返回新增或更新记录。

        "读 existing -> 判断 insert/update -> 写"三步在同一把锁内完成，避免并发交错。
        真实库实现把这一步换成 ``INSERT ... ON CONFLICT (natural_key) DO UPDATE``，
        原子性交给数据库。
        """
        key = self.natural_key(cleaned)
        payload = {name: cleaned.get(name) for name in self.field_names}
        with self.store.lock:
            before = self.store.get(key)
            op = "insert" if before is None else "update"
            self.store.put(key, payload)
            row = self.store.get(key) or {}
        if session is not None:
            session.add({"table": self.target_table, "row": row})
            session.flush()
        return ChangeRecord(
            target_table=self.target_table,
            target_id=str(row.get("id", key)),
            op=op,
            before=before,
            after=dict(row),
        )

    def reconcile(self, batch: Any) -> list[CheckItem]:
        """两条来源专属检查：必填列覆盖与自然键重复数。"""
        rows = list(getattr(batch, "rows", []) or [])
        keys: list[str] = []
        for raw in rows:
            cleaned, _issues = self.clean(self.map_row(raw))
            keys.append(self.natural_key(cleaned))
        duplicates = len(keys) - len(set(keys))
        covered = [item.name for item in self.required_fields if item.name in self.matched]
        covered_label = ",".join(covered) or "-"
        return [
            CheckItem(
                code="required_columns_covered",
                label="必填列已匹配",
                expected=[item.name for item in self.required_fields],
                actual=covered,
                passed=len(covered) == len(self.required_fields),
            ),
            CheckItem(
                code="duplicate_natural_key",
                label="重复自然键数",
                expected=0,
                actual=duplicates,
                passed=duplicates == 0,
            ),
        ]

    # --- 批次辅助 -------------------------------------------------------

    def bind_match(self, matched: Mapping[str, str]) -> None:
        """把列名匹配结果记到实例上，供 reconcile 判断必填列是否齐全。"""
        self.matched = dict(matched)


MEMORY_SESSION = _MemorySession
