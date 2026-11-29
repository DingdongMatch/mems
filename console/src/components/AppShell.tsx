import { useMemo } from "react";
import {
  App as AntApp,
  Avatar,
  Badge,
  Breadcrumb,
  ConfigProvider,
  Layout,
  Menu,
  Space,
  Tag,
  Typography,
} from "antd";
import type { MenuProps } from "antd";
import {
  AppstoreOutlined,
  ClusterOutlined,
  DatabaseOutlined,
  DeploymentUnitOutlined,
  HeartOutlined,
  RadarChartOutlined,
} from "@ant-design/icons";
import { useLocation, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { consoleApi, useMock } from "../api/client";
import { StatusTag } from "./StatusTag";

const { Header, Sider, Content } = Layout;

const menuItems: MenuProps["items"] = [
  { key: "/", icon: <AppstoreOutlined />, label: "系统总览" },
  { key: "/profiles", icon: <RadarChartOutlined />, label: "Agent 画像" },
  { key: "/pipeline", icon: <DeploymentUnitOutlined />, label: "记忆流水线" },
  { key: "/archives", icon: <DatabaseOutlined />, label: "归档观测" },
  {
    type: "group",
    label: "系统",
    children: [
      { key: "/services", icon: <HeartOutlined />, label: "服务状态" },
    ],
  },
];

const pageMeta: Record<string, [string, string]> = {
  "/": ["系统总览", "从热缓存到长期档案，追踪每条记忆的流动与沉淀。"],
  "/profiles": ["Agent 画像", "查看 L2 画像摘要、版本和来源 ID。"],
  "/pipeline": [
    "记忆流水线",
    "追踪 Outbox 任务和记忆在 L0–L3 之间的处理状态。",
  ],
  "/archives": ["归档观测", "查看 L3 归档批次与自动蒸馏观测信息。"],
  "/services": [
    "服务状态",
    "检查 Mems API、数据服务与后台 worker 的运行状态。",
  ],
};

export function AppShell({ children }: { children: React.ReactNode }) {
  const navigate = useNavigate();
  const location = useLocation();
  const meta = pageMeta[location.pathname] ?? pageMeta["/"];
  const selectedKey = useMemo(
    () =>
      location.pathname === "/" ? "/" : "/" + location.pathname.split("/")[1],
    [location.pathname],
  );
  const services = useQuery({
    queryKey: ["console", "services"],
    queryFn: () => consoleApi.getServices(),
    refetchInterval: 15_000,
  });
  const organization = services.data
    ? services.data.all_tenants
      ? "全局观测 · 全部 tenant"
      : "tenant " + (services.data.organization_id ?? "未指定")
    : "读取中";
  const health = services.isError
    ? "unavailable"
    : (services.data?.status ?? "unknown");

  return (
    <ConfigProvider
      theme={{
        token: {
          colorPrimary: "#b45c37",
          borderRadius: 10,
          colorBgLayout: "#f4f3ef",
          colorText: "#252925",
          colorTextSecondary: "#737970",
          colorBorder: "#e7e4dc",
          fontFamily:
            'Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif',
        },
        components: {
          Layout: { siderBg: "#242925", headerBg: "#fffefa" },
          Menu: {
            darkItemBg: "#242925",
            darkSubMenuItemBg: "#242925",
            darkItemSelectedBg: "#353b36",
            darkItemSelectedColor: "#fffefa",
            darkItemColor: "#c6cbc3",
            darkGroupTitleColor: "#929a91",
          },
          Card: { colorBgContainer: "#fffefa" },
        },
      }}
    >
      <AntApp>
        <Layout className="console-layout">
          <Sider
            breakpoint="lg"
            collapsedWidth={60}
            width={220}
            className="console-sider"
          >
            <div className="brand">
              <Avatar
                shape="square"
                size={34}
                style={{ background: "#b45c37", borderRadius: 10 }}
              >
                M
              </Avatar>
              <div>
                <Typography.Text className="brand-name">
                  Mems 控制台
                </Typography.Text>
                <Typography.Text className="brand-caption">
                  记忆管理与运行观测
                </Typography.Text>
              </div>
            </div>
            <Menu
              theme="dark"
              mode="inline"
              selectedKeys={[selectedKey]}
              items={menuItems}
              onClick={({ key }) => navigate(key)}
            />
            <div className="sider-footer">
              <Space size={8}>
                <Badge status={health === "healthy" ? "success" : "warning"} />
                <span>内部运维环境</span>
              </Space>
              <Typography.Text>API · Worker · PostgreSQL</Typography.Text>
            </div>
          </Sider>
          <Layout>
            <Header className="console-header">
              <Breadcrumb
                items={[{ title: "Workspace" }, { title: "Mems 控制台" }]}
              />
              <Space size={12}>
                <Tag className="scope-tag">{organization} · 内部运维</Tag>
                <StatusTag status={health} />
              </Space>
            </Header>
            <Content className="console-content">
              <div className="page-heading">
                <div>
                  <Typography.Title level={2}>{meta[0]}</Typography.Title>
                  <Typography.Text type="secondary">{meta[1]}</Typography.Text>
                </div>
                <Tag color={useMock ? "gold" : "blue"}>
                  {useMock ? "演示数据" : "真实数据"}
                </Tag>
              </div>
              {children}
              <div className="console-footnote">
                <span>
                  {useMock
                    ? "当前为显式开启的演示模式。"
                    : services.data?.all_tenants
                      ? "全局只读观测，覆盖所有 tenant，页面定期刷新。"
                      : "按服务端限定的 tenant 只读查询，页面定期刷新。"}
                </span>
                <span>首期默认不展示记忆原文</span>
              </div>
            </Content>
          </Layout>
        </Layout>
      </AntApp>
    </ConfigProvider>
  );
}
