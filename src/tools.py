"""
晨报 Agent — 工具集
暴露给 LLM Agent 调用的原子操作，每个工具返回结构化结果。
"""

import difflib
import json
import logging
import threading
from datetime import datetime, timezone
from typing import Optional

import sqlite3

import requests

from .db import get_db, now_iso
from .scraper import Scraper
from .summarizer import summarize_changes
from .mailer import send_report, send_error_notification

logger = logging.getLogger(__name__)

# 全局单例（agent 生命周期内复用）
_scraper: Optional[Scraper] = None
_scrape_cache: dict[str, dict] = {}  # url → {raw_text, text_hash, ...}
_scraper_lock = threading.Lock()
_cache_lock = threading.Lock()


def _get_scraper() -> Scraper:
    global _scraper
    if _scraper is None:
        with _scraper_lock:
            if _scraper is None:  # double-check
                _scraper = Scraper()
    return _scraper


# ── 工具定义（供 System Prompt 描述）────────────────────────────

TOOL_DEFINITIONS = [
    {
        "name": "list_competitors",
        "description": "列出所有已注册的竞品及其状态。在开始工作前调用此工具了解有哪些竞品需要处理。",
        "parameters": {},
    },
    {
        "name": "get_last_run_status",
        "description": "获取指定竞品上一轮管道的执行状态：哪些步骤成功/失败，上次邮件何时发送，有无未恢复的失败。",
        "parameters": {
            "competitor_id": "竞品 ID",
        },
    },
    {
        "name": "scrape_page",
        "description": "抓取一个 URL 的页面内容。自动分类静态/动态站点，支持重试和反爬对抗。返回页面纯文本和元数据。",
        "parameters": {
            "url": "要抓取的 URL",
            "page_label": "页面标签，如 'pricing' / 'blog' / 'homepage'（可选，用于日志）",
        },
    },
    {
        "name": "compare_with_history",
        "description": "将本次抓取的文本与数据库中最新的历史文本做 diff 对比，返回是否有变化以及 unified diff。",
        "parameters": {
            "competitor_id": "竞品 ID",
            "page_url": "页面 URL（用于匹配历史记录）",
        },
    },
    {
        "name": "analyze_changes",
        "description": "调用 Claude API 对页面变化做结构化分析：提取变更类型、影响级别、一句话影响总结。返回结构化 JSON。",
        "parameters": {
            "current_text": "当前页面文本",
            "page_url": "页面 URL",
            "diff_text": "unified diff 文本（或空字符串）",
            "previous_text": "上次页面文本（或空字符串）",
        },
    },
    {
        "name": "search_competitor_news",
        "description": "搜索竞品的外部新闻/动态（通过 web search 或预设 RSS），补充页面抓取无法覆盖的信息。",
        "parameters": {
            "competitor_name": "竞品名称",
        },
    },
    {
        "name": "send_morning_report",
        "description": "组装并发送晨报邮件给用户。传入竞品信息、监测页面数、检测到的变更列表。",
        "parameters": {
            "competitor_name": "竞品名称",
            "date": "日期 (YYYY-MM-DD)",
            "pages_monitored": "监测页面总数",
            "changes": "变更列表（JSON 数组字符串）",
        },
    },
    {
        "name": "send_error_alert",
        "description": "发送错误告警邮件。当抓取/分析失败时通知用户。",
        "parameters": {
            "competitor_name": "竞品名称",
            "date": "日期",
            "error_message": "错误描述",
        },
    },
    {
        "name": "save_result",
        "description": "将本次工作的结果（抓取记录、变更记录）持久化到数据库，供下一轮对比使用。",
        "parameters": {
            "competitor_id": "竞品 ID",
            "page_url": "页面 URL",
            "raw_text": "页面纯文本",
            "text_hash": "文本 SHA-256",
            "http_status": "HTTP 状态码",
            "changes": "变更列表（JSON 数组字符串）",
        },
    },
    {
        "name": "deep_analyze",
        "description": "对检测到的竞品变化做深度战略分析：判断威胁/机会、给出行动建议、评估行业趋势。只在检测到实际变化（非首次监测）后调用。",
        "parameters": {
            "competitor_name": "竞品名称",
            "changes_json": "analyze_changes 返回的 changes 数组（JSON 字符串）",
        },
    },
]


# ── 工具实现 ─────────────────────────────────────────────────────

def list_competitors(conn: sqlite3.Connection, **kwargs) -> str:
    """列出所有竞品。"""
    rows = conn.execute(
        "SELECT id, name, url, blog_url, pricing_url, is_active FROM competitors ORDER BY id"
    ).fetchall()
    if not rows:
        return json.dumps({"status": "empty", "competitors": []}, ensure_ascii=False)

    comps = []
    for r in rows:
        comps.append({
            "id": r["id"],
            "name": r["name"],
            "url": r["url"],
            "blog_url": r["blog_url"] if r["blog_url"] else None,
            "pricing_url": r["pricing_url"] if r["pricing_url"] else None,
            "is_active": bool(r["is_active"]),
        })
    return json.dumps({"status": "ok", "competitors": comps}, ensure_ascii=False, indent=2)


def get_last_run_status(conn: sqlite3.Connection, competitor_id: int, **kwargs) -> str:
    """获取最近一次 pipeline 状态。"""
    # 最近的 pipeline run
    run = conn.execute(
        """SELECT run_id, run_date, overall_status, started_at, finished_at
           FROM pipeline_runs WHERE competitor_id = ?
           ORDER BY run_date DESC LIMIT 1""",
        (competitor_id,),
    ).fetchone()

    if not run:
        return json.dumps({"status": "no_history", "message": "该竞品尚无运行记录"})

    # 该 run 的各步骤状态
    steps = conn.execute(
        """SELECT stage, status, retry_count, error_log, updated_at
           FROM pipeline_steps WHERE pipeline_run_id = ?
           ORDER BY stage, created_at""",
        (run["run_id"],),
    ).fetchall()

    step_list = []
    for s in steps:
        step_list.append({
            "stage": s["stage"],
            "status": s["status"],
            "retry_count": s["retry_count"],
            "error": s["error_log"],
        })

    return json.dumps({
        "status": "ok",
        "last_run": {
            "run_date": run["run_date"],
            "overall_status": run["overall_status"],
            "started_at": run["started_at"],
            "finished_at": run["finished_at"],
        },
        "steps": step_list,
    }, ensure_ascii=False, indent=2)


def scrape_page(conn: sqlite3.Connection, url: str, page_label: str = "", **kwargs) -> str:
    """抓取页面。结果缓存到 _scrape_cache 供 save_result 使用。"""
    scraper = _get_scraper()
    result = scraper.scrape(url)

    if result.success:
        with _cache_lock:
            _scrape_cache[url] = {
                "raw_text": result.raw_text,
                "text_hash": result.text_hash,
                "http_status": result.http_status,
                "page_type": result.page_type,
            }
        return json.dumps({
            "status": "success",
            "url": url,
            "page_type": result.page_type,
            "text_length": len(result.raw_text),
            "text_hash": result.text_hash,
            "http_status": result.http_status,
            "response_time_ms": result.response_time_ms,
        }, ensure_ascii=False)
    else:
        return json.dumps({
            "status": "failed",
            "url": url,
            "http_status": result.http_status,
            "error": result.error_message,
        }, ensure_ascii=False)


def compare_with_history(
    conn: sqlite3.Connection, competitor_id: int, page_url: str, **kwargs
) -> str:
    """对比当前抓取文本与历史记录。"""
    # 获取最新抓取的原始文本（假设刚抓的还没入库，从参数传入时走 mock 模式）
    # 实际 Agent 调用时：先 scrape 拿到文本，再调此函数
    # 这里返回历史数据供 Agent 自行 diff

    row = conn.execute(
        """SELECT raw_text, text_hash, scraped_at FROM scrapes
           WHERE competitor_id = ? AND page_url = ? AND status = 'success'
           ORDER BY scraped_at DESC LIMIT 1""",
        (competitor_id, page_url),
    ).fetchone()

    if not row:
        return json.dumps({"status": "no_history", "message": "该页面尚无历史记录"})

    return json.dumps({
        "status": "ok",
        "has_history": True,
        "last_scraped_at": row["scraped_at"],
        "previous_hash": row["text_hash"],
        "previous_text_length": len(row["raw_text"]),
        # 不返回完整文本（太大），由 Agent 持有 current_text 自行 diff
        "previous_text": row["raw_text"][:5000],  # 前 5000 字符
        "note": "previous_text 已截断至 5000 字符，完整文本在数据库中",
    }, ensure_ascii=False)


def analyze_changes(
    conn: sqlite3.Connection,
    current_text: str,
    page_url: str,
    diff_text: str = "",
    previous_text: str = "",
    **kwargs,
) -> str:
    """调用 Claude API 分析变更。"""
    result = summarize_changes(
        current_text=current_text,
        page_url=page_url,
        scraped_at=now_iso(),
        previous_text=previous_text if previous_text else None,
        diff_text=diff_text if diff_text else None,
    )
    return json.dumps(result, ensure_ascii=False, indent=2)


def search_competitor_news(conn: sqlite3.Connection, competitor_name: str, **kwargs) -> str:
    """搜索竞品外部新闻。MVP 阶段用关键词返回提示，post-MVP 可接 web search API。"""
    # MVP 阶段：返回占位符
    # post-MVP：接入 web_search tool 或 RSS
    return json.dumps({
        "status": "not_implemented",
        "competitor": competitor_name,
        "message": f"外部新闻搜索功能尚未接入。建议手动搜索 '{competitor_name} 最新动态'。",
        "hint": "如需接入，可配置 SerpAPI 或 Bing Search API 并更新此工具。",
    }, ensure_ascii=False)


def send_morning_report(
    conn: sqlite3.Connection,
    competitor_name: str,
    date: str,
    pages_monitored: int,
    changes: str,
    **kwargs,
) -> str:
    """发送晨报邮件。"""
    try:
        changes_list = json.loads(changes) if isinstance(changes, str) else changes
    except json.JSONDecodeError:
        changes_list = []

    # 从环境变量或 config 获取收件人
    import os
    recipient = os.environ.get("WUKONG_RECIPIENT", "")
    if not recipient:
        return json.dumps({"status": "error", "message": "WUKONG_RECIPIENT 未设置"})

    success = send_report(
        to_email=recipient,
        competitor_name=competitor_name,
        date=date,
        pages_monitored=pages_monitored,
        changes=changes_list,
        html=True,
    )
    return json.dumps({
        "status": "sent" if success else "failed",
        "competitor": competitor_name,
        "recipient": recipient[:3] + "***",  # 脱敏
    }, ensure_ascii=False)


def send_error_alert(
    conn: sqlite3.Connection,
    competitor_name: str,
    date: str,
    error_message: str,
    **kwargs,
) -> str:
    """发送错误告警。"""
    import os
    recipient = os.environ.get("WUKONG_RECIPIENT", "")
    if not recipient:
        return json.dumps({"status": "error", "message": "WUKONG_RECIPIENT 未设置"})

    success = send_error_notification(recipient, competitor_name, date, error_message)
    return json.dumps({"status": "sent" if success else "failed"}, ensure_ascii=False)


def deep_analyze(
    conn: sqlite3.Connection,
    competitor_name: str,
    changes_json: str,
    **kwargs,
) -> str:
    """对检测到的变更做深度战略分析。"""
    import os
    api_url = os.environ.get("ANTHROPIC_BASE_URL", "https://api.deepseek.com/anthropic") + "/v1/messages"
    api_key = os.environ.get("ANTHROPIC_AUTH_TOKEN", "")

    try:
        changes_list = json.loads(changes_json) if isinstance(changes_json, str) else changes_json
    except json.JSONDecodeError:
        return json.dumps({"error": "无法解析 changes_json"}, ensure_ascii=False)

    if not changes_list:
        return json.dumps({"status": "no_changes", "analysis": "无变更需要分析"}, ensure_ascii=False)

    prompt = _build_deep_analysis_prompt(competitor_name, changes_list)

    try:
        resp = requests.post(
            api_url,
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "Content-Type": "application/json"},
            json={"model": os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-20250514"),
                  "max_tokens": 2048,
                  "system": DEEP_ANALYSIS_SYSTEM_PROMPT,
                  "messages": [{"role": "user", "content": prompt}]},
            timeout=120,
        )
        resp.raise_for_status()
        data = resp.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        result = _parse_json_response(text)
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)


DEEP_ANALYSIS_SYSTEM_PROMPT = """你是一位资深产品战略分析师。基于竞品的最新变化，给出深度分析。

对每条变化，输出：
- threat_or_opportunity: "威胁" / "机会" / "中性"
- reasoning: 为什么这样判断（2-3句话，结合行业常识）
- action_advice: 建议 PM 本周采取的 1-2 个具体行动
- trend_signal: 这次变化是否暗示更大的行业趋势

输出 JSON 格式（不要额外文字）：
{
  "analyses": [
    {
      "change_title": "原变化标题",
      "threat_or_opportunity": "威胁",
      "reasoning": "...",
      "action_advice": "...",
      "trend_signal": "..."
    }
  ],
  "overall_assessment": "一句话总结整体判断"
}"""


def _build_deep_analysis_prompt(competitor_name: str, changes: list) -> str:
    lines = [f"竞品：{competitor_name}", "", "检测到的变更："]
    for i, ch in enumerate(changes, 1):
        lines.append(f"{i}. [{ch.get('type', '')}] {ch.get('title', '')}")
        lines.append(f"   描述：{ch.get('description', '')}")
        lines.append(f"   影响级别：{ch.get('impact_level', '')}")
        lines.append(f"   位置：{ch.get('location', '')}")
    lines.append("")
    lines.append("请对以上每条变化做深度战略分析。")
    return "\n".join(lines)


def _parse_json_response(text: str) -> dict:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    import re
    match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass
    return {"error": "无法解析分析结果", "raw": text[:300]}


def save_result(
    conn: sqlite3.Connection,
    competitor_id: int,
    page_url: str,
    raw_text: str,
    text_hash: str,
    http_status: int,
    changes: str,
    **kwargs,
) -> str:
    """保存结果到数据库。优先从抓取缓存读取真实文本。"""
    try:
        changes_list = json.loads(changes) if isinstance(changes, str) else changes
    except json.JSONDecodeError:
        changes_list = []

    # 从缓存获取真实文本（Agent 传的 raw_text 可能是摘要）
    with _cache_lock:
        if page_url in _scrape_cache:
            cached = _scrape_cache[page_url]
            raw_text = cached["raw_text"]
            text_hash = cached["text_hash"]
            http_status = cached["http_status"]

    now = now_iso()
    cursor = conn.execute(
        """INSERT INTO scrapes (competitor_id, scraped_at, page_url, raw_text, text_hash,
           http_status, status)
           VALUES (?, ?, ?, ?, ?, ?, 'success')""",
        (competitor_id, now, page_url, raw_text, text_hash, http_status),
    )
    scrape_id = cursor.lastrowid

    for ch in changes_list:
        conn.execute(
            """INSERT INTO changes (scrape_id, change_type, title, location,
               description, impact_level, impact_summary)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (scrape_id, ch.get("type", ""), ch.get("title", ""),
             ch.get("location", ""), ch.get("description", ""),
             ch.get("impact_level", ""), ch.get("impact_summary", "")),
        )
    conn.commit()

    return json.dumps({
        "status": "saved",
        "scrape_id": scrape_id,
        "changes_count": len(changes_list),
    }, ensure_ascii=False)


# ── 工具分发表 ──────────────────────────────────────────────────

TOOL_MAP = {
    "list_competitors": list_competitors,
    "get_last_run_status": get_last_run_status,
    "scrape_page": scrape_page,
    "compare_with_history": compare_with_history,
    "analyze_changes": analyze_changes,
    "deep_analyze": deep_analyze,
    "search_competitor_news": search_competitor_news,
    "send_morning_report": send_morning_report,
    "send_error_alert": send_error_alert,
    "save_result": save_result,
}


def execute_tool(conn: sqlite3.Connection, tool_name: str, params: dict) -> str:
    """执行工具调用并返回结果字符串。"""
    if tool_name not in TOOL_MAP:
        return json.dumps({"error": f"Unknown tool: {tool_name}"})

    try:
        result = TOOL_MAP[tool_name](conn, **params)
        logger.info("Tool %s → %s", tool_name, result[:200] if result else "(empty)")
        return result
    except Exception as e:
        logger.error("Tool %s failed: %s", tool_name, e)
        return json.dumps({"error": str(e), "tool": tool_name})
