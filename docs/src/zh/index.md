---
layout: home

hero:
  name: "Mems"
  text: "面向 AI Agent 的分层记忆系统"
  tagline: "研发实验阶段，尚无正式版本。保存原文、召回证据、按需提炼知识。"
  actions:
    - theme: brand
      text: 快速开始
      link: /zh/quick-start
    - theme: alt
      text: English Docs
      link: /

features:
  - title: "L0 热记忆缓存"
    details: "Redis 承载近期会话快照，快速读取近期记忆；会话上下文由调用方管理。"
  - title: "L1 情景记忆账本"
    details: "SQL 持久化原始叙事与结构化消息，Qdrant 提供向量副本；可回放、可审计，是在线记忆的真相源。"
  - title: "L2 异步知识蒸馏"
    details: "配置 LLM 后，后台流水线会从原始记忆中提取画像、事实、事件与摘要。"
  - title: "L3 文本归档"
    details: "JSONL 文件保存归档原文，便于阅读和显式再蒸馏；实际保留期限取决于存储配置与备份。"
  - title: "证据溯源与版本管理"
    details: "L2 知识保留来源引用，画像与事实保留适用的版本链，便于检查结论依据。"
  - title: "L3 → L2 再蒸馏"
    details: "模型或流程变化后，可手动重新提取归档来源，更新 L2 知识。"
  - title: "精确记忆分区"
    details: "服务端生成的 namespace 统一 Tenant、User、Agent 存储分区规则；业务授权由调用方应用负责。"
  - title: "Remember 与 Recall"
    details: "第三方 Agent 只需 Remember 与 Recall 两步即可接入，无需感知底层存储。"
---
