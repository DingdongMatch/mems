import { Card, Col, Row, Space, Tag, Typography } from "antd";
import type { PipelineLayer } from "../data/types";

export function PipelineFlow({ layers }: { layers: PipelineLayer[] }) {
  return (
    <Row gutter={[12, 12]} className="pipeline-flow">
      {layers.map((layer) => (
        <Col xs={12} lg={6} key={layer.layer}>
          <Card className="pipeline-card" size="small">
            <div className="pipeline-title">
              <Space>
                <span className={"layer-mark " + layer.color} />
                <Typography.Text strong>
                  {layer.layer} {layer.title}
                </Typography.Text>
              </Space>
              <Tag>{layer.technology}</Tag>
            </div>
            <Typography.Title level={3}>{layer.count}</Typography.Title>
            <Typography.Text type="secondary">
              {layer.description}
            </Typography.Text>
            <div className="pipeline-foot">
              <Typography.Text type="secondary">{layer.state}</Typography.Text>
              <Typography.Text strong>{layer.stateValue}</Typography.Text>
            </div>
          </Card>
        </Col>
      ))}
    </Row>
  );
}
