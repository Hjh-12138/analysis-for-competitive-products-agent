"""
爬虫引擎 — 晨报 MVP
支持站点分类（静态/动态）、反爬对抗、指数退避重试、健康监控
"""

import hashlib
import random
import time
import re
import sys
import os
import logging
from urllib.parse import urljoin, urlparse
from dataclasses import dataclass, field
from typing import Optional

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

# ── User-Agent 轮换池 ──────────────────────────────────────────────
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4.1 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:127.0) Gecko/20100101 Firefox/127.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Edg/126.0.0.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
]

# 常见 viewport 分辨率
VIEWPORTS = [
    {"width": 1920, "height": 1080},
    {"width": 1440, "height": 900},
    {"width": 1366, "height": 768},
    {"width": 1536, "height": 864},
    {"width": 1280, "height": 720},
]

# 重试策略: (次数, 等待秒数)
RETRY_SCHEDULE = [(1, 30), (2, 300), (3, 900)]


@dataclass
class ScrapeResult:
    """抓取结果"""
    page_url: str
    page_type: str           # 'static' | 'dynamic'
    raw_text: str
    text_hash: str
    http_status: int
    response_time_ms: int
    success: bool
    error_message: str = ""
    raw_html: str = ""

    def to_dict(self) -> dict:
        return {
            "page_url": self.page_url,
            "page_type": self.page_type,
            "raw_text": self.raw_text,
            "text_hash": self.text_hash,
            "http_status": self.http_status,
            "response_time_ms": self.response_time_ms,
            "status": "success" if self.success else "failed",
            "error_message": self.error_message,
            "raw_html": self.raw_html,
        }


class Scraper:
    """爬虫引擎。MVP 阶段仅支持公开可访问页面。"""

    def __init__(self, respect_robots: bool = True, request_interval_s: float = 5.0):
        self.respect_robots = respect_robots
        self.request_interval_s = request_interval_s
        self._last_request_time: dict[str, float] = {}  # domain -> timestamp
        self._playwright = None
        self._browser = None
        self._robots_cache: dict[str, bool] = {}  # domain -> allowed

    # ── 站点分类 ──────────────────────────────────────────────────

    def classify_site(self, url: str) -> str:
        """
        用轻量 HTTP HEAD/GET 探测站点类型。
        返回 'static' 或 'dynamic'。
        """
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": random.choice(USER_AGENTS)},
                timeout=15,
                allow_redirects=True,
            )
            content_type = resp.headers.get("Content-Type", "")
            body = resp.text[:2000].lower()

            # SPA 框架特征
            spa_markers = [
                "<div id=", "react", "vue", "angular",
                "__NEXT_DATA__", "__NUXT__", "window.__",
                "main.", "chunk.", "bundle.",
            ]
            if any(m in body for m in spa_markers):
                return "dynamic"
            if "text/html" in content_type and "<html" in body:
                return "static"
            return "dynamic"  # 默认走浏览器
        except Exception:
            return "dynamic"  # 探测失败，走浏览器兜底

    # ── 静态抓取 ──────────────────────────────────────────────────

    def scrape_static(self, url: str) -> ScrapeResult:
        """用 requests + BeautifulSoup 抓取静态页面。"""
        headers = self._build_headers(url)
        t0 = time.monotonic()

        try:
            resp = requests.get(url, headers=headers, timeout=30, allow_redirects=True)
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            resp.raise_for_status()

            soup = BeautifulSoup(resp.text, "lxml")
            # 移除 script/style 标签
            for tag in soup(["script", "style", "nav", "footer", "header"]):
                tag.decompose()
            raw_text = soup.get_text(separator="\n", strip=True)
            text_hash = hashlib.sha256(raw_text.encode()).hexdigest()

            return ScrapeResult(
                page_url=url,
                page_type="static",
                raw_text=raw_text,
                text_hash=text_hash,
                http_status=resp.status_code,
                response_time_ms=elapsed_ms,
                success=True,
                raw_html=resp.text,
            )
        except requests.RequestException as e:
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            status = getattr(e.response, "status_code", 0) if hasattr(e, "response") and e.response else 0
            return ScrapeResult(
                page_url=url,
                page_type="static",
                raw_text="",
                text_hash="",
                http_status=status,
                response_time_ms=elapsed_ms,
                success=False,
                error_message=str(e),
            )

    # ── 动态抓取（Playwright）─────────────────────────────────────

    def _get_browser(self):
        """懒加载 Playwright 浏览器实例。frozen exe 时自动设置浏览器路径。"""
        if self._browser is None:
            from playwright.sync_api import sync_playwright

            # frozen exe: 设置浏览器搜索路径
            if getattr(sys, "frozen", False):
                from src.config import get_app_data_dir
                browsers_path = os.path.join(get_app_data_dir(), "ms-playwright")
                if not os.path.isdir(browsers_path):
                    raise RuntimeError(
                        f"Playwright Chromium 浏览器未安装。\n"
                        f"请在 GUI 中点击「安装浏览器」按钮，\n"
                        f"或手动将 Chromium 放到: {browsers_path}\n"
                        f"预期路径: {browsers_path}/chromium-*/chrome-win/chrome.exe"
                    )
                # 设置环境变量让 Playwright 找到浏览器
                os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", browsers_path)

            self._playwright = sync_playwright().start()
            viewport = random.choice(VIEWPORTS)
            self._browser = self._playwright.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-gpu",
                    "--disable-dev-shm-usage",
                    "--disable-blink-features=AutomationControlled",
                ],
            )
        return self._browser

    def scrape_dynamic(self, url: str) -> ScrapeResult:
        """用 Playwright 抓取 JS 渲染页面。"""
        t0 = time.monotonic()

        try:
            browser = self._get_browser()
            viewport = random.choice(VIEWPORTS)
            context = browser.new_context(
                user_agent=random.choice(USER_AGENTS),
                viewport=viewport,
                locale="zh-CN",
            )
            page = context.new_page()
            page.set_extra_http_headers({"Referer": self._referer_for(url)})

            # 等待关键内容出现或超时
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass  # 15s 后不管是否 idle

            raw_text = page.inner_text("body")
            text_hash = hashlib.sha256(raw_text.encode()).hexdigest()
            status = page.evaluate("() => document.readyState")
            elapsed_ms = int((time.monotonic() - t0) * 1000)

            context.close()

            return ScrapeResult(
                page_url=url,
                page_type="dynamic",
                raw_text=raw_text,
                text_hash=text_hash,
                http_status=200,  # Playwright 不直接暴露 HTTP status
                response_time_ms=elapsed_ms,
                success=True,
                raw_html=page.content(),
            )
        except Exception as e:
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            return ScrapeResult(
                page_url=url,
                page_type="dynamic",
                raw_text="",
                text_hash="",
                http_status=0,
                response_time_ms=elapsed_ms,
                success=False,
                error_message=str(e),
            )

    # ── 主入口：自动分类并抓取 ────────────────────────────────────

    def scrape(self, url: str) -> ScrapeResult:
        """
        自动分类站点类型并抓取。
        内置 robots.txt 检查、请求间隔、重试。
        """
        # 0. robots.txt 检查
        if self.respect_robots and not self._check_robots(url):
            return ScrapeResult(
                page_url=url, page_type="",
                raw_text="", text_hash="",
                http_status=403, response_time_ms=0,
                success=False,
                error_message="Blocked by robots.txt",
            )

        # 1. 请求间隔
        self._enforce_interval(url)

        # 2. 分类
        site_type = self.classify_site(url)

        # 3. 抓取 + 重试
        for attempt, wait_s in RETRY_SCHEDULE:
            result = (
                self.scrape_static(url) if site_type == "static"
                else self.scrape_dynamic(url)
            )
            if result.success:
                return result

            status = result.http_status
            # 永久性错误不重试
            if status in (403, 404, 410, 451):
                result.error_message = f"Permanent error HTTP {status}: {result.error_message}"
                return result

            logger.warning(
                "Scrape attempt %d/%d failed for %s (HTTP %d): %s",
                attempt, len(RETRY_SCHEDULE), url, status, result.error_message,
            )
            time.sleep(wait_s)

        return result  # 所有重试失败

    # ── 辅助方法 ──────────────────────────────────────────────────

    def _build_headers(self, url: str) -> dict:
        return {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate, br",
            "Referer": self._referer_for(url),
            "DNT": "1",
        }

    @staticmethod
    def _referer_for(url: str) -> str:
        """构造 Referer：目标网站首页。"""
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}/"

    @staticmethod
    def _domain(url: str) -> str:
        return urlparse(url).netloc

    def _enforce_interval(self, url: str):
        """确保同域请求间隔 >= request_interval_s。"""
        domain = self._domain(url)
        last = self._last_request_time.get(domain, 0)
        elapsed = time.time() - last
        if elapsed < self.request_interval_s:
            time.sleep(self.request_interval_s - elapsed)
        self._last_request_time[domain] = time.time()

    def _check_robots(self, url: str) -> bool:
        """检查 robots.txt 是否允许抓取。带缓存。"""
        domain = self._domain(url)
        if domain in self._robots_cache:
            return self._robots_cache[domain]

        robots_url = f"{urlparse(url).scheme}://{domain}/robots.txt"
        try:
            resp = requests.get(robots_url, timeout=10)
            if resp.status_code == 200:
                # 简单检查：包含 Disallow: / 则不允许
                if re.search(r"^\s*Disallow:\s*/\s*$", resp.text, re.MULTILINE):
                    self._robots_cache[domain] = False
                    return False
        except Exception:
            pass

        self._robots_cache[domain] = True
        return True

    def cleanup(self):
        """清理 Playwright 资源。"""
        if self._browser:
            self._browser.close()
        if self._playwright:
            self._playwright.stop()
        self._browser = None
        self._playwright = None
