"""
Pipeline Orchestrator — 晨报 MVP
5 阶段管道：抓取 → 清洗 → 摘要 → 组装 → 发送
每步写入 SQLite 检查点，支持断点续传、指数退避重试
"""

import hashlib
import difflib
import json
import time
import logging
import re
from datetime import datetime, timezone, timedelta
from typing import Optional
import sqlite3

from . import db
from .scraper import Scraper, RETRY_SCHEDULE
from .summarizer import summarize_changes
from .mailer import send_report, send_error_notification

logger = logging.getLogger(__name__)

# 指数退避（用于步骤级重试）
STEP_BACKOFF = [60, 300, 900]  # 1min, 5min, 15min
MAX_STEP_FAILURES = 3          # 连续失败次数阈值


class PipelineOrchestrator:
    """管理整个晨报生成的 5 阶段管道。"""

    def __init__(self, conn: sqlite3.Connection, recipient_email: str):
        self.conn = conn
        self.recipient = recipient_email
        self.scraper = Scraper()

    # ── 公共入口 ──────────────────────────────────────────────────

    def run_for_competitor(self, competitor_id: int) -> dict:
        """对单个竞品执行完整的晨报管道。"""
        competitor = self._get_competitor(competitor_id)
        if not competitor:
            return {"error": f"Competitor {competitor_id} not found"}
        if not competitor["is_active"]:
            return {"status": "paused", "competitor": competitor["name"]}

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        run_id = f"{today}_{competitor_id}"

        # 创建/复用 pipeline run
        run = self._ensure_run(run_id, competitor_id, today)

        # 收集所有需要抓取的 URL
        urls = self._collect_urls(competitor)
        if not urls:
            return {"status": "no_urls", "competitor": competitor["name"]}

        results = {}
        for page_url in urls:
            step_id = f"{today}_{competitor_id}_scrape_{_slugify(page_url)}"
            results[page_url] = self._execute_scrape_flow(
                step_id=step_id,
                run_id=run_id,
                competitor_id=competitor_id,
                page_url=page_url,
                competitor_name=competitor["name"],
                date=today,
            )

        # 阶段 4+5: 组装 + 发送
        self._assemble_and_send(
            run_id=run_id,
            competitor_id=competitor_id,
            competitor_name=competitor["name"],
            date=today,
            scrape_results=results,
        )

        self._finalize_run(run_id)
        return {"status": "done", "competitor": competitor["name"], "results": results}

    # ── 单页面抓取流程（阶段 1-3）────────────────────────────────

    def _execute_scrape_flow(self, step_id: str, run_id: str, competitor_id: int,
                              page_url: str, competitor_name: str, date: str) -> dict:
        """执行单个页面的 抓取→清洗→摘要 管道，带断点续传。"""

        # ── 阶段 1: 抓取 ──
        scrape_step_id = step_id.replace("_scrape_", "_stage_scrape_")
        scrape_result = self._run_stage(
            stage="scrape",
            step_id=scrape_step_id,
            run_id=run_id,
            competitor_id=competitor_id,
            fn=lambda: self.scraper.scrape(page_url),
        )

        if not scrape_result or not scrape_result.success:
            return {"status": "scrape_failed", "url": page_url,
                    "error": scrape_result.error_message if scrape_result else "Unknown"}

        # 保存抓取记录
        scrape_data = scrape_result.to_dict()
        scrape_data["competitor_id"] = competitor_id
        scrape_data["scraped_at"] = db.now_iso()
        cursor = self.conn.execute(
            """INSERT INTO scrapes (competitor_id, scraped_at, page_url, page_type,
               raw_html, raw_text, text_hash, http_status, response_time_ms, status, error_message)
               VALUES (:competitor_id, :scraped_at, :page_url, :page_type,
               :raw_html, :raw_text, :text_hash, :http_status, :response_time_ms, :status, :error_message)""",
            scrape_data,
        )
        scrape_id = cursor.lastrowid

        # ── 阶段 2: 清洗 / 变更检测 ──
        clean_step_id = step_id.replace("_scrape_", "_stage_clean_")
        previous_text, previous_hash = self._get_previous_scrape(competitor_id, page_url)

        # hash 相同则跳过 LLM
        if previous_hash and previous_hash == scrape_result.text_hash:
            logger.info("No change detected for %s (hash match)", page_url)
            self._mark_stage(clean_step_id, run_id, competitor_id, "clean", "skipped",
                             output_ref=json.dumps({"no_change": True}))
            return {
                "status": "no_change",
                "url": page_url,
                "scrape_id": scrape_id,
                "changes": [],
            }

        # 计算 diff
        diff_text = ""
        if previous_text:
            diff_lines = list(difflib.unified_diff(
                previous_text.splitlines(keepends=True),
                scrape_result.raw_text.splitlines(keepends=True),
                fromfile="previous", tofile="current",
                lineterm="",
            ))
            diff_text = "".join(diff_lines[:200])  # 限制 200 行

        self._mark_stage(clean_step_id, run_id, competitor_id, "clean", "success",
                         input_hash=scrape_result.text_hash,
                         output_ref=json.dumps({"diff_length": len(diff_text)}))

        # ── 阶段 3: 摘要 (LLM) ──
        summarize_step_id = step_id.replace("_scrape_", "_stage_summarize_")

        def do_summarize():
            return summarize_changes(
                current_text=scrape_result.raw_text,
                page_url=page_url,
                scraped_at=db.now_iso(),
                previous_text=previous_text,
                diff_text=diff_text,
            )

        summary = self._run_stage(
            stage="summarize",
            step_id=summarize_step_id,
            run_id=run_id,
            competitor_id=competitor_id,
            fn=do_summarize,
        )

        if not summary or "error" in summary:
            return {"status": "summarize_failed", "url": page_url,
                    "scrape_id": scrape_id, "error": summary.get("error", "Unknown")}

        # 保存变更记录
        changes = summary.get("changes", [])
        for ch in changes:
            self.conn.execute(
                """INSERT INTO changes (scrape_id, change_type, title, location,
                   description, impact_level, impact_summary)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (scrape_id, ch.get("type", ""), ch.get("title", ""),
                 ch.get("location", ""), ch.get("description", ""),
                 ch.get("impact_level", ""), ch.get("impact_summary", "")),
            )

        # 更新结构化 JSON 到 scrapes 表
        self.conn.execute(
            "UPDATE scrapes SET structured_json = ? WHERE id = ?",
            (json.dumps(summary, ensure_ascii=False), scrape_id),
        )

        return {
            "status": "success",
            "url": page_url,
            "scrape_id": scrape_id,
            "changes": changes,
        }

    # ── 阶段 4+5: 组装 + 发送 ─────────────────────────────────────

    def _assemble_and_send(self, run_id: str, competitor_id: int,
                            competitor_name: str, date: str,
                            scrape_results: dict):
        """组装邮件并发送。"""
        assemble_step_id = f"{run_id}_stage_assemble_"
        send_step_id = f"{run_id}_stage_send_"

        # 收集所有变更
        all_changes = []
        pages_monitored = 0
        has_error = False
        error_messages = []

        for url, result in scrape_results.items():
            pages_monitored += 1
            if result.get("status") in ("success", "no_change"):
                all_changes.extend(result.get("changes", []))
            else:
                has_error = True
                error_messages.append(f"{url}: {result.get('error', 'Unknown')}")

        # 阶段 4: 组装
        self._mark_stage(assemble_step_id, run_id, competitor_id, "assemble", "success",
                         output_ref=json.dumps({"changes_count": len(all_changes)}))

        # 阶段 5: 发送
        if all_changes or not has_error:
            # 有变更或无错误 → 发送晨报
            success = send_report(
                to_email=self.recipient,
                competitor_name=competitor_name,
                date=date,
                pages_monitored=pages_monitored,
                changes=all_changes,
                html=True,
            )
            status = "success" if success else "failed"
        else:
            # 抓取失败 → 发送错误通知
            send_error_notification(
                to_email=self.recipient,
                competitor_name=competitor_name,
                date=date,
                error_message="; ".join(error_messages),
            )
            status = "error_notified"

        self._mark_stage(send_step_id, run_id, competitor_id, "send", status)

    # ── 阶段执行器（带断点续传）──────────────────────────────────

    def _run_stage(self, stage: str, step_id: str, run_id: str,
                   competitor_id: int, fn) -> Optional[dict]:
        """执行单个管道阶段。

        如果该阶段之前已成功（检查点存在且状态=success），跳过执行。
        如果之前失败，记录重试次数并执行。
        指数退避：连续失败 N 次等待 STEP_BACKOFF[N-1] 秒。
        """
        existing = self.conn.execute(
            "SELECT status, retry_count FROM pipeline_steps WHERE step_id = ?",
            (step_id,),
        ).fetchone()

        if existing:
            if existing["status"] == "success":
                logger.debug("Step %s already succeeded, skipping", step_id)
                return None  # 已成功，跳过
            retry_count = existing["retry_count"]
        else:
            retry_count = 0

        # 指数退避
        if retry_count > 0 and retry_count <= len(STEP_BACKOFF):
            wait = STEP_BACKOFF[retry_count - 1]
            logger.info("Backoff %ds before retry #%d for %s", wait, retry_count, step_id)
            time.sleep(wait)

        # 标记为 running
        now = db.now_iso()
        self.conn.execute(
            """INSERT INTO pipeline_steps (step_id, pipeline_run_id, competitor_id, stage,
               status, retry_count, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'running', ?, ?, ?)
               ON CONFLICT(step_id) DO UPDATE SET
               status='running', retry_count=retry_count+1, updated_at=?""",
            (step_id, run_id, competitor_id, stage, retry_count, now, now, now),
        )
        self.conn.commit()

        # 执行
        try:
            result = fn()
            self._mark_stage(step_id, run_id, competitor_id, stage, "success",
                             output_ref=json.dumps({"result_type": type(result).__name__})
                             if result is not None else None)
            return result
        except Exception as e:
            error_msg = str(e)
            logger.error("Stage %s failed: %s", step_id, error_msg)
            self.conn.execute(
                """UPDATE pipeline_steps SET status='failed', error_log=?, updated_at=?
                   WHERE step_id=?""",
                (error_msg, db.now_iso(), step_id),
            )
            self.conn.commit()

            # 检查是否超过最大失败次数
            new_count = retry_count + 1
            if new_count >= MAX_STEP_FAILURES:
                logger.critical(
                    "Step %s failed %d times, pausing competitor %d",
                    step_id, new_count, competitor_id,
                )
                self.conn.execute(
                    "UPDATE competitors SET is_active=0 WHERE id=?",
                    (competitor_id,),
                )
                self.conn.commit()
                # 发送告警邮件
                send_error_notification(
                    to_email=self.recipient,
                    competitor_name=f"Competitor #{competitor_id}",
                    date=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    error_message=f"Step {step_id} failed {new_count} times: {error_msg}",
                )

            return None

    def _mark_stage(self, step_id: str, run_id: str, competitor_id: int,
                    stage: str, status: str, input_hash: str = None,
                    output_ref: str = None):
        """标记阶段状态（不执行函数，仅写状态）。"""
        now = db.now_iso()
        self.conn.execute(
            """INSERT INTO pipeline_steps (step_id, pipeline_run_id, competitor_id, stage,
               status, retry_count, input_hash, output_ref, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
               ON CONFLICT(step_id) DO UPDATE SET
               status=?, input_hash=COALESCE(?, input_hash),
               output_ref=COALESCE(?, output_ref), updated_at=?""",
            (step_id, run_id, competitor_id, stage, status,
             input_hash, output_ref, now, now,
             status, input_hash, output_ref, now),
        )
        self.conn.commit()

    # ── 辅助方法 ─────────────────────────────────────────────────

    def _get_competitor(self, competitor_id: int) -> Optional[dict]:
        row = self.conn.execute(
            "SELECT * FROM competitors WHERE id = ?", (competitor_id,)
        ).fetchone()
        return dict(row) if row else None

    def _collect_urls(self, competitor: dict) -> list:
        """收集竞品所有需要抓取的 URL。"""
        urls = [competitor["url"]]
        if competitor.get("blog_url"):
            urls.append(competitor["blog_url"])
        if competitor.get("pricing_url"):
            urls.append(competitor["pricing_url"])
        return urls

    def _get_previous_scrape(self, competitor_id: int, page_url: str) -> tuple:
        """获取最近一次成功抓取的文本和 hash。"""
        row = self.conn.execute(
            """SELECT raw_text, text_hash FROM scrapes
               WHERE competitor_id = ? AND page_url = ? AND status = 'success'
               ORDER BY scraped_at DESC LIMIT 1""",
            (competitor_id, page_url),
        ).fetchone()
        if row:
            return row["raw_text"], row["text_hash"]
        return None, None

    def _ensure_run(self, run_id: str, competitor_id: int, date: str) -> str:
        """确保 pipeline_run 记录存在。"""
        existing = self.conn.execute(
            "SELECT run_id FROM pipeline_runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if existing:
            return run_id
        self.conn.execute(
            """INSERT INTO pipeline_runs (run_id, competitor_id, run_date, overall_status, started_at)
               VALUES (?, ?, ?, 'running', ?)""",
            (run_id, competitor_id, date, db.now_iso()),
        )
        self.conn.commit()
        return run_id

    def _finalize_run(self, run_id: str):
        """根据各步骤状态判断整体 pipeline 状态并写入。"""
        stats = self.conn.execute(
            """SELECT status, COUNT(*) as cnt FROM pipeline_steps
               WHERE pipeline_run_id = ?
               GROUP BY status""",
            (run_id,),
        ).fetchall()

        stats_dict = {row["status"]: row["cnt"] for row in stats}
        total = sum(stats_dict.values())
        failed = stats_dict.get("failed", 0)

        if failed == 0:
            overall = "success"
        elif failed < total:
            overall = "partial_failure"
        else:
            overall = "failed"

        self.conn.execute(
            "UPDATE pipeline_runs SET overall_status=?, finished_at=? WHERE run_id=?",
            (overall, db.now_iso(), run_id),
        )
        self.conn.commit()

    def cleanup(self):
        """清理资源。"""
        self.scraper.cleanup()


def _slugify(text: str) -> str:
    """URL 转短标识符。"""
    return re.sub(r"[^a-zA-Z0-9]", "_", text)[:40]
