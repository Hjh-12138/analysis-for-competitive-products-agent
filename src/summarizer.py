"""
Claude API 集成模块 — 晨报 MVP
通过 DeepSeek Anthropic 兼容端点做结构化变更提取和差异摘要
"""

import json
import os
import re
from typing import Optional

import requests

API_URL = os.environ.get(
    "ANTHROPIC_BASE_URL",
    "https://api.deepseek.com/anthropic",
) + "/v1/messages"

API_KEY = os.environ.get("ANTHROPIC_AUTH_TOKEN", "")
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-20250514")
MAX_TOKENS = 2048


EXTRACT_SYSTEM_PROMPT = """你是一个竞品分析助手。分析给定的网页文本内容，提取可操作的产品变更信息。

规则：
1. 只报告"真实变化"——忽略样板内容、导航栏、footer
2. 如果有前次内容做对比，只报告新增/修改的部分
3. 每条变更归类为：产品变更（定价/功能/UI）、市场信号（博客/新闻/合作）、常规更新（小修小补）
4. impact_level 判断标准：
   - high: 可能直接影响市场竞争格局（如价格战、重大功能发布）
   - medium: 值得关注的调整（如小功能上线、UI改版）
   - low: 常规维护/样式调整
5. 如果没有发现任何变化，返回空的 changes 数组

输出严格 JSON 格式，不要额外文字。"""

EXTRACT_OUTPUT_CONTRACT = {
    "page_url": "...",
    "scraped_at": "...",
    "changes": [
        {
            "type": "产品变更",
            "title": "...",
            "location": "...",
            "description": "...",
            "impact_level": "high",
            "impact_summary": "...",
        }
    ],
    "no_change_since": None,
}


def summarize_changes(
    current_text: str,
    page_url: str,
    scraped_at: str,
    previous_text: Optional[str] = None,
    diff_text: Optional[str] = None,
) -> dict:
    """
    用 Claude API 从页面文本中提取结构化变更。

    Args:
        current_text: 当前页面纯文本
        page_url: 页面 URL
        scraped_at: 抓取时间 ISO 字符串
        previous_text: 前次页面文本（用于对比，可选）
        diff_text: 预计算的 unified_diff 文本（可选）

    Returns:
        符合 EXTRACT_OUTPUT_CONTRACT 格式的 dict，或 {"error": "..."} 格式
    """
    user_prompt = _build_user_prompt(current_text, page_url, scraped_at, previous_text, diff_text)

    try:
        resp = requests.post(
            API_URL,
            headers={
                "x-api-key": API_KEY,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            json={
                "model": MODEL,
                "max_tokens": MAX_TOKENS,
                "system": EXTRACT_SYSTEM_PROMPT,
                "messages": [{"role": "user", "content": user_prompt}],
            },
            timeout=120,
        )
        resp.raise_for_status()
        data = resp.json()

        # 从 Anthropic 格式响应中提取文本
        content_blocks = data.get("content", [])
        text = "".join(b.get("text", "") for b in content_blocks if b.get("type") == "text")

        # 尝试提取 JSON（可能包含在 markdown code block 中）
        return _parse_json_response(text, page_url, scraped_at)

    except requests.RequestException as e:
        return {"error": str(e), "page_url": page_url, "scraped_at": scraped_at, "changes": []}


def _build_user_prompt(
    current_text: str,
    page_url: str,
    scraped_at: str,
    previous_text: Optional[str] = None,
    diff_text: Optional[str] = None,
) -> str:
    """构建发送给 Claude 的用户提示。"""
    max_len = 12000
    current_snippet = current_text[:max_len]

    parts = [
        f"页面 URL: {page_url}",
        f"抓取时间: {scraped_at}",
        "",
        "=== 当前页面内容 ===",
        current_snippet,
    ]

    if diff_text:
        parts.extend(["", "=== 与上次的差异 (unified diff) ===", diff_text[:3000]])
    elif previous_text:
        parts.extend(["", "=== 上次页面内容（前 2000 字符）===", previous_text[:2000]])

    parts.extend([
        "",
        "请分析以上内容，以 JSON 格式输出检测到的变更。如果没有变更，返回空的 changes 数组。",
    ])

    return "\n".join(parts)


def _parse_json_response(text: str, page_url: str, scraped_at: str) -> dict:
    """从 LLM 响应中提取 JSON。"""
    # 尝试直接解析
    try:
        result = json.loads(text)
        if "changes" not in result:
            result["changes"] = []
        result.setdefault("page_url", page_url)
        result.setdefault("scraped_at", scraped_at)
        return result
    except json.JSONDecodeError:
        pass

    # 尝试从 ```json 代码块中提取
    match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if match:
        try:
            result = json.loads(match.group(1))
            result.setdefault("page_url", page_url)
            result.setdefault("scraped_at", scraped_at)
            return result
        except json.JSONDecodeError:
            pass

    # 尝试找到 JSON 对象边界
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            result = json.loads(match.group(0))
            result.setdefault("page_url", page_url)
            result.setdefault("scraped_at", scraped_at)
            return result
        except json.JSONDecodeError:
            pass

    return {
        "page_url": page_url,
        "scraped_at": scraped_at,
        "changes": [],
        "error": "Failed to parse LLM response",
        "raw_response": text[:500],
    }
