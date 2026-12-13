# 贡献指南

项目处于研发实验阶段，尚无正式版本。结构不兼容时重置开发数据，不添加旧库升级或历史回填流程。详见[数据库生命周期](./database.md)。

## 本地开发

```bash
uv sync
cp .env.example .env
docker compose up -d
uv run python scripts/init_db.py  # API/worker 启动前必须显式初始化
uv run python -m mems.main
```

## 质量检查

```bash
uv run pytest
uv run ruff check src/ tests/ scripts/
uv run mypy src/
npm --prefix docs ci
npm --prefix docs run build
```

## 提交贡献

1. 创建功能分支
2. 保持改动最小且聚焦
3. 补充或更新测试
4. 确保 lint 和测试通过
5. 提交 PR，说明修改背景、行为变化和验证方式

如果改动会影响接入方式、架构含义或公开接口，请同步更新文档站内容。

SQL 测试需要专用 PostgreSQL _test 库；其他外部依赖使用 Fake。文档变更检查中英文同步、站内链接与实际 API 契约。
