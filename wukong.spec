# -*- mode: python ; coding: utf-8 -*-
"""
晨报 Agent — PyInstaller spec (Linux & Windows)
用法: pyinstaller wukong.spec
"""

import os
from pathlib import Path

ROOT = Path(os.path.abspath(SPECPATH))  # SPECPATH 已是 spec 文件所在目录

a = Analysis(
    [str(ROOT / 'src' / 'main.py')],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        # .env 配置文件（如果存在）
        (str(ROOT / '.env'), '.') if (ROOT / '.env').exists() else None,
        # .env.example 模板（始终打包）
        (str(ROOT / '.env.example'), '.') if (ROOT / '.env.example').exists() else None,
    ],
    hiddenimports=[
        'requests', 'urllib3', 'certifi', 'charset_normalizer', 'idna',
        'bs4', 'lxml', 'lxml.etree',
        'jinja2', 'jinja2.ext',
        'python-dotenv', 'dotenv',
        'playwright', 'playwright.sync_api',
        'playwright._impl', 'playwright._impl._api_structures',
        'sqlite3', 'email', 'email.mime.text', 'email.mime.multipart', 'smtplib',
        'json', 'logging', 'threading',
        'tkinter', 'tkinter.ttk', 'tkinter.scrolledtext', 'tkinter.messagebox',
        'hashlib', 'difflib', 're', 'urllib.parse', 'pathlib', 'dataclasses',
        # 项目所有模块（确保相对导入被追踪）
        'src', 'src.config', 'src.db', 'src.scraper', 'src.summarizer',
        'src.mailer', 'src.tools', 'src.agent', 'src.orchestrator',
        'src.desktop_ui', 'src.main',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter.test', 'unittest', 'pydoc', 'distutils', 'setuptools', 'pip',
    ],
)

# 过滤掉 None 的 data 条目
a.datas = [d for d in a.datas if d is not None]

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='晨报Agent',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,            # Windows: GUI 模式 (用 pythonw.exe 行为)
    disable_windowed_traceback=True,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / 'assets' / 'icon.ico') if (ROOT / 'assets' / 'icon.ico').exists() else None,
)
