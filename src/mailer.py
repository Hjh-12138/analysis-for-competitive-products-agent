"""
邮件模块 — 晨报 MVP
Jinja2 模板 + SMTP 发送
"""

import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from typing import Optional

from jinja2 import Template

# ── 邮件模板 ─────────────────────────────────────────────────────

REPORT_TEMPLATE = Template("""\
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 640px; margin: 0 auto; padding: 20px; color: #333; }
        h1 { font-size: 20px; color: #1a1a1a; border-bottom: 2px solid #2563eb; padding-bottom: 8px; }
        .change { margin: 16px 0; padding: 12px 16px; border-left: 4px solid #e5e7eb; border-radius: 4px; background: #f9fafb; }
        .change.high { border-left-color: #dc2626; background: #fef2f2; }
        .change.medium { border-left-color: #f59e0b; background: #fffbeb; }
        .change.low { border-left-color: #6b7280; background: #f9fafb; }
        .change-type { font-size: 12px; font-weight: 600; text-transform: uppercase; color: #6b7280; margin-bottom: 4px; }
        .change-title { font-size: 16px; font-weight: 600; margin-bottom: 4px; }
        .change-location { font-size: 12px; color: #9ca3af; margin-bottom: 6px; }
        .change-desc { font-size: 14px; line-height: 1.5; margin-bottom: 6px; }
        .change-impact { font-size: 13px; color: #dc2626; font-style: italic; }
        .summary { font-size: 13px; color: #6b7280; margin-top: 20px; padding-top: 12px; border-top: 1px solid #e5e7eb; }
        .no-change { color: #059669; font-weight: 500; }
        .deep-analysis { margin-top: 10px; padding: 10px 12px; background: #f0f4ff; border-radius: 6px; border: 1px solid #dbeafe; }
        .da-label { font-size: 12px; font-weight: 700; color: #2563eb; margin-bottom: 6px; text-transform: uppercase; }
        .da-item { font-size: 13px; margin-bottom: 4px; line-height: 1.5; }
        .da-tag { display: inline-block; padding: 1px 8px; border-radius: 3px; font-size: 11px; font-weight: 700; margin-right: 6px; }
        .da-tag.threat { background: #fee2e2; color: #dc2626; }
        .da-tag.opportunity { background: #d1fae5; color: #059669; }
        .da-tag.neutral { background: #e5e7eb; color: #6b7280; }
        .da-text { color: #374151; }
        .da-label-sm { font-size: 11px; font-weight: 600; color: #6b7280; }
        .footer { font-size: 12px; color: #9ca3af; margin-top: 24px; }
    </style>
</head>
<body>
    <h1>📊 {{ competitor_name }} 昨日动态 — {{ date }}</h1>

    {% if changes %}
    <p><strong>{{ competitor_name }}</strong> 昨日监测到 <strong>{{ changes|length }} 项</strong>变更：</p>

    {% for change in changes %}
    <div class="change {{ change.impact_level }}">
        <div class="change-type">{{ change.type }}</div>
        <div class="change-title">{{ loop.index }}. {{ change.title }}</div>
        {% if change.location %}<div class="change-location">📍 {{ change.location }}</div>{% endif %}
        <div class="change-desc">{{ change.description }}</div>
        {% if change.impact_summary %}<div class="change-impact">💡 {{ change.impact_summary }}</div>{% endif %}
        {% if change.threat_or_opportunity %}
        <div class="deep-analysis">
            <div class="da-label">🎯 深度分析</div>
            <div class="da-item">
                <span class="da-tag {{ 'threat' if change.threat_or_opportunity == '威胁' else 'opportunity' if change.threat_or_opportunity == '机会' else 'neutral' }}">{{ change.threat_or_opportunity }}</span>
                <span class="da-text">{{ change.reasoning }}</span>
            </div>
            {% if change.action_advice %}
            <div class="da-item">
                <span class="da-label-sm">📋 行动建议：</span>{{ change.action_advice }}
            </div>
            {% endif %}
            {% if change.trend_signal %}
            <div class="da-item">
                <span class="da-label-sm">📈 趋势信号：</span>{{ change.trend_signal }}
            </div>
            {% endif %}
        </div>
        {% endif %}
    </div>
    {% endfor %}

    {% else %}
    <p class="no-change">✅ <strong>{{ competitor_name }}</strong> 昨日监测 {{ pages_monitored }} 个页面，未发现变更。</p>
    {% endif %}

    <div class="summary">
        昨日监测 {{ pages_monitored }} 个页面，{{ changes|length }} 项变更，{{ no_change_count }} 项无变化。
    </div>

    <div class="footer">
        退订：回复「退订」即可取消。由 晨报 MVP 自动生成。
    </div>
</body>
</html>
""")

PLAIN_TEXT_TEMPLATE = Template("""\
【晨报】{{ competitor_name }} 昨日动态 — {{ date }}

{% if changes %}
{{ competitor_name }} 昨日监测到 {{ changes|length }} 项变更：

{% for change in changes %}
{{ loop.index }}. {{ change.type }}：{{ change.title }}
   {% if change.location %}位置：{{ change.location }}{% endif %}
   描述：{{ change.description }}
   {% if change.impact_summary %}影响：{{ change.impact_summary }}{% endif %}
{% endfor %}
{% else %}
{{ competitor_name }} 昨日监测 {{ pages_monitored }} 个页面，未发现变更。
{% endif %}

昨日监测 {{ pages_monitored }} 个页面，{{ changes|length }} 项变更，{{ no_change_count }} 项无变化。

退订：回复「退订」即可取消。
""")

ERROR_TEMPLATE = Template("""\
【系统通知】晨报抓取异常 — {{ date }}

今日 {{ competitor_name }} 的抓取未成功完成。

错误信息：{{ error_message }}

系统将在下次周期自动重试。如连续失败 3 次，开发者将收到告警。
""")


# ── SMTP 配置 ────────────────────────────────────────────────────

SMTP_HOST = os.environ.get("WUKONG_SMTP_HOST", "smtp.sendgrid.net")
SMTP_PORT = int(os.environ.get("WUKONG_SMTP_PORT", "587"))
SMTP_USER = os.environ.get("WUKONG_SMTP_USER", "apikey")
SMTP_PASS = os.environ.get("WUKONG_SMTP_PASS", "")
FROM_EMAIL = os.environ.get("WUKONG_FROM_EMAIL", "morning-report@wukong.dev")
FROM_NAME = os.environ.get("WUKONG_FROM_NAME", "晨报助手")


def send_report(
    to_email: str,
    competitor_name: str,
    date: str,
    pages_monitored: int,
    changes: list,
    html: bool = True,
) -> bool:
    """发送晨报邮件。

    Args:
        to_email: 收件人
        competitor_name: 竞品名称
        date: 日期字符串 (如 2026-05-08)
        pages_monitored: 监测页面数
        changes: 变更列表，每项包含 type, title, location, description, impact_level, impact_summary
        html: True=发送 HTML 邮件, False=纯文本

    Returns:
        发送成功返回 True
    """
    no_change_count = pages_monitored - len(changes)

    subject = f"【晨报】{competitor_name} 昨日动态 — {date}"

    if html:
        html_body = REPORT_TEMPLATE.render(
            competitor_name=competitor_name,
            date=date,
            changes=changes,
            pages_monitored=pages_monitored,
            no_change_count=no_change_count,
        )
        plain_body = PLAIN_TEXT_TEMPLATE.render(
            competitor_name=competitor_name,
            date=date,
            changes=changes,
            pages_monitored=pages_monitored,
            no_change_count=no_change_count,
        )
        body = None
    else:
        html_body = None
        plain_body = PLAIN_TEXT_TEMPLATE.render(
            competitor_name=competitor_name,
            date=date,
            changes=changes,
            pages_monitored=pages_monitored,
            no_change_count=no_change_count,
        )
        body = plain_body

    return _send_email(to_email, subject, plain_body, html_body)


def send_error_notification(
    to_email: str,
    competitor_name: str,
    date: str,
    error_message: str,
) -> bool:
    """发送抓取失败通知。"""
    subject = f"【系统通知】{competitor_name} 晨报抓取异常 — {date}"
    plain_body = ERROR_TEMPLATE.render(
        competitor_name=competitor_name,
        date=date,
        error_message=error_message,
    )
    return _send_email(to_email, subject, plain_body)


def _send_email(to: str, subject: str, plain_body: str, html_body: Optional[str] = None) -> bool:
    """底层 SMTP 发送。"""
    try:
        msg = MIMEMultipart("alternative") if html_body else MIMEText(plain_body, "plain", "utf-8")
        if html_body:
            msg.attach(MIMEText(plain_body, "plain", "utf-8"))
            msg.attach(MIMEText(html_body, "html", "utf-8"))

        msg["Subject"] = subject
        msg["From"] = FROM_EMAIL
        msg["To"] = to

        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)

        return True
    except Exception as e:
        print(f"[mailer] Failed to send email to {to}: {e}")
        return False
