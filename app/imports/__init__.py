"""历史数据导入的映射器插件层。"""

from app.imports.mapper import (
    BaseMapper,
    ChangeRecord,
    CheckItem,
    Issue,
    InvalidOverride,
    MatchResult,
    MapperAlreadyRegistered,
    MapperNotFound,
    TargetField,
    clear_registry,
    get_mapper,
    import_mapper,
    list_mappers,
    match_columns,
    normalize_header,
    register_mapper,
)
from app.imports.batch import apply_override

__all__ = [
    "BaseMapper",
    "ChangeRecord",
    "CheckItem",
    "Issue",
    "InvalidOverride",
    "MatchResult",
    "MapperAlreadyRegistered",
    "MapperNotFound",
    "TargetField",
    "apply_override",
    "clear_registry",
    "get_mapper",
    "import_mapper",
    "list_mappers",
    "match_columns",
    "normalize_header",
    "register_mapper",
]
