"""各来源映射器包：导入子模块即触发注册。"""

from app.imports.mappers.demo import DemoMapper

__all__ = ["DemoMapper"]
