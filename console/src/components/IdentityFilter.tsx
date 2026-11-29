import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Select } from "antd";
import { consoleApi, tenantParams } from "../api/client";
import type { AgentProfile } from "../data/types";

export function identityParams(agent?: AgentProfile) {
  return agent
    ? {
        ...tenantParams(agent.tenantId),
        agent_id: agent.agentId ?? agent.name,
        user_id: agent.userId,
        namespace: agent.namespaceSegments,
      }
    : {};
}

export function IdentityFilter({
  value,
  onChange,
}: {
  value?: AgentProfile;
  onChange: (value?: AgentProfile) => void;
}) {
  const [search, setSearch] = useState("");
  const query = useQuery({
    queryKey: ["console", "identity-options", search],
    queryFn: () => consoleApi.getAgents({ query: search, limit: 50 }),
  });
  const items = query.data?.items ?? [];
  const options =
    value && !items.some((item) => item.key === value.key)
      ? [value, ...items]
      : items;
  return (
    <Select
      aria-label="筛选 Agent identity"
      style={{ width: "min(100%, 440px)" }}
      allowClear
      showSearch={{ filterOption: false, onSearch: setSearch }}
      placeholder="全部 identity（输入 Agent 名称搜索）"
      value={value?.key}
      loading={query.isFetching}
      notFoundContent={query.isError ? "无法加载 identity" : "暂无 identity"}
      options={options.map((item) => ({
        value: item.key,
        label:
          item.name +
          " · tenant " +
          (item.tenantId ?? "未指定") +
          " · " +
          (item.userId ?? "未指定 user") +
          " · " +
          item.namespace,
      }))}
      onChange={(key) => onChange(options.find((item) => item.key === key))}
    />
  );
}
