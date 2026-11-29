import { Tag } from "antd";

export function StatusTag({ status }: { status: string }) {
  const labels: Record<string, string> = {
    healthy: "正常",
    degraded: "降级",
    unavailable: "不可用",
    unknown: "未采集",
    configured: "已配置",
    disabled: "未启用",
    pending: "待处理",
    claimed: "处理中",
    done: "完成",
    dead: "死信",
  };
  const success = [
    "healthy",
    "done",
    "完成",
    "正常",
    "运行中",
    "已同步",
    "已蒸馏",
  ].includes(status);
  const danger = ["unavailable", "unhealthy", "dead", "处理失败"].includes(
    status,
  );
  const warning = [
    "degraded",
    "pending",
    "claimed",
    "处理中",
    "重试中",
    "等待重试",
    "待同步",
  ].includes(status);
  return (
    <Tag
      color={
        success ? "success" : danger ? "error" : warning ? "warning" : "default"
      }
    >
      {labels[status] ?? status}
    </Tag>
  );
}
