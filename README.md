# 晨报 Agent -- 智能竞品分析助手

自动监测竞争对手网站变化，用 LLM 提取关键变更、生成结构化晨报，通过邮件定时推送。

## 意义

在快节奏的产品竞争中，**信息差决定生存**。产品经理每天需要花 30-60 分钟手动浏览竞品网站、翻阅博客定价页、搜索行业新闻——低效且容易遗漏。

晨报 Agent 把这一切自动化：

- **从"人找信息"到"信息找人"**：每天早上 7 点，收件箱里已有一封结构化的竞品日报
- **从"肉眼对比"到"AI 检测"**：Claude API 自动对比页面文本，只报告真正变化，忽略样板内容
- **从"看到了然后呢"到"战略级建议"**：每条变更附带威胁/机会判断 + 行动建议

## 功能

| 模块 | 功能 |
|------|------|
| 智能爬虫 | 自动识别静态/动态站点，requests + Playwright 双引擎，UA 轮换，指数退避重试 |
| LLM Agent | ReAct 模式自主决策：查询竞品 -> 抓取 -> 对比 -> 分析 -> 发邮件，全程无人值守 |
| Pipeline | 5 阶段固定管道：抓取 -> 清洗 -> 摘要 -> 组装 -> 发送，断点续传 + 失败重试 |
| 深度分析 | 检测变更后自动调用 Claude 做战略分析：威胁/机会判断、行动建议、趋势信号 |
| HTML 邮件 | Jinja2 模板生成精美晨报，变化按严重程度标色，支持深度分析卡片 |
| SQLite 存储 | 完整记录每个竞品每次抓取的文本/变更/管道状态，可回溯可审计 |
| 桌面 UI | Tkinter 配置面板，GUI 管理 API Key / SMTP / 竞品 |
| 跨平台 | Linux + Windows 均可运行，提供 Windows `.exe` 单文件打包 |

## 架构

```
src/
├── main.py           # 入口：CLI 参数解析，双模式调度
├── config.py          # 环境变量 / .env 配置管理
├── db.py              # SQLite 数据库初始化 + 查询工具
├── scraper.py         # 爬虫引擎（静态 requests + 动态 Playwright）
├── summarizer.py      # Claude API 集成：变更提取 + 结构化输出
├── orchestrator.py    # Pipeline 模式：5 阶段管道编排
├── agent.py           # Agent 模式：ReAct 循环 + LLM 自主决策
├── tools.py           # Agent 工具集（10 个工具定义 + 实现）
├── mailer.py          # Jinja2 邮件模板 + SMTP 发送
└── desktop_ui.py      # Tkinter 桌面配置面板
```

**两种运行模式**：

- **Pipeline 模式**：固定 5 阶段管道，确定性执行（默认模式）
- **Agent 模式** (`--agent`)：LLM 驱动的 ReAct 循环，自主决策工具调用顺序

## 部署

### 环境要求

- Python 3.11+
- Playwright + Chromium（动态站点抓取）
- DeepSeek API Key（`ANTHROPIC_AUTH_TOKEN`）
- SMTP 邮箱（发送晨报）
- Linux 或 Windows

### 快速开始

```bash
# 方式一：pip 安装（推荐）
pip install git+https://github.com/Hjh-12138/analysis-for-competitive-products-agent.git

# 安装 Playwright 浏览器（首次运行需要）
chengbao --install-browser

# 配置环境变量
# 创建 .env 文件（参考下方环境变量表），或使用桌面配置面板：
chengbao --desktop

# 添加竞品
chengbao --add "小米SU7" "https://www.xiaomiev.com/su7"

# 运行
chengbao           # Pipeline 模式
chengbao --agent   # Agent 模式

# 方式二：源码安装
# 1. 克隆
git clone https://github.com/Hjh-12138/analysis-for-competitive-products-agent.git
cd analysis-for-competitive-products-agent

# 2. 安装依赖
pip install -r requirements.txt
playwright install chromium

# 3. 配置环境变量
cp .env.example .env
# 编辑 .env，填入 API Key / SMTP / 收件邮箱

# 4. 添加竞品
python -m src.main --add "小米SU7" "https://www.xiaomiev.com/su7"

# 5. 运行（Pipeline 模式）
python -m src.main

# 6. 运行（Agent 模式）
python -m src.main --agent
```

### 环境变量

| 变量名 | 说明 | 示例 |
|---|---|---|
| `ANTHROPIC_BASE_URL` | Claude API 端点 | `https://api.deepseek.com/anthropic` |
| `ANTHROPIC_AUTH_TOKEN` | API Key | `sk-xxx` |
| `ANTHROPIC_MODEL` | 模型名 | `claude-sonnet-4-20250514` |
| `WUKONG_SMTP_HOST` | SMTP 服务器 | `smtp.sendgrid.net` |
| `WUKONG_SMTP_PORT` | SMTP 端口 | `587` |
| `WUKONG_SMTP_USER` | SMTP 用户名 | `apikey` |
| `WUKONG_SMTP_PASS` | SMTP 密码 | `SG.xxx` |
| `WUKONG_RECIPIENT` | 收件邮箱 | `pm@company.com` |
| `WUKONG_DB_PATH` | 数据库路径 | `~/.gstack/projects/wukong/wukong.db` |

## 使用说明

### CLI 命令

```bash
# 列出所有竞品
python -m src.main --list

# 添加竞品
python -m src.main --add "竞品名" "主页URL" --blog "博客URL" --pricing "定价URL"

# 检查配置
python -m src.main --dry-run

# Pipeline 模式（处理所有活跃竞品）
python -m src.main

# Pipeline 模式（处理指定竞品）
python -m src.main --competitor 1

# Agent 模式（LLM 自主决策）
python -m src.main --agent

# 详细日志
python -m src.main --verbose

# 启动桌面配置面板
python -m src.main --desktop
```

### Windows .exe

从 [GitHub Releases](https://github.com/Hjh-12138/analysis-for-competitive-products-agent/releases) 下载 `Agent.exe`。

**v1.1.0 更新**：双击 exe 自动启动桌面配置面板，无需命令行参数。配置完成后可在"运行"标签页中一键启动 Agent 或 Pipeline。

```cmd
# 首次启动：双击运行 -> 桌面配置面板 -> 填写 API Key / SMTP / 竞品
# 配置完成后即可使用 CLI 命令
晨报Agent.exe --list
晨报Agent.exe --dry-run
晨报Agent.exe --add "竞品名" "URL"
```

### 定时任务

```bash
# Linux crontab -- 工作日早 7 点
0 7 * * 1-5 cd /path/to/wukong && ./venv/bin/python -m src.main --agent

# Windows 任务计划程序
# 触发器：工作日 7:00 AM
# 操作：启动程序 -> 晨报Agent.exe
```

## 验证

```bash
$ python -m src.main --list
  [+] [1] 小米SU7 -- https://www.xiaomiev.com/su7
  [+] [2] 特斯拉 Model 3 -- https://www.tesla.cn/model3

$ python -m src.main --dry-run
模式:          Pipeline
API Key:       [OK]
SMTP:          [OK]
总状态:        [OK] 可以运行
```

## 版本历史

| 版本 | 日期 | 说明 |
|------|------|------|
| v1.1.0 | 2026-05-09 | 双击 exe 自动启动 GUI，异常弹窗，去 emoji 重构 |
| v1.0.0 | 2026-05-08 | 初始版本，Pipeline + Agent 双模式 |

## 协议

MIT License
