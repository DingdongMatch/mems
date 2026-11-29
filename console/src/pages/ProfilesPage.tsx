import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { Card, Col, Input, List, Row, Space, Tag, Typography } from "antd";
import { consoleApi, formatTime } from "../api/client";
import {
  CursorControls,
  EmptyData,
  QueryState,
  useCursor,
} from "../components/QueryState";
import { SectionTitle } from "./OverviewPage";
import type { AgentProfile } from "../data/types";

export function ProfilesPage() {
  const [params] = useSearchParams();
  const [query, setQuery] = useState("");
  const [selectedKey, setSelectedKey] = useState<string | null>(
    params.get("identity"),
  );
  const pages = useCursor();
  const agentsQuery = useQuery({
    queryKey: ["console", "agents", query, pages.cursor],
    queryFn: () =>
      consoleApi.getAgents({ query, cursor: pages.cursor, limit: 20 }),
  });
  const agents = agentsQuery.data?.items ?? [];
  const selected =
    agents.find((agent) => agent.key === selectedKey) ?? agents[0];
  return (
    <QueryState query={agentsQuery}>
      <Card
        title={
          <SectionTitle
            title="Agent 画像中心"
            note="按完整 identity / namespace 查看 L2 摘要与来源 ID"
          />
        }
        extra={<Tag>本页 {agents.length} 个 identity</Tag>}
      >
        <Row gutter={[24, 24]}>
          <Col xs={24} md={8}>
            <Input.Search
              allowClear
              placeholder="按 Agent 名称搜索…"
              onSearch={(value) => {
                setQuery(value);
                pages.reset();
                setSelectedKey(null);
              }}
              enterButton
            />
            <List
              className="agent-list profile-agent-list"
              dataSource={agents}
              locale={{ emptyText: <EmptyData /> }}
              renderItem={(agent) => (
                <List.Item
                  className={
                    selected?.key === agent.key ? "selected-agent" : ""
                  }
                  onClick={() => setSelectedKey(agent.key)}
                >
                  <Space>
                    <span className="agent-avatar">
                      {agent.name.slice(0, 1).toUpperCase()}
                    </span>
                    <div>
                      <Typography.Text strong>{agent.name}</Typography.Text>
                      <Typography.Text type="secondary" className="block-text">
                        tenant {agent.tenantId ?? "未指定"} · user{" "}
                        {agent.userId ?? "未指定"}
                        {" · "}
                        {agent.namespace}
                      </Typography.Text>
                      <Typography.Text type="secondary" className="block-text">
                        L1 {agent.l1Count ?? "—"} · 摘要 {agent.summaryCount} ·
                        来源 {agent.sourceCount}
                      </Typography.Text>
                    </div>
                  </Space>
                </List.Item>
              )}
            />
            <CursorControls
              hasNext={!!agentsQuery.data?.has_more}
              hasPrevious={pages.hasPrevious}
              loading={agentsQuery.isFetching}
              onNext={() => pages.next(agentsQuery.data?.next_cursor)}
              onPrevious={pages.previous}
            />
          </Col>
          <Col xs={24} md={16}>
            {selected ? (
              <ProfileDetail key={selected.key} agent={selected} />
            ) : (
              <EmptyData description="选择一个 Agent identity 查看摘要" />
            )}
          </Col>
        </Row>
      </Card>
    </QueryState>
  );
}

function ProfileDetail({ agent }: { agent: AgentProfile }) {
  const pages = useCursor();
  const knowledge = useQuery({
    queryKey: ["console", "knowledge", agent.key, pages.cursor],
    queryFn: () =>
      consoleApi.getAgentKnowledge(agent, {
        cursor: pages.cursor,
        type: "summary",
        limit: 10,
      }),
  });
  return (
    <div className="profile-detail">
      <div className="profile-heading">
        <div>
          <Typography.Title level={4}>{agent.name}</Typography.Title>
          <Typography.Text type="secondary">{agent.scope}</Typography.Text>
        </div>
        <Tag>L2 摘要</Tag>
      </div>
      <Space wrap className="summary-tags">
        <Tag>摘要 {agent.summaryCount} 条</Tag>
        <Tag>来源 {agent.sourceCount} 条</Tag>
        <Tag>{agent.version}</Tag>
      </Space>
      <QueryState query={knowledge}>
        <List
          dataSource={knowledge.data?.items ?? []}
          locale={{
            emptyText: <EmptyData description="该 identity 暂无 L2 长期摘要" />,
          }}
          renderItem={(item) => (
            <List.Item>
              <div className="knowledge-item">
                <Typography.Text type="secondary">
                  L2 summary #{item.id}
                  {item.version == null
                    ? " · 摘要模型未记录版本号"
                    : " · v" + item.version}
                </Typography.Text>
                <Typography.Paragraph>{item.summary}</Typography.Paragraph>
                <Typography.Text type="secondary">来源 L1 ID</Typography.Text>
                <div className="source-list">
                  {item.source_l1_ids.length ? (
                    item.source_l1_ids.map((id) => <Tag key={id}>L1 #{id}</Tag>)
                  ) : (
                    <Typography.Text type="secondary">
                      未记录来源 ID
                    </Typography.Text>
                  )}
                </div>
                <Typography.Text type="secondary">
                  更新时间 {formatTime(item.last_verified_at)}
                </Typography.Text>
              </div>
            </List.Item>
          )}
        />
        <CursorControls
          hasNext={!!knowledge.data?.has_more}
          hasPrevious={pages.hasPrevious}
          loading={knowledge.isFetching}
          onNext={() => pages.next(knowledge.data?.next_cursor)}
          onPrevious={pages.previous}
        />
      </QueryState>
    </div>
  );
}
