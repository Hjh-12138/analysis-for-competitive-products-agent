# -*- mode: python ; coding: utf-8 -*-
# 晨报Agent PyInstaller spec - Windows 可移植版本
# 使用时将 PROJECT_ROOT 替换为实际项目绝对路径，或在项目根目录运行：
#   pyinstaller --clean 晨报Agent.spec

import os
import sys
from pathlib import Path

# ── 路径配置 ──
# 项目根目录（spec 所在目录）
PROJECT_ROOT = os.path.dirname(os.path.abspath(SPECPATH))

# ── Playwright hook 目录（让 PyInstaller 能找到 playwright 的数据文件） ──
_playwright_hooks = []
try:
    import playwright
    _pw_dir = os.path.dirname(playwright.__file__)
    _hook_dir = os.path.join(_pw_dir, "_impl", "__pyinstaller")
    if os.path.isdir(_hook_dir):
        _playwright_hooks = [_hook_dir]
except ImportError:
    pass

# ── certifi cacert.pem ──
_certifi_data = []
try:
    import certifi
    _certifi_data = [(certifi.where(), "certifi")]
except ImportError:
    pass

# ── .env 文件（如果存在则打包，否则打包 .env.example 作为模板） ──
_env_path = os.path.join(PROJECT_ROOT, ".env")
_env_example = os.path.join(PROJECT_ROOT, ".env.example")
if os.path.exists(_env_path):
    _env_data = [(_env_path, ".")]
elif os.path.exists(_env_example):
    _env_data = [(_env_example, ".env.example")]
else:
    _env_data = []

# ── Playwright 浏览器 ──
# Chromium 浏览器二进制文件路径（Windows）
_playwright_browsers = []
_pw_browsers_path = os.environ.get(
    "PLAYWRIGHT_BROWSERS_PATH",
    os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                 "ms-playwright"),
)
if os.path.isdir(_pw_browsers_path):
    for root, dirs, files in os.walk(_pw_browsers_path):
        for f in files:
            src = os.path.join(root, f)
            dst = os.path.join("ms-playwright", os.path.relpath(root, _pw_browsers_path))
            _playwright_browsers.append((src, dst))
    print(f"[spec] 发现 Playwright 浏览器: {_pw_browsers_path}")
else:
    print(f"[spec] 警告: Playwright 浏览器目录不存在: {_pw_browsers_path}")
    print(f"[spec] 用户首次运行需安装 Chromium：点击 GUI 的「安装浏览器」按钮")

# ── 合并数据文件 ──
all_datas = _certifi_data + _env_data + _playwright_browsers

a = Analysis(
    [os.path.join(PROJECT_ROOT, 'src', 'main.py')],
    pathex=[PROJECT_ROOT],
    binaries=[],
    datas=all_datas if all_datas else None,
    hiddenimports=[
        'playwright.sync_api',
        'playwright._impl._api_structures',
        'playwright._impl._transport',
        'playwright._impl._connection',
        'playwright._impl._object_factory',
        'requests',
        'bs4',
        'lxml',
        'lxml.etree',
        'jinja2',
        'dotenv',
        'sqlite3',
        'smtplib',
        'email.mime.text',
        'email.mime.multipart',
        'tkinter',
        'tkinter.ttk',
        'tkinter.scrolledtext',
        'tkinter.messagebox',
        'certifi',
        'greenlet',
        'src.config',
        'src.db',
        'src.scraper',
        'src.summarizer',
        'src.mailer',
        'src.tools',
        'src.agent',
        'src.orchestrator',
        'src.desktop_ui',
    ],
    hookspath=_playwright_hooks + [],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='晨报Agent',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[
        'lxml',           # C 扩展可能被 UPX 损坏
        'greenlet',       # Playwright 依赖
        'playwright',     # 避免损坏
    ],
    runtime_tmpdir=None,
    console=True,                       # 开启控制台用于调试（release 时可改回 False）
    disable_windowed_traceback=False,    # 允许异常弹窗
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
