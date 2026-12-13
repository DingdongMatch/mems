# 数据库初始化与重置

Mems 处于研发实验阶段，尚未发布正式版本。数据库结构可能变化，目前不提供兼容升级路径、迁移或历史回填脚本。结构不兼容时，直接重建本地开发数据。

## 初始化空数据库

先启动 PostgreSQL，检查 `.env` 中的 `DATABASE_URL`，再运行：

```bash
uv run python scripts/init_db.py
```

命令创建当前表、索引、约束、蒸馏结构标记和 ready 词法索引状态，并创建配置的 L3 目录。重复执行会校验兼容结构并保留数据；遇到不兼容或不完整结构时拒绝继续。

API 与 worker 启动时只校验结构，不创建表、修补标记或转换已有数据。

## 只读校验

```bash
uv run python scripts/init_db.py --check
```

只检查结构，不创建表、标记或存储目录。它不会逐条检查派生索引内容，也不调用模型。

## 清空开发状态

先停止 API 和**全部 worker**，然后预览当前配置的目标：

```bash
uv run python scripts/reset_dev_state.py
```

检查数据库地址和目录后，执行重置：

```bash
uv run python scripts/reset_dev_state.py --yes
```

命令先检查全部目标，再依次清理：

| 存储 | 删除范围 | 保留内容 |
| --- | --- | --- |
| Redis | `mems:*` 键及配置的 L0 事件流 | 其他键 |
| Qdrant | `agent_*` 集合 | 其他集合 |
| L3 | 配置的归档目录内容 | 归档目录本身和其他目录 |
| PostgreSQL | 所有 `mems_` 前缀表，包括已废弃的旧表 | 其他表 |

PostgreSQL 的删除与建表在同一事务中完成。初始只保留蒸馏结构标记和 ready 词法状态两行；记忆与流水线业务表为空。命令不写演示数据，不调用模型，不启动服务。

只允许 `APP_ENV=development` 或 `test`。test 环境必须使用名称以 `_test` 结尾的数据库；这种数据库也必须设置 `APP_ENV=test`。任一步失败立即停止，修复原因后可重复执行。Redis、Qdrant、L3 与 PostgreSQL 的跨存储删除无法整体回滚。

## 重置后继续开发

运行 `init_db.py --check`，然后用相同代码与配置启动 API 和独立 worker。按照[快速开始](../quick-start.md)写入新的测试记忆。

[L3 再蒸馏](../api/redistill.md)是知识处理操作：用当前模型重新提取归档来源。它不是数据库升级，也不能恢复重置时删除的归档。
