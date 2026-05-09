@echo off
REM ============================================================
REM  晨报 Agent — Windows .exe 构建脚本
REM  用法: 双击运行，或在 PowerShell 中执行
REM  前置: Python 3.11+, pip, playwright
REM ============================================================

echo.
echo   [INFO]  晨报 Agent — 打包脚本
echo   ============================
echo.

REM 1. 检查 Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo   [ERROR] 未找到 Python，请先安装 Python 3.11+
    pause
    exit /b 1
)

REM 2. 安装依赖
echo   [1/4] 安装 Python 依赖...
pip install -r requirements.txt -q
pip install pyinstaller -q

REM 3. 安装 Playwright 浏览器
echo   [2/4] 安装 Chromium 浏览器...
playwright install chromium

REM 4. 打包
echo   [3/4] 打包为 .exe...
pyinstaller ^
  --onefile ^
  --windowed ^
  --name "晨报Agent" ^
  --paths . ^
  --add-data ".env.example;." ^
  --collect-all requests ^
  --collect-all bs4 ^
  --collect-all lxml ^
  --collect-all jinja2 ^
  --collect-all python-dotenv ^
  --collect-all playwright ^
  --hidden-import playwright.sync_api ^
  --hidden-import playwright._impl._api_structures ^
  src/main.py

REM 5. 输出
echo.
echo   [4/4] 完成!
echo.
echo   输出文件: dist\晨报Agent.exe
echo   文件大小:
dir dist\晨报Agent.exe 2>nul
echo.
echo   将 dist\晨报Agent.exe 复制到任意位置即可运行。
echo   首次运行前需配置: 启动后进入各标签页填写 API Key / 邮箱等。
echo.
pause
