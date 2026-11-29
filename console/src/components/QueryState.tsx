import { useState } from "react";
import { Alert, Button, Empty, Input, Skeleton, Space, Typography } from "antd";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, formatTime, setConsoleToken } from "../api/client";
import type { ConsoleEnvelope } from "../data/types";

interface QueryResult {
  isPending: boolean;
  isError: boolean;
  error: Error | null;
  data?: ConsoleEnvelope;
  refetch: () => unknown;
}

export function QueryState({
  query,
  children,
}: {
  query: QueryResult;
  children: React.ReactNode;
}) {
  const [token, setToken] = useState("");
  const queryClient = useQueryClient();
  if (query.isPending) return <Skeleton active paragraph={{ rows: 8 }} />;
  if (query.isError) {
    const auth = query.error instanceof ApiError && query.error.status === 401;
    const connect = () => {
      setConsoleToken(token);
      setToken("");
      queryClient.resetQueries({ queryKey: ["console"] });
    };
    return (
      <Alert
        type="error"
        showIcon
        title={query.error?.message ?? "无法加载控制台数据"}
        description={
          <Space orientation="vertical">
            {query.error instanceof ApiError && query.error.requestId && (
              <Typography.Text type="secondary">
                请求 ID：{query.error.requestId}
              </Typography.Text>
            )}
            {auth && (
              <Space>
                <Input.Password
                  aria-label="控制台访问令牌"
                  autoComplete="off"
                  placeholder="控制台访问令牌"
                  value={token}
                  onChange={(event) => setToken(event.target.value)}
                  onPressEnter={connect}
                />
                <Button type="primary" onClick={connect}>
                  连接
                </Button>
              </Space>
            )}
            <Button onClick={() => query.refetch()}>重新加载</Button>
          </Space>
        }
      />
    );
  }
  const unavailable = query.data?.checks.database?.status !== "healthy";
  return (
    <Space orientation="vertical" size={14} className="page-stack">
      {query.data?.status === "degraded" && (
        <Alert
          type="warning"
          showIcon
          title={
            unavailable
              ? "数据库指标暂不可用，未知值显示为 —。当前列表无法读取。"
              : "部分依赖处于降级状态，可在服务状态中查看详情。"
          }
        />
      )}
      <div className="data-updated">
        <Typography.Text type="secondary">
          更新于 {formatTime(query.data?.generated_at)}
        </Typography.Text>
      </div>
      {children}
    </Space>
  );
}

export function EmptyData({
  description = "当前查询范围暂无数据",
}: {
  description?: string;
}) {
  return (
    <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={description} />
  );
}

export function CursorControls({
  hasNext,
  hasPrevious,
  onNext,
  onPrevious,
  loading = false,
}: {
  hasNext: boolean;
  hasPrevious: boolean;
  onNext: () => void;
  onPrevious: () => void;
  loading?: boolean;
}) {
  return (
    <Space className="cursor-controls">
      <Button disabled={!hasPrevious || loading} onClick={onPrevious}>
        上一页
      </Button>
      <Button disabled={!hasNext || loading} onClick={onNext}>
        下一页
      </Button>
    </Space>
  );
}

export function useCursor() {
  const [history, setHistory] = useState<string[]>([]);
  return {
    cursor: history.at(-1),
    hasPrevious: history.length > 0,
    next: (value?: string | null) => {
      if (value) setHistory((items) => [...items, value]);
    },
    previous: () => setHistory((items) => items.slice(0, -1)),
    reset: () => setHistory([]),
  };
}
