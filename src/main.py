#!/usr/bin/env python3
"""
晨报 — 智能竞品分析助手
用法：
    python -m src.main                          # Pipeline 模式（固定管道）
    python -m src.main --agent                  # Agent 模式（LLM 自主决策）
    python -m src.main --desktop                # 启动桌面 UI 配置面板
    python -m src.main --competitor 1           # 处理指定竞品
    python -m src.main --add "竞品名" "URL"     # 添加竞品
    python -m src.main --list                   # 列出所有竞品
    python -m src.main --verbose                # 详细日志
    python -m src.main --dry-run                # 检查配置
"""

import argparse
import logging
import sys
import os

# PyInstaller frozen exe 全局异常弹窗（console=False 时错误不可见）
if getattr(sys, 'frozen', False):
    import traceback
    import tkinter.messagebox as tk_msg

    def _show_fatal_error(exc_type, exc_value, exc_tb):
        details = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        try:
            tk_msg.showerror("晨报 Agent 启动错误", details)
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc_value, exc_tb)  # 仍打印到 stderr（如果存在）

    sys.excepthook = _show_fatal_error

# Windows 控制台默认 GBK，强制 UTF-8 以兼容中文输出
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config import Config
from src.db import get_db, now_iso
from src.orchestrator import PipelineOrchestrator
from src.agent import MorningReportAgent


def setup_logging(verbose: bool):
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def add_competitor(conn, name: str, url: str, blog_url: str = None, pricing_url: str = None):
    conn.execute(
        """INSERT INTO competitors (name, url, blog_url, pricing_url, is_active, created_at)
           VALUES (?, ?, ?, ?, 1, ?)""",
        (name, url, blog_url, pricing_url, now_iso()),
    )
    conn.commit()
    print(f"[OK] 已添加竞品: {name} ({url})")


def list_competitors(conn):
    rows = conn.execute(
        "SELECT id, name, url, is_active, created_at FROM competitors ORDER BY id"
    ).fetchall()
    if not rows:
        print("暂无竞品。使用 --add 添加第一个。")
        return
    for r in rows:
        status = "[+]" if r["is_active"] else "[-]"
        print(f"  {status} [{r['id']}] {r['name']} — {r['url']}")


def run_pipeline(config: Config, logger: logging.Logger, competitor_id: int = None):
    """固定 5 阶段管道模式。"""
    conn = get_db()
    orchestrator = PipelineOrchestrator(conn, config.recipient_email)
    try:
        if competitor_id:
            result = orchestrator.run_for_competitor(competitor_id)
            logger.info("Result: %s", result)
        else:
            competitors = conn.execute(
                "SELECT id, name FROM competitors WHERE is_active = 1"
            ).fetchall()
            if not competitors:
                logger.warning("没有活跃竞品。使用 --add 添加。")
                return
            logger.info("Pipeline 模式 — 处理 %d 个竞品...", len(competitors))
            for comp in competitors:
                logger.info("── 处理: %s ──", comp["name"])
                result = orchestrator.run_for_competitor(comp["id"])
                logger.info("  → %s", result.get("status", "unknown"))
            logger.info("全部处理完成 [OK]")
    finally:
        orchestrator.cleanup()
        conn.close()


def run_agent(config: Config, logger: logging.Logger):
    """LLM Agent 自主决策模式。"""
    conn = get_db()
    agent = MorningReportAgent(conn, verbose=config.verbose)
    try:
        result = agent.run()
        logger.info("Agent 运行结果: %s", result)

        if result.get("status") == "success":
            print(f"\n[OK] Agent 完成 — {result.get('iterations', '?')} 轮迭代")
            if result.get("reasoning"):
                print(f"[分析] {result['reasoning']}")
        else:
            print(f"\n[WARN] Agent 未正常完成: {result.get('status', 'unknown')}")
    finally:
        agent.cleanup()
        conn.close()


def install_browser():
    """安装 Playwright Chromium 浏览器到应用数据目录。"""
    import subprocess

    browsers_path = os.path.join(
        os.environ.get(
            "PLAYWRIGHT_BROWSERS_PATH",
            os.path.join(os.path.expanduser("~"), ".gstack", "projects", "wukong", "ms-playwright"),
        )
    )
    if getattr(sys, "frozen", False):
        from src.config import get_app_data_dir
        browsers_path = os.path.join(get_app_data_dir(), "ms-playwright")

    os.makedirs(browsers_path, exist_ok=True)
    env = os.environ.copy()
    env["PLAYWRIGHT_BROWSERS_PATH"] = browsers_path

    print(f"正在安装 Playwright Chromium...")
    print(f"安装路径: {browsers_path}")
    print(f"(约 300MB，请耐心等待)\\n")

    try:
        result = subprocess.run(
            [sys.executable, "-m", "playwright", "install", "chromium"],
            env=env,
            check=False,
            capture_output=False,
        )
        if result.returncode == 0:
            print(f"\\n[OK] Chromium 已安装到: {browsers_path}")
        else:
            print(f"\\n[FAIL] 安装失败 (exit {result.returncode})")
            print("请手动运行: playwright install chromium")
            sys.exit(1)
    except Exception as e:
        print(f"\\n[FAIL] 安装出错: {e}")
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="晨报 — 智能竞品分析助手")
    parser.add_argument("--agent", action="store_true",
                        help="Agent 模式：LLM 自主决策（替代固定 Pipeline）")
    parser.add_argument("--desktop", action="store_true",
                        help="启动桌面 UI 配置面板")
    parser.add_argument("--competitor", type=int, help="处理指定竞品 ID")
    parser.add_argument("--add", nargs=2, metavar=("NAME", "URL"), help="添加竞品")
    parser.add_argument("--blog", help="竞品博客 URL (与 --add 一起使用)")
    parser.add_argument("--pricing", help="竞品定价页 URL (与 --add 一起使用)")
    parser.add_argument("--list", action="store_true", help="列出所有竞品")
    parser.add_argument("--verbose", "-v", action="store_true", help="详细日志")
    parser.add_argument("--dry-run", action="store_true", help="检查配置，不运行")
    parser.add_argument("--install-browser", action="store_true",
                        help="安装 Playwright Chromium 浏览器（动态站点抓取依赖）")

    # 双击 exe 无命令行参数时默认启动 GUI（console=False 模式必须显示窗口）
    if getattr(sys, 'frozen', False) and not sys.stdout:
        from src.desktop_ui import launch
        launch()
        return

    args = parser.parse_args()

    if args.install_browser:
        install_browser()
        return

    if args.desktop:
        from src.desktop_ui import launch
        launch()
        return

    setup_logging(args.verbose)
    logger = logging.getLogger("main")

    config = Config()
    if args.verbose:
        config.verbose = True

    if args.add:
        conn = get_db()
        add_competitor(conn, args.add[0], args.add[1], args.blog, args.pricing)
        conn.close()
        return

    if args.list:
        conn = get_db()
        list_competitors(conn)
        conn.close()
        return

    if args.dry_run:
        ok = config.is_configured
        mode = "Agent" if args.agent else "Pipeline"
        print(f"模式:          {mode}")
        print(f"API Key:       {'[OK]' if config.api_key else '[MISS] 未设置'}")
        print(f"SMTP:          {'[OK]' if config.smtp_pass else '[MISS] 未设置'}")
        print(f"Recipient:     {'[OK]' if config.recipient_email else '[MISS] 未设置'}")
        print(f"DB Path:       {config.db_path}")
        print(f"总状态:        {'[OK] 可以运行' if ok else '[MISS] 配置不完整'}")
        return

    if not config.is_configured:
        logger.error("配置不完整。用 --desktop 打开配置面板，或手动设置环境变量。")
        sys.exit(1)

    if args.agent:
        run_agent(config, logger)
    else:
        run_pipeline(config, logger, competitor_id=args.competitor)


if __name__ == "__main__":
    main()
