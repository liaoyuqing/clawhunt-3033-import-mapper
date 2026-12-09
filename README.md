# 导入框架：映射器插件基类、注册表与列名别名匹配

历史数据清洗与导入的公共插件层。提供映射器抽象基类 `BaseMapper`、装饰器注册表、
表头五步规范化与列名别名匹配、批次级映射覆盖 `mapping_override`，以及一个可复制粘贴的
`DemoMapper` 写法样例。后续的会员名册、合同台账、租约台账、活动记录、互动记录五个映射器
都继承同一套契约。

## 依赖与环境

| 项 | 值 |
| --- | --- |
| 运行时 | Python 3.11 及以上（实测 3.11.9） |
| 第三方依赖 | 无。只用标准库（`abc`、`dataclasses`、`enum`、`unicodedata`、`re`、`logging`） |
| 测试依赖 | pytest 8.4.2（唯一的开发依赖） |
| 数据库 / 缓存 | 本单不需要。`DemoMapper` 用进程内内存表模拟业务表，接口桩见下文「对接点」 |

不引入任何向境外发送数据的第三方 SDK；不含真实个人信息，测试数据全部为虚构。

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt
```

预期输出（末行）：`Successfully installed pytest-8.4.2 ...`，退出码 0。

## 运行测试

```bash
python -m pytest -q
```

预期输出末行：`95 passed in <秒>`，退出码 0（实测末行与耗时见 `docs/checks/pytest.log`，条数以该日志为准）。
只跑某一类用例：

```bash
python -m pytest tests/test_match_columns.py -q      # AC1 / AC2 / AC4
python -m pytest tests/test_registry.py -q           # AC3 与注册表自检
python -m pytest tests/test_normalize.py -q          # 五步规范化
python -m pytest tests/test_demo_mapper.py -q        # DemoMapper 行为
python -m pytest tests/test_readme_steps.py -q       # AC5 文档步骤数
```

## 逐条测试与预期输出

| 测试文件 | 覆盖 | 预期 |
| --- | --- | --- |
| `tests/test_normalize.py` | 五步规范化：括号、全角、方括号、制表符、幂等性 | 全绿 |
| `tests/test_match_columns.py` | AC1 表头同字段、AC2 `missing_required`、AC4 覆盖优先 | 全绿 |
| `tests/test_registry.py` | AC3 重复登记抛异常、`MapperNotFound`、`__init_subclass__` 自检 | 全绿 |
| `tests/test_demo_mapper.py` | 映射、清洗、校验、自然键幂等、upsert 变更记录、对账项 | 全绿 |
| `tests/test_readme_steps.py` | AC5 本节编号条目 ≤ 10，且反向对照能变红 | 全绿 |

实测结果与原始输出见仓库 `docs/checks/`：`pytest.log`（全量）、`pytest-junit.xml`（机器可读）、
`ac-states.log`（AC × 状态项 × 期望 × 实测 × 证据）。

## 新增一个映射器

10 步对应 `BaseMapper` 的 10 个契约成员，一步一个：

1. `source_type`：在 `app/imports/mappers/` 新建模块（如 `contract.py`），继承 `BaseMapper` 并写唯一来源类型，如 `contract_ledger`。
2. `version`：写映射器版本号（如 `1.0.0`），字段契约变更时递增。
3. `target_fields`：用 `TargetField(字段名, FieldType.X, 是否必填, 中文说明)` 逐条声明字段契约。
4. `column_aliases`：为目标字段列出原始列名别名列表，键必须是已声明字段名，带括号说明的写法可直接写。
5. `map_row(raw)`：把原始行投影成目标字段字典，键缺省填 `None`。
6. `clean(mapped)`：返回 `(清洗后的字典, 问题列表)`，只做可机械化的规整。
7. `validate(cleaned)`：必填缺失用 `Severity.ERROR`，可疑值用 `Severity.WARNING`。
8. `natural_key(cleaned)`：返回幂等用的自然键，须与业务表唯一索引一致。
9. `upsert(session, cleaned)`：写入业务表并返回 `ChangeRecord`，`session` 按 SQLAlchemy `Session` 语义。
10. `reconcile(batch)`：返回本来源专属的 `CheckItem` 列表；再在 `app/imports/mappers/__init__.py` 里 import 该模块（导入即注册），并照 `tests/test_demo_mapper.py` 补一组用例。

## 列名匹配与批次覆盖

表头与别名都先做同一套五步规范化：去首尾空格 → 全角转半角（NFKC）→ 去掉括号及括号内说明 →
去空白与标点 → 转小写。因此「联系电话（手机）」「 联系电话 (手机) 」「联系电话」落在同一个目标字段上。
匹配结果四个列表：`matched`（目标字段 → 命中列名）、`unmatched`（**确实没有对应目标字段**的列）、
`duplicate_columns`（归一后与已选列**重复**的第二种写法，同时附 `duplicate_header` warning）、
`missing_required`（必填字段在 `matched` 里缺失的字段名）。`ok` 要求三个缺口列表全空——
重复列同样阻断就绪，避免同一目标字段被两列重复写入。

`mapping_override` 是批次级覆盖，语义为「原始列名 → 目标字段」，**优先于别名**：先按原始列名精确命中，
再按规范化后的列名命中，剩下的列才走别名。写入用 `apply_override(batch, {...}, mapper)`，
它把覆盖合并回 `batch.mapping_override` 并立即校验收敛——目标字段不存在或两列撞同一字段都抛
`InvalidOverride`，不静默忽略。

## 对接点（其他工单）

- `upsert(session, cleaned)` 的 `session` 按 SQLAlchemy `Session` 语义设计（`add` / `flush` / `commit`）。
  本单用 `_MemorySession` 桩；接入工单 S2-DB 的真实 Session 时无需改映射器签名。
- `target_table` 对应业务表名；建表与迁移归 Alembic 工单，本单只声明字段契约（`TargetField`）。
- `ImportBatch` 对应 `import_batch` 表的进程内投影，`batch_id` / `org_id` / `site_id` 由导入任务工单提供。
- 五个来源映射器（会员名册、合同台账、租约台账、活动记录、互动记录）按 `DemoMapper` 的写法实现，
  各自 `source_type` 唯一，注册表在进程启动时导入一次即可。

## 目录

```text
app/imports/mapper.py          BaseMapper / 注册表 / 规范化与列名匹配
app/imports/batch.py           ImportBatch 与 apply_override 回写
app/imports/mappers/demo.py    DemoMapper 与内存目标表
tests/                         五个测试文件
docs/checks/                   测试日志、JUnit、AC 状态与截图
```
