"""映射器插件基类、注册表与列名别名匹配。

本模块提供历史数据导入框架的公共契约：

- :class:`BaseMapper` —— 各来源映射器的抽象基类；
- :func:`register_mapper` / :func:`get_mapper` —— 按 ``source_type`` 登记的注册表；
- :func:`normalize_header` / :func:`match_columns` —— 表头规范化与列名别名匹配。

设计约束：映射器本身无请求态，注册表保存的是实例，一个来源类型只构造一次。
"""

from __future__ import annotations

import abc
import importlib
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, Mapping, Sequence

logger = logging.getLogger("app.imports.mapper")


class FieldType(str, Enum):
    """目标字段的数据类型，供落库前做类型转换与表结构核对。"""

    STR = "str"
    INT = "int"
    DATE = "date"
    DATETIME = "datetime"
    DECIMAL = "decimal"
    BOOL = "bool"


class Severity(str, Enum):
    """问题级别：error 阻断入库，warning 只提示。"""

    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class TargetField:
    """目标字段声明。"""

    name: str
    type: FieldType
    required: bool = False
    label: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("TargetField.name 不能为空")
        if not isinstance(self.type, FieldType):
            raise ValueError(f"TargetField({self.name}).type 必须是 FieldType")
        if not isinstance(self.label, str) or not self.label.strip():
            raise ValueError(f"TargetField({self.name}).label 不能为空（面向业务的中文说明）")


@dataclass(frozen=True)
class Issue:
    """一条清洗或校验问题。"""

    field: str
    severity: Severity
    code: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {
            "field": self.field,
            "severity": self.severity.value,
            "code": self.code,
            "message": self.message,
        }


@dataclass
class ChangeRecord:
    """一次 upsert 的变更记录，供导入日志与对账复核使用。"""

    target_table: str
    target_id: str
    op: str
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None


@dataclass(frozen=True)
class CheckItem:
    """reconcile 返回的一条对账检查项。"""

    code: str
    label: str
    expected: Any
    actual: Any
    passed: bool


@dataclass
class MatchResult:
    """列名匹配结果。

    ``unmatched`` 只放**确实没落到目标字段**的列（没有对应字段，或目标字段已被前面的列占用）；
    归一后与已选列重复的第二种写法单独记在 ``duplicate_columns``。
    """

    matched: dict[str, str] = field(default_factory=dict)
    unmatched: list[str] = field(default_factory=list)
    duplicate_columns: list[str] = field(default_factory=list)
    missing_required: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    normalized: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """无未匹配列、无重复列且必填字段齐全时为真；重复列同样阻断。"""
        return not self.unmatched and not self.missing_required and not self.duplicate_columns

    def summary(self) -> str:
        return (
            f"matched={len(self.matched)} unmatched={len(self.unmatched)} "
            f"duplicate={len(self.duplicate_columns)} "
            f"missing_required={len(self.missing_required)} issues={len(self.issues)}"
        )


class ImportMapperError(Exception):
    """映射器框架内所有业务异常的基类。"""


class MapperNotFound(ImportMapperError):
    """按 source_type 找不到已登记的映射器。"""


class MapperAlreadyRegistered(ImportMapperError):
    """同一 source_type 被重复登记。"""


class InvalidOverride(ImportMapperError):
    """批次级映射覆盖非法：目标字段不存在，或源列名为空。"""


# ---------------------------------------------------------------------------
# 表头规范化：去首尾空格 -> 全角转半角 -> 去掉括号及括号内说明 -> 去空白与标点 -> 转小写
# ---------------------------------------------------------------------------

_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]|<[^>]*>|【[^】]*】|「[^」]*」|『[^』]*』")
_NOISE = re.compile(r"[\W_]+", re.UNICODE)
_FULLWIDTH_PAIRS = (("（", "("), ("）", ")"), ("［", "["), ("］", "]"))


def normalize_header(raw: str) -> str:
    """把表头规范化为可比较的形式。

    步骤固定为五步：去首尾空格、全角转半角（NFKC）、去掉括号及括号内说明、
    去掉空白与标点、转小写。别名在做比对前也走同一套步骤，否则「联系电话（手机）」
    这类带说明的表头永远匹配不上。
    """
    if not isinstance(raw, str):
        raise TypeError(f"表头必须是字符串，收到 {type(raw).__name__}")
    text = raw.strip()
    text = unicodedata.normalize("NFKC", text).strip()
    for full, half in _FULLWIDTH_PAIRS:
        text = text.replace(full, half)
    # 括号可能嵌套，反复剥离直到稳定
    previous = None
    while previous != text:
        previous = text
        text = _BRACKETS.sub("", text)
    text = _NOISE.sub("", text)
    return text.lower()


# ---------------------------------------------------------------------------
# 注册表
# ---------------------------------------------------------------------------

_REGISTRY: dict[str, "BaseMapper"] = {}


def register_mapper(target: Any) -> Any:
    """装饰器：把一个映射器类（或实例）登记进注册表。

    同一 ``source_type`` 只能登记一次，重复登记抛 :class:`MapperAlreadyRegistered`。
    装饰器原样返回入参，类在装饰后仍可正常实例化与单元测试。
    """
    instance = target() if isinstance(target, type) else target
    if not isinstance(instance, BaseMapper):
        raise TypeError("register_mapper 只接受 BaseMapper 子类或其实例")
    source_type = instance.source_type
    existing = _REGISTRY.get(source_type)
    if existing is not None:
        raise MapperAlreadyRegistered(
            f"source_type={source_type!r} 已被 "
            f"{type(existing).__module__}.{type(existing).__qualname__} 登记，"
            f"不能重复登记 {type(instance).__module__}.{type(instance).__qualname__}"
        )
    _REGISTRY[source_type] = instance
    logger.debug("已登记映射器 %s -> %s", source_type, type(instance).__qualname__)
    return target


def get_mapper(source_type: str) -> "BaseMapper":
    """按来源类型取已登记的映射器实例。"""
    try:
        return _REGISTRY[source_type]
    except KeyError:
        raise MapperNotFound(
            f"未登记的 source_type={source_type!r}；已登记：{sorted(_REGISTRY)}"
        ) from None


def list_mappers() -> dict[str, str]:
    """返回 ``{source_type: version}`` 快照，保持登记顺序。"""
    return {source_type: mapper.version for source_type, mapper in _REGISTRY.items()}


def clear_registry(reason: str | None = None) -> int:
    """清空注册表并返回被清掉的条数。

    仅供测试与本地调试使用；未给 ``reason`` 时记一条 warning，提醒生产路径不该调用。
    """
    if reason is None:
        logger.warning("clear_registry 被调用且未说明原因，生产代码不应清空注册表")
    count = len(_REGISTRY)
    _REGISTRY.clear()
    return count


def import_mapper(module_path: str) -> Any:
    """导入映射器模块，触发模块内 ``@register_mapper`` 的登记。"""
    return importlib.import_module(module_path)


# ---------------------------------------------------------------------------
# 抽象基类
# ---------------------------------------------------------------------------


class BaseMapper(abc.ABC):
    """各来源导入映射器的公共契约。"""

    source_type: str = ""
    version: str = "0.0.0"
    target_table: str = ""
    target_fields: Sequence[TargetField] = ()
    column_aliases: Mapping[str, Sequence[str]] = {}

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        source_type = getattr(cls, "source_type", "")
        if not isinstance(source_type, str) or not source_type.strip():
            raise TypeError(f"{cls.__name__} 必须声明非空 source_type")
        fields = tuple(getattr(cls, "target_fields", ()) or ())
        for item in fields:
            if not isinstance(item, TargetField):
                raise TypeError(f"{cls.__name__}.target_fields 只能放 TargetField")
        names = {item.name for item in fields}
        aliases = getattr(cls, "column_aliases", {}) or {}
        for field_name in aliases:
            if field_name not in names:
                raise ValueError(
                    f"{cls.__name__}.column_aliases 的键 {field_name!r} 不是已声明的目标字段"
                )

    # --- 只读属性与自检 -------------------------------------------------

    @property
    def field_names(self) -> tuple[str, ...]:
        return tuple(item.name for item in self.target_fields)

    @property
    def required_fields(self) -> tuple[TargetField, ...]:
        return tuple(item for item in self.target_fields if item.required)

    def field(self, name: str) -> TargetField:
        for item in self.target_fields:
            if item.name == name:
                return item
        raise KeyError(f"{type(self).__name__} 没有目标字段 {name!r}")

    def check_coverage(self) -> list[str]:
        """返回没有被 ``column_aliases`` 覆盖的目标字段名，供启动自检与单元测试。"""
        return [name for name in self.field_names if not self.column_aliases.get(name)]

    def alias_conflicts(self) -> list[tuple[str, str, str]]:
        """返回跨字段的别名冲突，形如 ``(规范化别名, 先声明字段, 后声明字段)``。"""
        _index, conflicts = build_alias_index(self)
        return conflicts

    def describe(self) -> list[dict[str, Any]]:
        """把字段声明导出为字典列表，供文档与前端渲染。"""
        return [
            {
                "name": item.name,
                "type": item.type.value,
                "required": item.required,
                "label": item.label,
                "aliases": list(self.column_aliases.get(item.name, ())),
            }
            for item in self.target_fields
        ]

    def __repr__(self) -> str:  # pragma: no cover - 仅调试输出
        return f"<{type(self).__name__} source_type={self.source_type!r} version={self.version!r}>"

    # --- 子类必须实现 ---------------------------------------------------

    @abc.abstractmethod
    def map_row(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        """原始行 -> 目标字段字典（只取本来源关心的列）。"""

    @abc.abstractmethod
    def clean(self, mapped: Mapping[str, Any]) -> tuple[dict[str, Any], list[Issue]]:
        """清洗取值，返回 ``(清洗后的字典, 问题列表)``。"""

    @abc.abstractmethod
    def validate(self, cleaned: Mapping[str, Any]) -> list[Issue]:
        """校验清洗结果，返回 error / warning 问题列表。"""

    @abc.abstractmethod
    def natural_key(self, cleaned: Mapping[str, Any]) -> str:
        """返回幂等用的自然键。"""

    @abc.abstractmethod
    def upsert(self, session: Any, cleaned: Mapping[str, Any]) -> ChangeRecord:
        """写入业务表并返回变更记录。"""

    @abc.abstractmethod
    def reconcile(self, batch: Any) -> list[CheckItem]:
        """返回该来源专属的对账检查项。"""


# ---------------------------------------------------------------------------
# 列名匹配
# ---------------------------------------------------------------------------


def build_alias_index(mapper: BaseMapper) -> tuple[dict[str, str], list[tuple[str, str, str]]]:
    """构造 ``规范化别名 -> 目标字段`` 索引，并收集跨字段冲突。"""
    index: dict[str, str] = {}
    conflicts: list[tuple[str, str, str]] = []
    for item in mapper.target_fields:
        for alias in mapper.column_aliases.get(item.name, ()):
            normalized = normalize_header(alias)
            if not normalized:
                continue
            owner = index.get(normalized)
            if owner is not None and owner != item.name:
                conflicts.append((normalized, owner, item.name))
                continue
            index.setdefault(normalized, item.name)
    return index, conflicts


def match_columns(
    headers: Iterable[str],
    mapper: BaseMapper,
    override: Mapping[str, str] | None = None,
) -> MatchResult:
    """把原始表头匹配到目标字段。

    优先级：批次级 ``mapping_override``（原始列名精确命中，其次规范化命中）高于别名，
    别名高于目标字段本名。输出 ``matched`` / ``unmatched`` / ``duplicate_columns`` / ``missing_required``。

    归一后与已选列同形的第二种写法记在 ``duplicate_columns`` 并附 ``duplicate_header`` warning：
    它指向的是**同一个**目标字段，不是"没匹配上"；但仍阻断 ``ok``，避免同一字段被两列重复写入。
    """
    alias_index, conflicts = build_alias_index(mapper)
    field_names = set(mapper.field_names)
    exact_override: dict[str, str] = {}
    normalized_override: dict[str, str] = {}
    for raw_name, target in (override or {}).items():
        key = str(raw_name).strip()
        if not key:
            raise InvalidOverride("mapping_override 的源列名不能为空")
        if target not in field_names:
            raise InvalidOverride(
                f"mapping_override 把 {key!r} 指向了不存在的目标字段 {target!r}；"
                f"{type(mapper).__name__} 的目标字段为 {list(mapper.field_names)}"
            )
        exact_override[key] = target
        normalized_override[normalize_header(key)] = target

    result = MatchResult()
    for normalized, first_field, second_field in conflicts:
        result.issues.append(
            Issue(
                field=second_field,
                severity=Severity.WARNING,
                code="alias_conflict",
                message=f"别名 {normalized!r} 同时属于 {first_field} 与 {second_field}，取先声明者",
            )
        )

    base_names = {normalize_header(item.name): item.name for item in mapper.target_fields}
    seen: dict[str, str] = {}
    for raw_header in headers:
        if not isinstance(raw_header, str):
            raise TypeError(f"表头必须是字符串，收到 {type(raw_header).__name__}")
        normalized = normalize_header(raw_header)
        result.normalized[raw_header] = normalized
        if normalized in seen:
            result.issues.append(
                Issue(
                    field="",
                    severity=Severity.WARNING,
                    code="duplicate_header",
                    message=f"表头 {raw_header!r} 与 {seen[normalized]!r} 规范化后相同，只采用先出现的列",
                )
            )
            result.duplicate_columns.append(raw_header)
            continue
        seen[normalized] = raw_header

        target = exact_override.get(raw_header.strip()) or normalized_override.get(normalized)
        source = "override" if target else ""
        if target is None:
            target = alias_index.get(normalized) or base_names.get(normalized)
            source = "alias" if target else ""
        if target is None:
            result.unmatched.append(raw_header)
            continue
        if target in result.matched:
            result.issues.append(
                Issue(
                    field=target,
                    severity=Severity.WARNING,
                    code="duplicate_target",
                    message=f"目标字段 {target!r} 已由表头 {result.matched[target]!r} 命中，忽略 {raw_header!r}",
                )
            )
            result.unmatched.append(raw_header)
            continue
        result.matched[target] = raw_header
        if source == "override":
            result.issues.append(
                Issue(
                    field=target,
                    severity=Severity.WARNING,
                    code="override_applied",
                    message=f"表头 {raw_header!r} 按批次级 mapping_override 映射到 {target!r}",
                )
            )

    for item in mapper.target_fields:
        if item.required and item.name not in result.matched:
            result.missing_required.append(item.name)
            result.issues.append(
                Issue(
                    field=item.name,
                    severity=Severity.ERROR,
                    code="missing_required",
                    message=f"缺少必填列：{item.label}（{item.name}）",
                )
            )
    return result
