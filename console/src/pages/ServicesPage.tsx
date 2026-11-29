import { useQuery } from "@tanstack/react-query";
import {
  Button,
  Card,
  Col,
  Descriptions,
  List,
  Row,
  Space,
  Typography,
} from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { consoleApi, formatTime } from "../api/client";
import { StatusTag } from "../components/StatusTag";
import { QueryState } from "../components/QueryState";
import { SectionTitle } from "./OverviewPage";

export function ServicesPage() {
  const query = useQuery({
    queryKey: ["console", "services"],
    queryFn: () => consoleApi.getServices(),
    refetchInterval: 15_000,
  });
  const configuration = query.data?.configuration;
  return (
    <QueryState query={query}>
      <Card
        title={
          <SectionTitle
            title="依赖服务"
            note="连通检查、当前进程观测与配置状态"
          />
        }
        extra={
          <Button
            icon={<ReloadOutlined />}
            loading={query.isFetching}
            onClick={() => query.refetch()}
          >
            刷新状态
          </Button>
        }
      >
        <Row gutter={[10, 10]}>
          {query.data?.services.map((service) => (
            <Col xs={24} sm={12} lg={6} key={service.name}>
              <Card size="small" className="service-card">
                <Space
                  orientation="vertical"
                  size={6}
                  style={{ width: "100%" }}
                >
                  <Space
                    style={{ width: "100%", justifyContent: "space-between" }}
                  >
                    <Typography.Text strong>{service.name}</Typography.Text>
                    <StatusTag status={service.status} />
                  </Space>
                  <Typography.Title level={4}>{service.value}</Typography.Title>
                  <Typography.Text type="secondary">
                    {service.note}
                  </Typography.Text>
                </Space>
              </Card>
            </Col>
          ))}
        </Row>
      </Card>
      <Row gutter={[14, 14]}>
        <Col xs={24} lg={12}>
          <Card
            title={
              <SectionTitle title="运行配置摘要" note="只读、非敏感配置" />
            }
          >
            <Descriptions column={1} size="small">
              <Descriptions.Item label="应用环境">
                {configuration?.environment ?? "—"}
              </Descriptions.Item>
              <Descriptions.Item label="进程内 Worker">
                {configuration?.outbox_worker_enabled ? "已启用" : "未启用"}
              </Descriptions.Item>
              <Descriptions.Item label="请求体上限">
                {configuration?.request_max_bytes ?? "—"} bytes
              </Descriptions.Item>
              <Descriptions.Item label="记忆正文上限">
                {configuration?.memory_content_max_chars ?? "—"} 字符
              </Descriptions.Item>
              <Descriptions.Item label="归档年龄">
                {configuration?.archive_days ?? "—"} 天
              </Descriptions.Item>
              <Descriptions.Item label="访问认证">
                {configuration?.authentication ?? "—"}
              </Descriptions.Item>
            </Descriptions>
          </Card>
        </Col>
        <Col xs={24} lg={12}>
          <Card
            title={
              <SectionTitle
                title="本次检查结果"
                note="当前快照；不推断未采集的历史事件"
              />
            }
          >
            <List
              size="small"
              dataSource={Object.entries(query.data?.checks ?? {})}
              renderItem={([name, check]) => (
                <List.Item>
                  <Typography.Text>{name}</Typography.Text>
                  <StatusTag status={check.status} />
                </List.Item>
              )}
            />
            <Typography.Text type="secondary">
              检查时间 {formatTime(query.data?.generated_at)}
            </Typography.Text>
          </Card>
        </Col>
      </Row>
    </QueryState>
  );
}
