"""
晨报 MVP — 配置管理
所有配置通过环境变量注入，支持 .env 文件
"""

import os
from dataclasses import dataclass, field
from typing import Optional

# 尝试加载 .env
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.expanduser("~/.gstack/projects/wukong/.env"))
except ImportError:
    pass


@dataclass
class Config:
    """晨报配置"""

    # ── DeepSeek / Claude API ──
    api_base_url: str = os.environ.get(
        "ANTHROPIC_BASE_URL", "https://api.deepseek.com/anthropic"
    )
    api_key: str = os.environ.get("ANTHROPIC_AUTH_TOKEN", "")
    api_model: str = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-20250514")

    # ── 邮件 ──
    smtp_host: str = os.environ.get("WUKONG_SMTP_HOST", "smtp.sendgrid.net")
    smtp_port: int = int(os.environ.get("WUKONG_SMTP_PORT", "587"))
    smtp_user: str = os.environ.get("WUKONG_SMTP_USER", "apikey")
    smtp_pass: str = os.environ.get("WUKONG_SMTP_PASS", "")
    from_email: str = os.environ.get("WUKONG_FROM_EMAIL", "morning-report@wukong.dev")
    from_name: str = os.environ.get("WUKONG_FROM_NAME", "晨报助手")

    # ── 数据库 ──
    db_path: str = os.environ.get(
        "WUKONG_DB_PATH",
        os.path.expanduser("~/.gstack/projects/wukong/wukong.db"),
    )

    # ── 爬虫 ──
    respect_robots: bool = os.environ.get("WUKONG_RESPECT_ROBOTS", "1") == "1"
    request_interval_s: float = float(os.environ.get("WUKONG_REQUEST_INTERVAL", "5"))

    # ── 调度 ──
    recipient_email: str = os.environ.get("WUKONG_RECIPIENT", "")
    cron_schedule: str = os.environ.get("WUKONG_CRON", "0 7 * * 1-5")  # 工作日早上7点

    # ── 日志 ──
    verbose: bool = os.environ.get("WUKONG_VERBOSE", "0") == "1"

    @property
    def is_configured(self) -> bool:
        """检查必要配置是否齐全。"""
        return bool(self.api_key and self.smtp_pass and self.recipient_email)
