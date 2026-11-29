import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Button,
  Card,
  Col,
  Divider,
  Input,
  List,
  Row,
  Space,
  Typography,
} from "antd";
import { ArrowRightOutlined, SearchOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router-dom";
import { consoleApi, formatCount, scopeLabel } from "../api/client";
import { MetricCard } from "../components/MetricCard";
import { PipelineFlow } from "../components/PipelineFlow";
import { EmptyData, QueryState } from "../components/QueryState";
import type { OutboxCounts } from "../data/types";

export function pendingCount(counts?: OutboxCounts) {
  return counts
    ? Object.values(counts).reduce(
        (sum, item) => sum + (item.pending ?? 0) + (item.claimed ?? 0),
        0,
      )
    : null;
}

export function OverviewPage() {
  const navigate = useNavigate();
  const overview = useQuery({
    queryKey: ["console", "overview"],
    queryFn: () => consoleApi.getOverview(),
    refetchInterval: 15_000,
  });
  const data = overview.data;
  const agents = data?.agents ?? [];
  const [selectedKey, setSelectedKey] = useState<string>();
  const [query, setQuery] = useState("");
  const selected = agents.find((item) => item.key === selectedKey) ?? agents[0];
  const filtered = agents.filter((agent) =>
    agent.name.toLowerCase().includes(query.toLowerCase()),
  );
  const tasks = Object.entries(data?.outbox_counts ?? {}).map(
    ([type, counts]) => ({
      type,
      pending: (counts.pending ?? 0) + (counts.claimed ?? 0),
      dead: counts.dead ?? 0,
    }),
  );
  return (
    <QueryState query={overview}>
      <Row gutter={[12, 12]}>
        <Col xs={24} md={8}>
          <MetricCard
            label="近 24 小时记忆写入"
            value={formatCount(data?.memory_counts.l1_new)}
            note="已提交的 L1 记录数"
          />
        </Col>
        <Col xs={24} md={8}>
          <MetricCard
            label="待处理 Outbox"
            value={formatCount(
              data?.checks.database?.status === "healthy"
                ? pendingCount(data?.outbox_counts)
                : null,
            )}
            note={
              data?.all_tenants
                ? "全局 pending + claimed 事件"
                : "当前 tenant pending + claimed 事件"
            }
          />
        </Col>
        <Col xs={24} md={8}>
          <MetricCard
            label="近 24 小时归档批次"
            value={formatCount(data?.memory_counts.archive_batches_new)}
            note="已提交的 L3 归档批次"
          />
        </Col>
      </Row>
      <Card
        title={
          <SectionTitle
            title="记忆流水线"
            note="四层冷热解耦 · 当前积压与处理状态"
          />
        }
        extra={
          <Button type="link" onClick={() => navigate("/pipeline")}>
            查看流水线 <ArrowRightOutlined />
          </Button>
        }
      >
        <PipelineFlow layers={data?.layers ?? []} />
        <div className="flow-strip">
          <span>L1 持久化</span>
          <span>→</span>
          <span>Outbox 异步处理</span>
          <span>→</span>
          <span>向量同步 / L2 蒸馏 / L3 归档</span>
        </div>
      </Card>
      <Row gutter={[14, 14]}>
        <Col xs={24} lg={12}>
          <Card
            title={
              <SectionTitle title="后台任务" note="按事件类型统计当前状态" />
            }
            extra={
              <Button type="link" onClick={() => navigate("/pipeline")}>
                全部任务 <ArrowRightOutlined />
              </Button>
            }
          >
            <List
              size="small"
              locale={{
                emptyText: (
                  <EmptyData description="当前查询范围暂无 Outbox 事件" />
                ),
              }}
              dataSource={tasks}
              renderItem={(item) => (
                <List.Item>
                  <Typography.Text>{item.type}</Typography.Text>
                  <Typography.Text strong>
                    {item.pending} 待处理
                  </Typography.Text>
                  <Typography.Text type={item.dead ? "danger" : "secondary"}>
                    {item.dead} 死信
                  </Typography.Text>
                </List.Item>
              )}
            />
          </Card>
        </Col>
        <Col xs={24} lg={12}>
          <Card
            title={
              <SectionTitle
                title="最近记忆"
                note="已知最新状态，非逐次处理历史"
              />
            }
            extra={
              <Button type="link" onClick={() => navigate("/pipeline")}>
                查看轨迹 <ArrowRightOutlined />
              </Button>
            }
          >
            <List
              size="small"
              dataSource={data?.traces ?? []}
              locale={{ emptyText: <EmptyData /> }}
              renderItem={(item) => (
                <List.Item>
                  <Typography.Text type="secondary">
                    L1 #{item.id}
                  </Typography.Text>
                  <div className="event-copy">
                    <Typography.Text>{item.agent}</Typography.Text>
                    <Typography.Text type="secondary">
                      {scopeLabel(
                        item.tenant_id ?? null,
                        item.user_id ?? null,
                        item.namespace_segments,
                      )}
                    </Typography.Text>
                    <Typography.Text type="secondary">
                      {item.step} · {item.status}
                    </Typography.Text>
                  </div>
                </List.Item>
              )}
            />
          </Card>
        </Col>
      </Row>
      <Card
        title={
          <SectionTitle
            title="Agent 画像速览"
            note="最近一页 identity 的 L2 摘要预览"
          />
        }
        extra={
          <Button type="link" onClick={() => navigate("/profiles")}>
            打开画像中心 <ArrowRightOutlined />
          </Button>
        }
      >
        <Row gutter={[20, 20]}>
          <Col xs={24} md={8}>
            <Input
              prefix={<SearchOutlined />}
              placeholder="筛选当前列表的 Agent…"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <List
              className="agent-list"
              dataSource={filtered}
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
                        摘要 {agent.summaryCount} · 来源 {agent.sourceCount}
                      </Typography.Text>
                    </div>
                  </Space>
                </List.Item>
              )}
            />
          </Col>
          <Col xs={24} md={16}>
            {selected ? (
              <div className="profile-summary">
                <Typography.Title level={4}>{selected.name}</Typography.Title>
                <Typography.Text type="secondary">
                  {selected.scope}
                </Typography.Text>
                <Space wrap className="summary-tags">
                  <Typography.Text className="soft-tag">
                    {selected.namespace}
                  </Typography.Text>
                  <Typography.Text className="soft-tag">
                    {selected.version}
                  </Typography.Text>
                </Space>
                <Divider />
                <Typography.Text type="secondary">L2 长期摘要</Typography.Text>
                <Typography.Paragraph>{selected.summary}</Typography.Paragraph>
                <Typography.Text type="secondary">
                  最近更新 {selected.updatedAt}
                </Typography.Text>
                <div>
                  <Button
                    type="link"
                    onClick={() =>
                      navigate("/profiles?identity=" + selected.key)
                    }
                  >
                    查看摘要与来源 ID <ArrowRightOutlined />
                  </Button>
                </div>
              </div>
            ) : (
              <EmptyData description="尚无可查看的 Agent 画像" />
            )}
          </Col>
        </Row>
      </Card>
    </QueryState>
  );
}

export function SectionTitle({ title, note }: { title: string; note: string }) {
  return (
    <div>
      <Typography.Text strong>{title}</Typography.Text>
      <Typography.Text type="secondary" className="section-note">
        {note}
      </Typography.Text>
    </div>
  );
}
