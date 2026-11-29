import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Card,
  Col,
  DatePicker,
  Descriptions,
  Row,
  Space,
  Table,
  Tag,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { consoleApi, formatCount } from "../api/client";
import { IdentityFilter, identityParams } from "../components/IdentityFilter";
import { MetricCard } from "../components/MetricCard";
import {
  CursorControls,
  EmptyData,
  QueryState,
  useCursor,
} from "../components/QueryState";
import { StatusTag } from "../components/StatusTag";
import { SectionTitle } from "./OverviewPage";
import type { AgentProfile, ArchiveBatch } from "../data/types";

export function ArchivesPage() {
  const [identity, setIdentity] = useState<AgentProfile>();
  const [dates, setDates] = useState<{
    start_date?: string;
    end_date?: string;
  }>({});
  const pages = useCursor();
  const scope = identityParams(identity);
  const archives = useQuery({
    queryKey: ["console", "archives", scope, dates, pages.cursor],
    queryFn: () =>
      consoleApi.getArchives({
        ...scope,
        ...dates,
        cursor: pages.cursor,
        limit: 20,
      }),
  });
  const pipeline = useQuery({
    queryKey: ["console", "pipeline", scope],
    queryFn: () => consoleApi.getPipeline(scope),
  });
  const services = useQuery({
    queryKey: ["console", "services"],
    queryFn: () => consoleApi.getServices(),
  });
  const metrics = pipeline.data?.memory_counts;
  const configuration = services.data?.configuration;
  const columns: ColumnsType<ArchiveBatch> = [
    { title: "批次", dataIndex: "id", render: (id) => "#" + id },
    {
      title: "Agent / identity",
      dataIndex: "agent",
      render: (_, item) => (
        <span>
          {item.agent}
          <span className="block-text secondary-copy">{item.scope}</span>
        </span>
      ),
    },
    { title: "记录数", dataIndex: "count" },
    { title: "归档时间", dataIndex: "time" },
    {
      title: "来源指针",
      render: (_, item) =>
        item.sourcePointerComplete == null
          ? "未扫描验证"
          : item.sourcePointerComplete
            ? "完整"
            : "不完整",
    },
    {
      title: "状态",
      dataIndex: "status",
      render: (status) => <StatusTag status={status} />,
    },
  ];
  return (
    <Space orientation="vertical" size={14} className="page-stack">
      <div className="read-only-notice">
        浏览 JSONL 归档批次与自动处理结果。首期仅支持查看。
      </div>
      <IdentityFilter
        value={identity}
        onChange={(value) => {
          setIdentity(value);
          pages.reset();
        }}
      />
      <QueryState query={pipeline}>
        <Row gutter={[12, 12]}>
          <Col xs={24} md={8}>
            <MetricCard
              label="累计归档记录"
              value={formatCount(metrics?.archive_records)}
              note="L3 已提交批次的记录数"
            />
          </Col>
          <Col xs={24} md={8}>
            <MetricCard
              label="累计归档批次"
              value={formatCount(metrics?.archive_batches)}
              note="当前 identity 范围"
            />
          </Col>
          <Col xs={24} md={8}>
            <MetricCard
              label="L1 待归档"
              value={formatCount(metrics?.pending_archive)}
              note="达到配置归档年龄的记录数"
            />
          </Col>
        </Row>
      </QueryState>
      <Card
        title={
          <SectionTitle
            title="归档批次"
            note="最近提交的 L3 JSONL 元数据；不读取归档原文"
          />
        }
        extra={<Tag>只读观测</Tag>}
      >
        <Space className="filter-row">
          <DatePicker.RangePicker
            aria-label="归档时间范围"
            showTime
            onChange={(range) => {
              setDates({
                start_date: range?.[0]?.toISOString(),
                end_date: range?.[1]?.toISOString(),
              });
              pages.reset();
            }}
          />
        </Space>
        <QueryState query={archives}>
          <Table
            rowKey="id"
            size="small"
            pagination={false}
            scroll={{ x: 900 }}
            columns={columns}
            dataSource={archives.data?.items ?? []}
            locale={{
              emptyText: <EmptyData description="当前筛选条件下暂无归档批次" />,
            }}
          />
          <CursorControls
            hasNext={!!archives.data?.has_more}
            hasPrevious={pages.hasPrevious}
            loading={archives.isFetching}
            onNext={() => pages.next(archives.data?.next_cursor)}
            onPrevious={pages.previous}
          />
        </QueryState>
      </Card>
      <Card
        title={
          <SectionTitle
            title="自动处理配置"
            note="来源指针完整率尚未采集，不以 100% 代替未知值"
          />
        }
      >
        <QueryState query={services}>
          <Descriptions column={{ xs: 1, md: 2 }} size="small">
            <Descriptions.Item label="归档计划">
              {configuration?.scheduler_enabled
                ? "每日 " + configuration.archive_schedule + "（调度器时区）"
                : "调度器未启用"}
            </Descriptions.Item>
            <Descriptions.Item label="归档年龄">
              {configuration?.archive_days ?? "—"} 天
            </Descriptions.Item>
            <Descriptions.Item label="蒸馏阈值">
              {configuration?.distill_threshold ?? "—"} 条
            </Descriptions.Item>
            <Descriptions.Item label="高价值阈值">
              {configuration?.distill_high_importance_threshold ?? "—"}
            </Descriptions.Item>
          </Descriptions>
        </QueryState>
      </Card>
    </Space>
  );
}
