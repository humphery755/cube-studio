import React, { useEffect, useState } from "react";
import { Row, Col, Typography, Spin, message, notification } from "antd";
import {
  PlayCircleOutlined,
  FileTextOutlined,
  DeploymentUnitOutlined,
  BellOutlined,
} from "@ant-design/icons";
import FeatureCard from "./components/FeatureCard";
import VideoCard from "./components/VideoCard";
import PipelineList from "./components/PipelineList";
import { getData } from "../../api/kubeflowApi";
import api from "../../api/index";
import "./Home.less";

const { Title } = Typography;

interface VideoItem {
  name: string;
  img: string;
  video: string;
}

const Home: React.FC = () => {
  const [loading, setLoading] = useState(true);
  const [videoList, setVideoList] = useState<VideoItem[]>([]);
  // 首页未读轮询（G3-2，消费 ENABEL_ALERT_HOMEPAGE）：已弹过提醒的未读数集合，避免重复通知
  const [notifiedMaxId, setNotifiedMaxId] = useState<number | null>(null);

  // 加载数据
  useEffect(() => {
    loadHomeData();
  }, []);

  // 首页未读消息轮询：cfg 返回是否开启，开启后每 30s 拉取未读，数量变化时弹通知
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | null = null;
    let enabled = false;
    const poll = async () => {
      try {
        const cfg = await getData("/message_modelview/api/cfg");
        enabled = !!(cfg.data && cfg.data.result && cfg.data.result.enabled);
      } catch (e) {
        return; // cfg 接口不可用不轮询
      }
      if (!enabled) return;
      const doFetch = async () => {
        try {
          const res = await getData("/message_modelview/api/unread");
          const result = res.data && res.data.result;
          const count = (result && result.count) || 0;
          if (count > 0) {
            const topId = result.rows && result.rows.length ? result.rows[0].id : Date.now();
            if (topId !== notifiedMaxId) {
              setNotifiedMaxId(topId);
              const last = result.rows && result.rows.length ? result.rows[0] : null;
              notification.open({
                key: `alert_${topId}`,
                message: `${count} 条未读消息`,
                description: last ? `${last.title}：${last.message}` : '',
                icon: <BellOutlined />,
              });
            }
          }
        } catch (e) {
          // 轮询失败静默，下轮重试
        }
      };
      await doFetch();
      timer = setTimeout(doFetch, 30 * 1000);
    };
    poll();
    return () => {
      if (timer) clearTimeout(timer);
    };
  }, [notifiedMaxId]);

  const loadHomeData = async () => {
    setLoading(true);

    try {
      // 设置视频列表
      setVideoList([
        {
          name: '新人制作一个pipeline',
          img: "/static/assets/images/ad/video-cover1-thumb.png",
          video:
            "https://cube-studio.oss-cn-hangzhou.aliyuncs.com/cube-studio.mp4",
        },
        {
          name: '自定义任务模板',
          img: "/static/assets/images/ad/video-cover2-thumb.png",
          video:
            "https://cube-studio.oss-cn-hangzhou.aliyuncs.com/job-template.mp4",
        },
      ]);
    } catch (error: any) {
      console.error("加载首页数据失败:", error);
    } finally {
      setLoading(false);
    }
  };

  if (loading) {
    return (
      <div className="home-loading">
        <Spin size="large" tip={'加载中'} />
      </div>
    );
  }

  return (
    <div className="home-container">
      <div className="home-content">
        {/* 平台主要功能区 */}
        <section className="home-section">
          <div className="section-header">
            <Title level={5}>
              <DeploymentUnitOutlined /> {'平台主要功能'}
            </Title>
          </div>
          <FeatureCard />
        </section>

        {/* 新手视频区 */}
        {videoList.length > 0 && (
          <section className="home-section">
            <div className="section-header">
              <Title level={5}>
                <PlayCircleOutlined /> {'新手视频'}
              </Title>
            </div>
            <Row gutter={[12, 12]}>
              {videoList.map((video, index) => (
                <Col xs={12} sm={8} md={6} lg={4} xl={3} key={index}>
                  <VideoCard video={video} />
                </Col>
              ))}
            </Row>
          </section>
        )}

        {/* 流水线列表区 */}
        <section className="home-section">
          <div className="section-header">
            <Title level={5}>
              <FileTextOutlined /> {'流水线'}
            </Title>
          </div>
          <PipelineList />
        </section>
      </div>
    </div>
  );
};

export default Home;
