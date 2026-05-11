"""
晨报 Agent — Windows 桌面 UI (tkinter)
零额外依赖，Python 原生 GUI。

4 个标签页：
  1. LLM API   — DeepSeek 端点配置 + 测试连接
  2. 竞品管理   — 增删改查竞品 URL
  3. 邮箱配置   — SMTP 配置 + 测试发送
  4. 运行       — 触发 Agent + 实时日志
"""

import json
import os
import sys
import sqlite3
import threading
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
from pathlib import Path

# ── 路径初始化 ────────────────────────────────────────────
from src.config import get_app_data_dir

DATA_DIR = Path(get_app_data_dir())        # 可写数据目录（配置/DB/日志）
DATA_DIR.mkdir(parents=True, exist_ok=True)

if getattr(sys, 'frozen', False):
    BUNDLE_DIR = Path(sys._MEIPASS)        # PyInstaller 临时解压目录（只读）
else:
    BUNDLE_DIR = Path(os.environ.get(
        "WUKONG_ROOT", os.path.expanduser("~/.gstack/projects/wukong")
    ))
sys.path.insert(0, str(BUNDLE_DIR / "src"))

from src.db import get_db, now_iso

# ── 样式常量 ────────────────────────────────────────────────

FONT = ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "TkDefaultFont", 10)
FONT_TITLE = ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "TkDefaultFont", 12, "bold")
FONT_MONO = ("Consolas", "Courier New", "TkFixedFont", 10)
FONT_SMALL = ("Microsoft YaHei", "SimHei", "TkDefaultFont", 9)
PAD = {"padx": 12, "pady": 6}
PAD_L = {"padx": (12, 4), "pady": 6}
PAD_R = {"padx": (4, 12), "pady": 6}


# ── 主窗口 ──────────────────────────────────────────────────

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("晨报 Agent — 智能竞品分析")
        self.geometry("780x580")
        self.minsize(640, 480)

        # 居中
        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = 780, 580
        self.geometry(f"{w}x{h}+{(sw-w)//2}+{(sh-h)//2}")

        # 顶栏
        top = ttk.Frame(self)
        top.pack(fill=tk.X, **PAD)
        ttk.Label(top, text="晨报 Agent", font=FONT_TITLE).pack(side=tk.LEFT)
        self.status_var = tk.StringVar(value="就绪")
        ttk.Label(top, textvariable=self.status_var, font=FONT_SMALL,
                  foreground="gray").pack(side=tk.RIGHT)

        # 标签页
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 8))

        self._build_llm_tab()
        self._build_competitor_tab()
        self._build_email_tab()
        self._build_run_tab()

    # ── Tab 1: LLM API ──────────────────────────────────────

    def _build_llm_tab(self):
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="  LLM API  ")

        # 字段: base_url, key, model
        fields = [
            ("API Base URL:", "ANTHROPIC_BASE_URL",
             "https://api.deepseek.com/anthropic"),
            ("API Key:", "ANTHROPIC_AUTH_TOKEN", "", "*"),
            ("Model:", "ANTHROPIC_MODEL", "claude-sonnet-4-20250514"),
        ]
        self.llm_vars: dict[str, tk.StringVar] = {}
        self.llm_entries: dict[str, ttk.Entry] = {}

        frame = ttk.LabelFrame(tab, text="DeepSeek / Anthropic API 配置",
                               padding=16)
        frame.pack(fill=tk.X, **PAD)

        for label, key, default, *extra in fields:
            row = ttk.Frame(frame)
            row.pack(fill=tk.X, pady=4)
            ttk.Label(row, text=label, width=14, anchor=tk.E).pack(side=tk.LEFT, **PAD_R)
            var = tk.StringVar(value=os.environ.get(key, default))
            self.llm_vars[key] = var
            show = "*" if extra and extra[0] == "*" else None
            entry = ttk.Entry(row, textvariable=var, show=show, font=FONT)
            entry.pack(side=tk.LEFT, fill=tk.X, expand=True, **PAD_R)
            self.llm_entries[key] = entry

        # 按钮行
        btn_row = ttk.Frame(frame)
        btn_row.pack(fill=tk.X, pady=(12, 0))
        ttk.Button(btn_row, text="测试连接",
                   command=self._test_llm).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(btn_row, text="保存到 .env",
                   command=self._save_llm).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(btn_row, text="从 .env 加载",
                   command=self._load_llm).pack(side=tk.LEFT)

    def _test_llm(self):
        self.status("正在测试 LLM 连接...")
        base = self.llm_vars["ANTHROPIC_BASE_URL"].get()
        key = self.llm_vars["ANTHROPIC_AUTH_TOKEN"].get()
        model = self.llm_vars["ANTHROPIC_MODEL"].get()

        def _do():
            try:
                import requests
                resp = requests.post(
                    base.rstrip("/") + "/v1/messages",
                    headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                             "Content-Type": "application/json"},
                    json={"model": model, "max_tokens": 10,
                          "messages": [{"role": "user", "content": "ping"}]},
                    timeout=15,
                )
                if resp.status_code == 200:
                    self.after(0, lambda: messagebox.showinfo(
                        "连接成功", f"[OK] {model}\nAPI 响应正常"))
                    self.after(0, lambda: self.status("LLM 连接正常 [OK]"))
                else:
                    self.after(0, lambda: messagebox.showerror(
                        "连接失败", f"HTTP {resp.status_code}\n{resp.text[:500]}"))
                    self.after(0, lambda: self.status("LLM 连接失败"))
            except Exception as e:
                self.after(0, lambda: messagebox.showerror("连接失败", str(e)))
                self.after(0, lambda: self.status("LLM 连接失败"))

        threading.Thread(target=_do, daemon=True).start()

    def _save_llm(self):
        env_path = DATA_DIR / ".env"
        lines = []
        if env_path.exists():
            lines = env_path.read_text(encoding="utf-8").splitlines()

        updated = {}
        for key, var in self.llm_vars.items():
            updated[key] = var.get()

        new_lines = []
        seen = set()
        for line in lines:
            stripped = line.strip()
            for key in updated:
                if stripped.startswith(key + "=") or stripped.startswith("# " + key):
                    new_lines.append(f"{key}={updated[key]}")
                    seen.add(key)
                    break
            else:
                new_lines.append(line)

        for key in updated:
            if key not in seen:
                new_lines.append(f"{key}={updated[key]}")

        env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        self.status(f"已保存到 {env_path}")

    def _load_llm(self):
        env_path = DATA_DIR / ".env"
        if not env_path.exists():
            messagebox.showwarning("未找到", f"{env_path} 不存在")
            return
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                key, val = line.split("=", 1)
                if key in self.llm_vars:
                    self.llm_vars[key].set(val.strip('"').strip("'"))
        self.status("已从 .env 加载")

    # ── Tab 2: 竞品管理 ─────────────────────────────────────

    def _build_competitor_tab(self):
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="  竞品管理  ")

        # 左侧表单
        form = ttk.LabelFrame(tab, text="添加 / 编辑竞品", padding=16)
        form.pack(side=tk.LEFT, fill=tk.Y, **PAD)

        self.comp_fields = {}
        field_defs = [
            ("name", "竞品名称 *", 24),
            ("url", "主页 URL *", 24),
            ("blog_url", "博客 URL", 24),
            ("pricing_url", "定价页 URL", 24),
        ]
        for key, label, width in field_defs:
            row = ttk.Frame(form)
            row.pack(fill=tk.X, pady=3)
            ttk.Label(row, text=label, width=12, anchor=tk.E).pack(side=tk.LEFT, **PAD_R)
            var = tk.StringVar()
            self.comp_fields[key] = var
            ttk.Entry(row, textvariable=var, width=width, font=FONT).pack(side=tk.LEFT)

        # 隐藏的编辑 ID
        self.comp_edit_id = None

        btn_row = ttk.Frame(form)
        btn_row.pack(fill=tk.X, pady=(12, 0))
        ttk.Button(btn_row, text="添加", command=self._add_competitor).pack(
            side=tk.LEFT, padx=(0, 6))
        ttk.Button(btn_row, text="更新", command=self._update_competitor).pack(
            side=tk.LEFT, padx=(0, 6))
        ttk.Button(btn_row, text="删除选中", command=self._delete_competitor).pack(
            side=tk.LEFT)
        ttk.Button(btn_row, text="清空表单", command=self._clear_comp_form).pack(
            side=tk.LEFT, padx=(6, 0))

        # 右侧列表
        list_frame = ttk.LabelFrame(tab, text="已注册竞品", padding=8)
        list_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, **PAD)

        self.comp_tree = ttk.Treeview(list_frame,
                                      columns=("id", "name", "is_active"),
                                      show="headings", height=12)
        self.comp_tree.heading("id", text="ID")
        self.comp_tree.heading("name", text="名称")
        self.comp_tree.heading("is_active", text="状态")
        self.comp_tree.column("id", width=40, anchor=tk.CENTER)
        self.comp_tree.column("name", width=150)
        self.comp_tree.column("is_active", width=60, anchor=tk.CENTER)
        self.comp_tree.pack(fill=tk.BOTH, expand=True)
        self.comp_tree.bind("<<TreeviewSelect>>", self._on_comp_select)

        self._refresh_comp_list()

    def _add_competitor(self):
        name = self.comp_fields["name"].get().strip()
        url = self.comp_fields["url"].get().strip()
        if not name or not url:
            messagebox.showwarning("必填", "名称和 URL 不能为空")
            return
        conn = get_db()
        try:
            conn.execute(
                """INSERT INTO competitors (name, url, blog_url, pricing_url,
                   is_active, created_at) VALUES (?,?,?,?,1,?)""",
                (name, url,
                 self.comp_fields["blog_url"].get().strip() or None,
                 self.comp_fields["pricing_url"].get().strip() or None,
                 now_iso()),
            )
            conn.commit()
        finally:
            conn.close()
        self._refresh_comp_list()
        self._clear_comp_form()
        self.status(f"已添加竞品: {name}")

    def _update_competitor(self):
        if self.comp_edit_id is None:
            messagebox.showinfo("提示", "请先在右侧列表中选择一个竞品")
            return
        conn = get_db()
        try:
            conn.execute(
                """UPDATE competitors SET name=?, url=?, blog_url=?, pricing_url=?
                   WHERE id=?""",
                (self.comp_fields["name"].get().strip(),
                 self.comp_fields["url"].get().strip(),
                 self.comp_fields["blog_url"].get().strip() or None,
                 self.comp_fields["pricing_url"].get().strip() or None,
                 self.comp_edit_id),
            )
            conn.commit()
        finally:
            conn.close()
        self._refresh_comp_list()
        self.status(f"已更新竞品 #{self.comp_edit_id}")

    def _delete_competitor(self):
        if self.comp_edit_id is None:
            return
        if not messagebox.askyesno("确认删除", f"确定删除竞品 #{self.comp_edit_id}？"):
            return
        conn = get_db()
        try:
            conn.execute("DELETE FROM competitors WHERE id=?", (self.comp_edit_id,))
            conn.commit()
        finally:
            conn.close()
        self._refresh_comp_list()
        self._clear_comp_form()
        self.status("已删除")

    def _clear_comp_form(self):
        self.comp_edit_id = None
        for var in self.comp_fields.values():
            var.set("")

    def _refresh_comp_list(self):
        for row in self.comp_tree.get_children():
            self.comp_tree.delete(row)
        conn = get_db()
        try:
            rows = conn.execute(
                "SELECT id, name, is_active FROM competitors ORDER BY id"
            ).fetchall()
            for r in rows:
                status = "[活跃]" if r["is_active"] else "[暂停]"
                self.comp_tree.insert("", tk.END, values=(r["id"], r["name"], status))
        finally:
            conn.close()

    def _on_comp_select(self, event):
        sel = self.comp_tree.selection()
        if not sel:
            return
        item = self.comp_tree.item(sel[0])
        comp_id = item["values"][0]
        conn = get_db()
        try:
            row = conn.execute(
                "SELECT * FROM competitors WHERE id=?", (comp_id,)
            ).fetchone()
            if row:
                self.comp_edit_id = row["id"]
                self.comp_fields["name"].set(row["name"])
                self.comp_fields["url"].set(row["url"])
                self.comp_fields["blog_url"].set(row["blog_url"] or "")
                self.comp_fields["pricing_url"].set(row["pricing_url"] or "")
        finally:
            conn.close()

    # ── Tab 3: 邮箱配置 ─────────────────────────────────────

    def _build_email_tab(self):
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="  邮箱配置  ")

        frame = ttk.LabelFrame(tab, text="SMTP 邮件发送配置", padding=16)
        frame.pack(fill=tk.X, **PAD)

        self.email_vars = {}
        fields = [
            ("SMTP 服务器:", "WUKONG_SMTP_HOST", "smtp.qq.com"),
            ("SMTP 端口:", "WUKONG_SMTP_PORT", "587"),
            ("用户名:", "WUKONG_SMTP_USER", ""),
            ("密码/授权码:", "WUKONG_SMTP_PASS", ""),
            ("发件人地址:", "WUKONG_FROM_EMAIL", ""),
            ("发件人名称:", "WUKONG_FROM_NAME", "晨报助手"),
            ("收件人地址:", "WUKONG_RECIPIENT", ""),
        ]

        for label, key, default in fields:
            row = ttk.Frame(frame)
            row.pack(fill=tk.X, pady=3)
            ttk.Label(row, text=label, width=14, anchor=tk.E).pack(side=tk.LEFT, **PAD_R)
            var = tk.StringVar(value=os.environ.get(key, default))
            self.email_vars[key] = var
            show = None
            if "PASS" in key or "密码" in label:
                show = "*"
            ttk.Entry(row, textvariable=var, show=show, font=FONT).pack(
                side=tk.LEFT, fill=tk.X, expand=True, **PAD_R)

        btn_row = ttk.Frame(frame)
        btn_row.pack(fill=tk.X, pady=(12, 0))
        ttk.Button(btn_row, text="发送测试邮件",
                   command=self._test_email).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(btn_row, text="保存到 .env",
                   command=self._save_email).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(btn_row, text="从 .env 加载",
                   command=self._load_email).pack(side=tk.LEFT)

    def _test_email(self):
        self.status("正在发送测试邮件...")
        host = self.email_vars["WUKONG_SMTP_HOST"].get()
        port = int(self.email_vars["WUKONG_SMTP_PORT"].get())
        user = self.email_vars["WUKONG_SMTP_USER"].get()
        pw = self.email_vars["WUKONG_SMTP_PASS"].get()
        from_addr = self.email_vars["WUKONG_FROM_EMAIL"].get()
        to_addr = self.email_vars["WUKONG_RECIPIENT"].get()

        if not all([host, user, pw, from_addr, to_addr]):
            messagebox.showwarning("配置不完整", "请填写所有必填字段")
            return

        def _do():
            import smtplib
            from email.mime.text import MIMEText
            try:
                msg = MIMEText("这是一封来自晨报 Agent 的测试邮件。[OK]", "plain", "utf-8")
                msg["Subject"] = "【晨报】SMTP 测试邮件"
                msg["From"] = from_addr
                msg["To"] = to_addr
                with smtplib.SMTP(host, port, timeout=15) as s:
                    s.starttls()
                    s.login(user, pw)
                    s.send_message(msg)
                self.after(0, lambda: messagebox.showinfo(
                    "发送成功", f"[OK] 测试邮件已发送到 {to_addr}"))
                self.after(0, lambda: self.status("邮件发送成功 [OK]"))
            except Exception as e:
                self.after(0, lambda: messagebox.showerror("发送失败", str(e)))
                self.after(0, lambda: self.status("邮件发送失败"))

        threading.Thread(target=_do, daemon=True).start()

    def _save_email(self):
        env_path = DATA_DIR / ".env"
        lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
        updated = {key: var.get() for key, var in self.email_vars.items()}

        new_lines = []
        seen = set()
        for line in lines:
            stripped = line.strip()
            matched = False
            for key in updated:
                if stripped.startswith(key + "=") or stripped.startswith("# " + key):
                    new_lines.append(f"{key}={updated[key]}")
                    seen.add(key)
                    matched = True
                    break
            if not matched:
                new_lines.append(line)

        for key in updated:
            if key not in seen:
                new_lines.append(f"{key}={updated[key]}")

        env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        self.status(f"已保存到 {env_path}")

    def _load_email(self):
        env_path = DATA_DIR / ".env"
        if not env_path.exists():
            return
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                key, val = line.split("=", 1)
                if key in self.email_vars:
                    self.email_vars[key].set(val.strip('"').strip("'"))
        self.status("已从 .env 加载")

    # ── Tab 4: 运行 ─────────────────────────────────────────

    def _build_run_tab(self):
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="  运行  ")

        # 控制区
        ctrl = ttk.Frame(tab)
        ctrl.pack(fill=tk.X, **PAD)

        ttk.Button(ctrl, text="运行 Agent", command=self._run_agent).pack(
            side=tk.LEFT, padx=(0, 8))
        ttk.Button(ctrl, text="运行 Pipeline", command=self._run_pipeline).pack(
            side=tk.LEFT, padx=(0, 8))
        ttk.Button(ctrl, text="安装浏览器", command=self._install_browser).pack(
            side=tk.LEFT, padx=(0, 8))
        ttk.Button(ctrl, text="清空日志", command=self._clear_log).pack(side=tk.LEFT)
        self.run_status = tk.StringVar(value="等待运行...")
        ttk.Label(ctrl, textvariable=self.run_status, font=FONT_SMALL,
                  foreground="gray").pack(side=tk.RIGHT)

    def _install_browser(self):
        """安装 Playwright Chromium 浏览器（首次运行或浏览器缺失时）。"""
        self.run_status.set("正在安装 Chromium 浏览器...")
        self._log("========== 安装 Playwright Chromium ==========")

        def _do():
            import subprocess
            try:
                # 设置浏览器安装路径
                env = os.environ.copy()
                browsers_path = DATA_DIR / "ms-playwright"
                env["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers_path)

                # 使用 subprocess 调用 playwright install
                cmd = [sys.executable, "-m", "playwright", "install", "chromium"]
                self._log(f"执行: {' '.join(cmd)}")
                self._log(f"浏览器安装路径: {browsers_path}")

                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    env=env,
                )
                for line in proc.stdout:
                    self.after(0, lambda l=line: self._log(l.rstrip()))
                proc.wait()

                if proc.returncode == 0:
                    self.after(0, lambda: self.run_status.set("浏览器安装完成 [OK]"))
                    self.after(0, lambda: self._log("========== 浏览器安装完成 [OK] =========="))
                    self.after(0, lambda: messagebox.showinfo(
                        "安装完成", f"Chromium 已安装到:\n{browsers_path}"))
                else:
                    self.after(0, lambda: self.run_status.set("浏览器安装失败"))
                    self.after(0, lambda: self._log(f"========== 安装失败 (exit {proc.returncode}) =========="))
            except Exception as e:
                self.after(0, lambda: self.run_status.set("安装异常"))
                self.after(0, lambda: self._log(f"ERROR: {e}"))

        threading.Thread(target=_do, daemon=True).start()

        # 日志区
        log_frame = ttk.LabelFrame(tab, text="运行日志", padding=8)
        log_frame.pack(fill=tk.BOTH, expand=True, **PAD)

        self.log_text = scrolledtext.ScrolledText(
            log_frame, font=FONT_MONO, wrap=tk.WORD,
            bg="#1a1d27", fg="#e4e6ed", insertbackground="white",
            state=tk.DISABLED,
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)

    def _run_agent(self):
        self._run_mode("agent")

    def _run_pipeline(self):
        self._run_mode("pipeline")

    def _run_mode(self, mode: str):
        self.run_status.set(f"正在运行 {mode}...")
        self._log(f"========== {mode.upper()} 开始 ==========")

        def _do():
            try:
                if getattr(sys, "frozen", False):
                    self._run_mode_in_process(mode)
                else:
                    self._run_mode_subprocess(mode)
            except Exception as e:
                self.after(0, lambda: self.run_status.set("运行异常"))
                self.after(0, lambda: self._log(f"ERROR: {e}"))

        threading.Thread(target=_do, daemon=True).start()

    def _run_mode_subprocess(self, mode: str):
        """开发模式：通过子进程运行，捕获输出。"""
        import subprocess
        cmd = [sys.executable, "-m", "src.main"]
        if mode == "agent":
            cmd.append("--agent")
        proc = subprocess.Popen(
            cmd, cwd=str(BUNDLE_DIR),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1,
        )
        for line in proc.stdout:
            self.after(0, lambda l=line: self._log(l.rstrip()))
        proc.wait()
        status = "完成 [OK]" if proc.returncode == 0 else f"失败 (exit {proc.returncode})"
        self.after(0, lambda: self.run_status.set(status))
        self.after(0, lambda: self._log(f"========== {status} =========="))

    def _run_mode_in_process(self, mode: str):
        """frozen exe 模式：直接调用函数（无法 subprocess 自身）。"""
        import io
        from src.main import run_agent, run_pipeline
        from src.config import Config
        import logging

        # 重定向 stdout 到 GUI 日志
        old_stdout = sys.stdout
        buffer = io.StringIO()
        sys.stdout = buffer

        try:
            config = Config()
            logger = logging.getLogger("desktop_ui")

            if mode == "agent":
                run_agent(config, logger)
            else:
                run_pipeline(config, logger)

            # 输出缓冲内容到日志
            output = buffer.getvalue()
            if output:
                for line in output.splitlines():
                    self.after(0, lambda l=line: self._log(l))
            self.after(0, lambda: self.run_status.set("完成 [OK]"))
            self.after(0, lambda: self._log("========== 完成 [OK] =========="))
        except Exception as e:
            import traceback
            self.after(0, lambda: self.run_status.set("运行失败"))
            self.after(0, lambda: self._log(f"ERROR: {e}"))
            self.after(0, lambda: self._log(traceback.format_exc()))
        finally:
            sys.stdout = old_stdout

    def _log(self, text: str):
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, text + "\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _clear_log(self):
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state=tk.DISABLED)

    # ── 辅助 ─────────────────────────────────────────────────

    def status(self, msg: str):
        self.status_var.set(msg)


def launch():
    """启动桌面应用。"""
    app = App()
    app.mainloop()


if __name__ == "__main__":
    launch()
