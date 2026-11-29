import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Button,
  Card,
  Col,
  Descriptions,
  Drawer,
  Row,
  Select,
  Space,
  Table,
  Typography,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { consoleApi, formatCount, formatTime, scopeLabel } from "../api/client";
import { IdentityFilter, identityParams } from "../components/IdentityFilter";
import { MetricCard } from "../components/MetricCard";
import { PipelineFlow } from "../components/PipelineFlow";
import {
  CursorControls,
  EmptyData,
  QueryState,
  useCursor,
} from "../components/QueryState";
import { StatusTag } from "../components/StatusTag";
import { SectionTitle } from "./OverviewPage";
import type { AgentProfile, OutboxItem, TraceRecord } from "../data/types";

const eventTypes = [
  "vector_sync",
  "vector_delete",
  "distill_agent",
  "distill_due",
  "archive_agent",
];
export function PipelinePage() {
  const [identity, setIdentity] = useState<AgentProfile>();
  const [status, setStatus] = useState<string>();
  const [eventType, setEventType] = useState<string>();
  const [selectedId, setSelectedId] = useState<string>();
  const [eventId, setEventId] = useState<number>();
  const pages = useCursor();
  const scope = identityParams(identity);
  const pipeline = useQuery({
    queryKey: ["console", "pipeline", scope],
    queryFn: () => consoleApi.getPipeline(scope),
    refetchInterval: 15_000,
  });
  const events = useQuery({
    queryKey: ["console", "outbox", scope, status, eventType, pages.cursor],
    queryFn: () =>
      consoleApi.getOutbox({
        ...scope,
        status,
        event_type: eventType,
        cursor: pages.cursor,
        limit: 10,
      }),
  });
  const data = pipeline.data;
  const selected =
    data?.traces.find((item) => item.id === selectedId) ?? data?.traces[0];
  const columns: ColumnsType<TraceRecord> = [
    { title: "来源", dataIndex: "id", render: (id) => "L1 #" + id },
    {
      title: "Agent / identity",
      render: (_, item) => (
        <span>
          {item.agent}
          <span className="block-text secondary-copy">
            {scopeLabel(
              item.tenant_id ?? null,
              item.user_id ?? null,
              item.namespace_segments,
            )}
          </span>
        </span>
      ),
    },
    { title: "当前步骤", dataIndex: "step" },
    {
      title: "状态",
      dataIndex: "status",
      render: (value) => <StatusTag status={value} />,
    },
    {
      title: "",
      key: "action",
      render: (_, item) => (
        <Button type="link" size="small" onClick={() => setSelectedId(item.id)}>
          追踪
        </Button>
      ),
    },
  ];
  const eventColumns: ColumnsType<OutboxItem> = [
    { title: "事件 ID", dataIndex: "id" },
    { title: "类型", dataIndex: "event_type" },
    {
      title: "Tenant / Agent / user",
      render: (_, item) =>
        (item.tenant_id ?? "未指定 tenant") +
        " / " +
        (item.agent_id ?? "全局触发器") +
        " / " +
        (item.user_id ?? "未指定"),
    },
    {
      title: "状态",
      dataIndex: "status",
      render: (value) => <StatusTag status={value} />,
    },
    { title: "尝试次数", dataIndex: "attempts" },
    { title: "下次可用 / 租约", dataIndex: "available_at", render: formatTime },
    {
      title: "",
      key: "action",
      render: (_, item) => (
        <Button type="link" size="small" onClick={() => setEventId(item.id)}>
          详情
        </Button>
      ),
    },
  ];
  return (
    <Space orientation="vertical" size={14} className="page-stack">
      <IdentityFilter
        value={identity}
        onChange={(value) => {
          setIdentity(value);
          pages.reset();
          setSelectedId(undefined);
        }}
      />
      <QueryState query={pipeline}>
        <Row gutter={[12, 12]}>
          <Col xs={24} md={8}>
            <MetricCard
              label="L1 待向量同步"
              value={formatCount(data?.memory_counts.pending_vector)}
              note={
                "同步失败 " +
                formatCount(data?.memory_counts.failed_vector) +
                " 条"
              }
            />
          </Col>
          <Col xs={24} md={8}>
            <MetricCard
              label="L1 待蒸馏"
              value={formatCount(data?.memory_counts.pending_distill)}
              note="未蒸馏且未归档的记录"
            />
          </Col>
          <Col xs={24} md={8}>
            <MetricCard
              label="L1 待归档"
              value={formatCount(data?.memory_counts.pending_archive)}
              note="已达到配置归档年龄的记录"
            />
          </Col>
        </Row>
        <Card
          title={
            <SectionTitle
              title="四层处理状态"
              note="按当前 identity 范围汇总"
            />
          }
        >
          <PipelineFlow layers={data?.layers ?? []} />
          <Typography.Text type="secondary">
            最老 pending 事件创建于 {formatTime(data?.oldest_pending_at)}
          </Typography.Text>
        </Card>
        <Row gutter={[14, 14]}>
          <Col xs={24} lg={14}>
            <Card
              title={
                <SectionTitle
                  title="最近处理记录"
                  note="最近 20 条 L1 的持久化状态"
                />
              }
            >
              <Table
                rowKey="id"
                size="small"
                pagination={false}
                scroll={{ x: 550 }}
                columns={columns}
                dataSource={data?.traces ?? []}
                locale={{ emptyText: <EmptyData /> }}
              />
            </Card>
          </Col>
          <Col xs={24} lg={10}>
            <Card
              title={
                <SectionTitle
                  title="处理轨迹"
                  note={
                    selected
                      ? "L1 #" + selected.id + " · " + selected.agent
                      : "请选择来源记录"
                  }
                />
              }
            >
              {selected ? (
                <div className="trace-list">
                  {selected.steps.map((step) => (
                    <div className="trace-step" key={step}>
                      <span className="trace-dot" />
                      <div>
                        <Typography.Text strong>
                          {step.split(" · ")[0]}
                        </Typography.Text>
                        <Typography.Text
                          type="secondary"
                          className="block-text"
                        >
                          {step.split(" · ").slice(1).join(" · ")}
                        </Typography.Text>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <EmptyData />
              )}
              <Typography.Text type="secondary">
                当前状态快照；未采集每次 claim / 重试历史。
              </Typography.Text>
            </Card>
          </Col>
        </Row>
      </QueryState>
      <Card
        title={
          <SectionTitle
            title="Outbox 事件"
            note={
              events.data?.all_tenants
                ? "全局事件，包含全局调度触发器"
                : "当前 tenant 的事件，不含全局调度触发器"
            }
          />
        }
      >
        <Space wrap className="filter-row">
          <Select
            aria-label="事件状态"
            allowClear
            placeholder="全部状态"
            value={status}
            style={{ width: 140 }}
            options={["pending", "claimed", "done", "dead"].map((value) => ({
              value,
              label: value,
            }))}
            onChange={(value) => {
              setStatus(value);
              pages.reset();
            }}
          />
          <Select
            aria-label="事件类型"
            allowClear
            placeholder="全部事件类型"
            value={eventType}
            style={{ width: 180 }}
            options={eventTypes.map((value) => ({ value, label: value }))}
            onChange={(value) => {
              setEventType(value);
              pages.reset();
            }}
          />
          <Button loading={events.isFetching} onClick={() => events.refetch()}>
            刷新事件
          </Button>
        </Space>
        <QueryState query={events}>
          <Table
            rowKey="id"
            size="small"
            pagination={false}
            scroll={{ x: 850 }}
            columns={eventColumns}
            dataSource={events.data?.items ?? []}
            locale={{
              emptyText: <EmptyData description="当前筛选条件下暂无事件" />,
            }}
          />
          <CursorControls
            hasNext={!!events.data?.has_more}
            hasPrevious={pages.hasPrevious}
            loading={events.isFetching}
            onNext={() => pages.next(events.data?.next_cursor)}
            onPrevious={pages.previous}
          />
        </QueryState>
      </Card>
      <Drawer
        title={"Outbox 事件 #" + eventId}
        open={eventId !== undefined}
        onClose={() => setEventId(undefined)}
        size="large"
      >
        {eventId !== undefined && <EventDetail key={eventId} id={eventId} />}
      </Drawer>
    </Space>
  );
}

function EventDetail({ id }: { id: number }) {
  const query = useQuery({
    queryKey: ["console", "outbox-event", id],
    queryFn: () => consoleApi.getOutboxEvent(id),
  });
  if (query.isPending)
    return <Typography.Text>正在读取事件状态…</Typography.Text>;
  if (query.isError)
    return (
      <Space orientation="vertical">
        <Typography.Text type="danger">{query.error.message}</Typography.Text>
        <Button onClick={() => query.refetch()}>重试</Button>
      </Space>
    );
  const item = query.data;
  return (
    <Descriptions
      column={1}
      size="small"
      bordered
      items={[
        { key: "type", label: "类型", children: item.event_type },
        {
          key: "tenant",
          label: "Tenant",
          children: item.tenant_id ?? "未指定",
        },
        { key: "agent", label: "Agent", children: item.agent_id ?? "—" },
        { key: "user", label: "User", children: item.user_id ?? "未指定" },
        {
          key: "namespace",
          label: "Namespace",
          children: item.namespace_segments.join(" / ") || "默认分区",
        },
        {
          key: "status",
          label: "状态",
          children: <StatusTag status={item.status} />,
        },
        { key: "attempts", label: "尝试次数", children: item.attempts },
        {
          key: "owner",
          label: "Owner",
          children: item.owner_present ? "已分配（标识已隐藏）" : "未分配",
        },
        {
          key: "lease",
          label: "租约截止",
          children: formatTime(item.lease_until),
        },
        {
          key: "available",
          label: "可用时间",
          children: formatTime(item.available_at),
        },
        {
          key: "created",
          label: "创建时间",
          children: formatTime(item.created_at),
        },
        { key: "dead", label: "死信时间", children: formatTime(item.dead_at) },
        {
          key: "error",
          label: "错误类别",
          children: item.last_error_category ?? "无",
        },
      ]}
    />
  );
}
