import { defineConfig } from 'vitepress'
import { withMermaid } from 'vitepress-plugin-mermaid'

export default withMermaid(defineConfig({
  title: 'Mems',
  description: 'Experimental layered memory infrastructure for AI agents.',
  base: '/mems/',
  cleanUrls: true,
  lastUpdated: true,
  themeConfig: {
    socialLinks: [{ icon: 'github', link: 'https://github.com/DingdongMatch/mems' }],
    search: { provider: 'local' }
  },
  locales: {
    root: {
      label: 'English', lang: 'en-US', link: '/',
      themeConfig: {
        nav: [
          { text: 'Home', link: '/' },
          { text: 'Quick Start', link: '/quick-start' },
          { text: 'Integration', link: '/integration/overview' },
          { text: 'Design', link: '/introduction/architecture' },
          { text: 'GitHub', link: 'https://github.com/DingdongMatch/mems' }
        ],
        sidebar: [{
          text: 'Start here',
          items: [
            { text: 'What Is Mems', link: '/introduction/what-is-mems' },
            { text: 'Run Locally', link: '/quick-start' }
          ]
        }, {
          text: 'Integration',
          items: [
            { text: 'Overview', link: '/integration/overview' },
            { text: 'Identity and Namespace', link: '/integration/identity-model' },
            { text: 'L0 Output Pipeline', link: '/integration/l0-pipeline' }
          ]
        }, {
          text: 'API Reference',
          items: [
            { text: 'Remember and Read a Memory', link: '/api/write' },
            { text: 'Recall Memories', link: '/api/query' },
            { text: 'Read Profiles and Summaries', link: '/api/knowledge-read' },
            { text: 'Re-distill Archives', link: '/api/redistill' },
            { text: 'System Status', link: '/api/status' },
            { text: 'Health Check', link: '/api/health' },
            { text: 'Read-only Console', link: '/api/console' }
          ]
        }, {
          text: 'Design and Drafts',
          items: [
            { text: 'Architecture', link: '/introduction/architecture' },
            { text: 'Design Principles', link: '/introduction/design-philosophy' },
            { text: 'Recall Protocol Draft', link: '/introduction/memory-recall-protocol' },
            { text: 'Distillation Contract', link: '/development/distillation' },
            { text: 'Lexical Index', link: '/development/lexical-index' }
          ]
        }, {
          text: 'Development',
          items: [
            { text: 'Database Initialization and Reset', link: '/development/database' },
            { text: 'Contributing', link: '/development/contributing' },
            { text: 'Evaluation and Test Limits', link: '/quality/benchmarks' }
          ]
        }]
      }
    },
    zh: {
      label: '简体中文', lang: 'zh-CN', link: '/zh/',
      themeConfig: {
        nav: [
          { text: '首页', link: '/zh/' },
          { text: '快速开始', link: '/zh/quick-start' },
          { text: '接入指南', link: '/zh/integration/overview' },
          { text: '设计', link: '/zh/introduction/architecture' },
          { text: 'GitHub', link: 'https://github.com/DingdongMatch/mems' }
        ],
        sidebar: [{
          text: '从这里开始',
          items: [
            { text: '什么是 Mems', link: '/zh/introduction/what-is-mems' },
            { text: '本地运行', link: '/zh/quick-start' }
          ]
        }, {
          text: '接入指南',
          items: [
            { text: '接入总览', link: '/zh/integration/overview' },
            { text: '身份与分区', link: '/zh/integration/identity-model' },
            { text: 'L0 输出管道', link: '/zh/integration/l0-pipeline' }
          ]
        }, {
          text: 'API 参考',
          items: [
            { text: '写入与读取记忆', link: '/zh/api/write' },
            { text: '召回记忆', link: '/zh/api/query' },
            { text: '读取画像与摘要', link: '/zh/api/knowledge-read' },
            { text: '归档再蒸馏', link: '/zh/api/redistill' },
            { text: '系统状态', link: '/zh/api/status' },
            { text: '健康检查', link: '/zh/api/health' },
            { text: '只读控制台', link: '/zh/api/console' }
          ]
        }, {
          text: '设计与草案',
          items: [
            { text: '架构总览', link: '/zh/introduction/architecture' },
            { text: '设计原则', link: '/zh/introduction/design-philosophy' },
            { text: '召回协议草案', link: '/zh/introduction/memory-recall-protocol' },
            { text: '蒸馏契约', link: '/zh/development/distillation' },
            { text: '词法索引', link: '/zh/development/lexical-index' }
          ]
        }, {
          text: '开发维护',
          items: [
            { text: '数据库初始化与重置', link: '/zh/development/database' },
            { text: '贡献指南', link: '/zh/development/contributing' },
            { text: '评测与测试边界', link: '/zh/quality/benchmarks' }
          ]
        }]
      }
    }
  }
}))
