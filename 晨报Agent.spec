# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['Z:\\home\\wukong\\.gstack\\projects\\wukong\\src\\main.py'],
    pathex=['Z:\\home\\wukong\\.gstack\\projects\\wukong'],
    binaries=[],
    datas=[(r'Z:\home\wukong\.gstack\projects\wukong\.env.example', '.')],
    hiddenimports=['playwright.sync_api', 'playwright._impl._api_structures', 'requests', 'bs4', 'lxml', 'jinja2', 'dotenv', 'sqlite3', 'smtplib', 'email.mime.text', 'email.mime.multipart', 'tkinter', 'tkinter.ttk', 'tkinter.scrolledtext', 'tkinter.messagebox', 'src.config', 'src.db', 'src.scraper', 'src.summarizer', 'src.mailer', 'src.tools', 'src.agent', 'src.orchestrator', 'src.desktop_ui'],
    hookspath=[],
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
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=True,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
