"""
晨报 MVP — 配置管理
所有配置通过环境变量注入，支持 .env 文件
"""

import os
import sys
from dataclasses import dataclass
from typing import Optional


def get_app_data_dir() -> str:
    """返回应用数据目录（跨平台，可写）。

    Frozen (PyInstaller exe):
      Windows:  %APPDATA%/晨报Agent
      Linux:    ~/.gstack/projects/wukong
    非 frozen (开发):
      优先 WUKONG_ROOT 环境变量，否则 ~/.gstack/projects/wukong
    """
    if getattr(sys, "frozen", False):
        if sys.platform == "win32":
            appdata = os.environ.get("APPDATA", os.path.expanduser("~"))
            return os.path.join(appdata, "晨报Agent")
        else:
            return os.path.expanduser("~/.gstack/projects/wukong")
    else:
        return os.environ.get(
            "WUKONG_ROOT",
            os.path.expanduser("~/.gstack/projects/wukong"),
        )


# 尝试加载 .env（优先从 app data dir，其次当前目录）
_ENV_PATH = os.path.join(get_app_data_dir(), ".env")
try:
    from dotenv import load_dotenv
    if os.path.exists(_ENV_PATH):
        load_dotenv(_ENV_PATH)
    elif os.path.exists(".env"):
        load_dotenv(".env")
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
        os.path.join(get_app_data_dir(), "wukong.db"),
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
