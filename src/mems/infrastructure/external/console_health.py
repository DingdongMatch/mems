"""Bounded console health observations; no model inference or global scans."""

from __future__ import annotations

import asyncio
from typing import Any

from mems.domain.ports import HealthCheckPort, SchedulerPort, VectorStorePort, WorkingMemoryStore


class ConsoleHealthProbe:
    def __init__(
        self,
        database: HealthCheckPort,
        store: WorkingMemoryStore,
        vector: VectorStorePort,
        scheduler: SchedulerPort,
        *,
        worker_enabled: bool,
        worker_running: bool,
        scheduler_enabled: bool,
        embedding_provider: str,
        llm_enabled: bool,
        archive_schedule: str,
    ) -> None:
        self._database, self._store, self._vector, self._scheduler = (
            database,
            store,
            vector,
            scheduler,
        )
        self._worker_enabled, self._worker_running = worker_enabled, worker_running
        self._scheduler_enabled, self._embedding_provider = scheduler_enabled, embedding_provider
        self._llm_enabled, self._archive_schedule = llm_enabled, archive_schedule

    async def checks(self) -> dict[str, dict[str, Any]]:
        checks: dict[str, dict[str, Any]] = {"api": {"status": "healthy", "value": "HTTP 200"}}
        try:
            self._database.healthcheck()
            checks["database"] = {
                "status": "healthy",
                "value": "已连接",
                "detail": "SQL 连接检查通过",
            }
        except Exception:
            checks["database"] = {
                "status": "unavailable",
                "value": "不可用",
                "detail": "数据库连接不可用，SQL 指标返回未知值",
            }

        async def check(name: str, operation):
            try:
                await asyncio.wait_for(operation(), timeout=5)
                return name, {"status": "healthy", "value": "已连接", "detail": "依赖连通检查通过"}
            except Exception:
                return name, {
                    "status": "unavailable",
                    "value": "不可用",
                    "detail": "依赖检查失败或超时",
                }

        checks.update(
            await asyncio.gather(
                check("redis", self._store.ping), check("qdrant", self._vector.get_collections)
            )
        )
        if self._worker_enabled:
            checks["worker"] = {
                "status": "healthy" if self._worker_running else "degraded",
                "value": "进程内运行中" if self._worker_running else "进程内已停止",
                "detail": "仅观测当前 API 进程；未采集独立 worker 心跳",
            }
        else:
            checks["worker"] = {
                "status": "unknown",
                "value": "进程内未启用",
                "detail": "可由独立 worker 消费；实例数与心跳尚未采集",
            }
        try:
            running = self._scheduler.is_running() and self._scheduler.has_archive_job()
            checks["scheduler"] = {
                "status": ("healthy" if running else "degraded")
                if self._scheduler_enabled
                else "disabled",
                "value": "归档计划已注册" if running else "未运行",
                "detail": self._archive_schedule if self._scheduler_enabled else "调度器配置已关闭",
            }
        except Exception:
            checks["scheduler"] = {
                "status": "unavailable",
                "value": "检查失败",
                "detail": "归档计划状态不可用",
            }
        checks["embedding"] = {
            "status": "configured",
            "value": self._embedding_provider,
            "detail": "仅展示配置；未执行模型推理或计费请求",
        }
        checks["llm"] = {
            "status": "configured" if self._llm_enabled else "disabled",
            "value": "已配置" if self._llm_enabled else "未启用",
            "detail": "自动蒸馏为可选能力；此检查不调用 LLM",
        }
        return checks
