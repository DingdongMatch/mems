import { Card, Statistic, Typography } from "antd";

export function MetricCard({
  label,
  value,
  suffix,
  note,
}: {
  label: string;
  value: string | number;
  suffix?: string;
  note: React.ReactNode;
}) {
  return (
    <Card className="metric-card" size="small">
      <Typography.Text type="secondary">{label}</Typography.Text>
      <Statistic
        value={value}
        suffix={suffix}
        valueStyle={{
          fontSize: 26,
          fontWeight: 500,
          color: "#252925",
          marginTop: 5,
        }}
      />
      <Typography.Text type="secondary" className="metric-note">
        {note}
      </Typography.Text>
    </Card>
  );
}
