"""
晨报 Agent — 自主竞品分析助手
替代固定 Pipeline，用 LLM 驱动的 ReAct 循环实现智能决策。
"""

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Optional

import requests
import sqlite3

from . import db
from .tools import TOOL_DEFINITIONS, TOOL_MAP, execute_tool
from .scraper import Scraper

logger = logging.getLogger(__name__)

API_URL = os.environ.get("ANTHROPIC_BASE_URL", "https://api.deepseek.com/anthropic") + "/v1/messages"
API_KEY = os.environ.get("ANTHROPIC_AUTH_TOKEN", "")
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-20250514")
MAX_AGENT_ITERATIONS = 15

# ── System Prompt ────────────────────────────────────────────────

SYSTEM_PROMPT = """你是一个竞品监测 Agent。你的唯一任务：检查数据库中已注册的竞品网站变化，生成晨报邮件。

## ⚠️ 核心约束
- **只能处理 list_competitors 返回的竞品**，不得编造或抓取其他网站
- **只能抓取竞品记录中的 URL**（url / blog_url / pricing_url）
- 每一步只调用一个工具，等待结果后再决定下一步

## 强制流程（按顺序执行，不可跳过）

### 第1步：列出竞品
调用 list_competitors，了解有哪些竞品需要处理。

### 第2步：逐个竞品执行以下子流程
对每个 is_active=true 的竞品，按顺序：

  a) 用 scrape_page 抓取主 URL
  b) 如有 blog_url，用 scrape_page 抓取
  c) 如有 pricing_url，用 scrape_page 抓取
  d) 对每个抓取成功的页面，用 compare_with_history 检查有无变化
  e) 如果 compare_with_history 返回 no_history（首次抓取），说明「这是首次监测，已记录基线」，跳过后续分析步骤
  f) 如果 text_hash 与上次不同，先用 analyze_changes 提取变化，再用 deep_analyze 做深度战略分析
  g) 用 save_result 保存结果到数据库（changes 参数传 deep_analyze 的完整 JSON）

### 第3步：发送报告
所有竞品处理完毕后，调用 send_morning_report，汇总所有变化。

## 输出格式
每次回答严格 JSON（不要额外文字）：

{{
  "reasoning": "当前推理（一句话）",
  "action": {{"tool": "工具名", "params": {{...}} }}
}}

全部完成时：
{{
  "reasoning": "所有竞品处理完毕，已发送晨报",
  "action": "done"
}}

## 日期
今天是 {today}。

## 可用工具
{tool_schemas}
"""


class MorningReportAgent:
    """晨报 Agent — 自主竞品分析"""

    def __init__(self, conn: sqlite3.Connection, verbose: bool = False):
        self.conn = conn
        self.verbose = verbose
        self.scraper = Scraper()
        self.history: list[dict] = []  # 对话历史
        self.today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def run(self) -> dict:
        """运行 Agent，返回最终状态。"""
        logger.info("🚀 晨报 Agent 启动 — %s", self.today)

        # 初始化 system prompt（注入工具定义）
        tool_schemas_text = json.dumps(TOOL_DEFINITIONS, ensure_ascii=False, indent=2)
        system_prompt = SYSTEM_PROMPT.format(today=self.today, tool_schemas=tool_schemas_text)
        self.history = [{"role": "system", "content": system_prompt}]

        # 发送初始用户消息
        user_msg = (
            f"开始今天的竞品监测工作。日期：{self.today}。"
            "请按流程完成所有步骤，最后发送晨报。"
        )
        self.history.append({"role": "user", "content": user_msg})

        for iteration in range(1, MAX_AGENT_ITERATIONS + 1):
            logger.info("🔄 Agent 迭代 %d/%d", iteration, MAX_AGENT_ITERATIONS)

            # 调用 LLM
            response = self._call_llm()
            if not response:
                logger.error("LLM 调用失败")
                break

            # 解析决策
            decision = self._parse_decision(response)
            if not decision:
                logger.warning("无法解析 LLM 响应: %s", response[:300])
                break

            reasoning = decision.get("reasoning", "")
            action = decision.get("action", {})

            if self.verbose:
                logger.info("💭 %s", reasoning)

            # 检查是否完成
            if action == "done" or (isinstance(action, str) and action.lower() == "done"):
                logger.info("✅ Agent 汇报工作完成")
                return {"status": "success", "reasoning": reasoning, "iterations": iteration}

            # 执行工具
            tool_name = action.get("tool", "") if isinstance(action, dict) else ""
            params = action.get("params", {}) if isinstance(action, dict) else {}

            if not tool_name or tool_name not in TOOL_MAP:
                logger.warning("未知工具: %s", tool_name)
                tool_result = json.dumps({"error": f"未知工具: {tool_name}"})
            else:
                logger.info("🔧 调用工具: %s(%s)", tool_name, params)
                tool_result = execute_tool(self.conn, tool_name, params)

            # 将工具结果反馈给 LLM
            self.history.append({"role": "assistant", "content": json.dumps(decision, ensure_ascii=False)})
            self.history.append({"role": "user", "content": f"工具 {tool_name} 返回结果：\n{tool_result}"})

        logger.warning("Agent 达到最大迭代次数 %d", MAX_AGENT_ITERATIONS)
        return {"status": "max_iterations", "iterations": MAX_AGENT_ITERATIONS}

    def _call_llm(self) -> Optional[str]:
        """调用 DeepSeek Anthropic 端点。"""
        # 构建 messages（排除 system，用 system 参数单独传）
        system_content = ""
        messages = []
        for msg in self.history:
            if msg["role"] == "system":
                system_content = msg["content"]
            else:
                messages.append({"role": msg["role"], "content": msg["content"]})

        payload = {
            "model": MODEL,
            "max_tokens": 2048,
            "messages": messages,
        }
        if system_content:
            payload["system"] = system_content

        try:
            resp = requests.post(
                API_URL,
                headers={
                    "x-api-key": API_KEY,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=120,
            )
            resp.raise_for_status()
            data = resp.json()
            content_blocks = data.get("content", [])
            text = "".join(b.get("text", "") for b in content_blocks if b.get("type") == "text")
            return text
        except Exception as e:
            logger.error("LLM API 错误: %s", e)
            return None

    def _parse_decision(self, text: str) -> Optional[dict]:
        """从 LLM 响应中解析 JSON 决策。"""
        # 尝试直接解析
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # 从 ```json ... ``` 中提取
        match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                pass

        # 宽松匹配 JSON 对象
        match = re.search(r"\{[^{}]*\"reasoning\"[^{}]*\}", text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass

        logger.warning("无法从 LLM 响应中提取 JSON: %s", text[:500])
        return None

    def cleanup(self):
        """清理资源。"""
        self.scraper.cleanup()
