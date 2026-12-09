"""导入批次对象与批次级映射覆盖的回写。"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Mapping

from app.imports.mapper import BaseMapper, InvalidOverride, Issue, Severity, match_columns

logger = logging.getLogger("app.imports.batch")


@dataclass
class ImportBatch:
    """一次导入批次。

    ``mapping_override`` 是批次级覆盖，语义为 ``原始列名 -> 目标字段``，优先级高于别名匹配；
    表头匹配与覆盖回写都要落到批次上，重跑同一批次才能得到相同结果。
    """

    batch_id: str
    source_type: str
    org_id: str
    site_id: str
    headers: list[str] = field(default_factory=list)
    mapping_override: dict[str, str] = field(default_factory=dict)
    rows: list[dict[str, Any]] = field(default_factory=list)
    stage: str = "created"

    def __post_init__(self) -> None:
        self.headers = [str(item) for item in self.headers]
        self.mapping_override = {str(k): str(v) for k, v in dict(self.mapping_override).items()}

    def set_override(self, override: Mapping[str, str]) -> dict[str, str]:
        """整体替换覆盖表并返回写入后的副本。"""
        cleaned: dict[str, str] = {}
        for raw_name, target in override.items():
            key = str(raw_name).strip()
            if not key:
                raise InvalidOverride("mapping_override 的源列名不能为空")
            cleaned[key] = str(target).strip()
        self.mapping_override = cleaned
        return dict(self.mapping_override)

    def merge_override(self, extra: Mapping[str, str]) -> dict[str, str]:
        """增量合并覆盖表（后写者胜），返回合并后的副本。"""
        merged = dict(self.mapping_override)
        for raw_name, target in extra.items():
            key = str(raw_name).strip()
            if not key:
                raise InvalidOverride("mapping_override 的源列名不能为空")
            merged[key] = str(target).strip()
        self.mapping_override = merged
        return dict(self.mapping_override)

    def match(self, mapper: BaseMapper) -> "Any":
        """用批次自身的覆盖表做列名匹配，并把结果写回批次。"""
        result = match_columns(self.headers, mapper, self.mapping_override)
        self.stage = "matched" if result.ok else "matched_with_gaps"
        return result


def apply_override(
    batch: ImportBatch,
    override: Mapping[str, str],
    mapper: BaseMapper | None = None,
) -> dict[str, str]:
    """把批次级覆盖写回 ``batch.mapping_override`` 并立即校验收敛。

    给了 ``mapper`` 就同时校验目标字段是否存在、覆盖是否会与其它列撞同一个目标字段；
    不合法一律抛 :class:`InvalidOverride`，不做静默忽略。
    """
    merged = batch.merge_override(override)
    if mapper is not None:
        field_names = set(mapper.field_names)
        for raw_name, target in merged.items():
            if target not in field_names:
                raise InvalidOverride(
                    f"mapping_override 把 {raw_name!r} 指向了不存在的目标字段 {target!r}；"
                    f"{type(mapper).__name__} 的目标字段为 {list(mapper.field_names)}"
                )
        result = match_columns(batch.headers, mapper, merged)
        collisions = [
            issue
            for issue in result.issues
            if issue.code == "duplicate_target" and issue.severity is Severity.WARNING
        ]
        for issue in collisions:
            raise InvalidOverride(f"批次级覆盖把多个列映射到 {issue.field!r}：{issue.message}")
        if not result.ok:
            logger.debug("覆盖写回后仍有缺口：%s", result.summary())
    logger.info("批次 %s 写回 mapping_override：%s", batch.batch_id, merged)
    return merged


def issues_to_dicts(issues: list[Issue]) -> list[dict[str, str]]:
    """把问题列表转成可 JSON 序列化的字典列表。"""
    return [issue.as_dict() for issue in issues]