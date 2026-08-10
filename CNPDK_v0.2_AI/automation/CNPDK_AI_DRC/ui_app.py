"""CNPDK AI DRC desktop UI (Windows/tkinter, no third-party dependency)."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


ROOT = Path(__file__).resolve().parent


class AIDRCApplication(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("CNPDK AI DRC 工程控制台 v0.9.2")
        self.geometry("1180x760")
        self.minsize(900, 620)
        self.project_dir: Path | None = None
        self.runtime_config = ROOT / "ui_runtime_config.json"
        self.session_dir = ROOT / "ui_runtime"
        self.control_dir = self.session_dir / "control"
        self.progress_file = self.session_dir / "progress.jsonl"
        self.process: subprocess.Popen[str] | None = None
        self.output_queue: queue.Queue[str] = queue.Queue()
        self.progress_position = 0
        self.paused = False
        self.latest_run: Path | None = None
        self.reset_requested = False
        self.engineer_prompt = ""
        self._build()
        self.after(150, self._poll)

    def _build(self) -> None:
        style = ttk.Style(self)
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 16, "bold"))
        style.configure("Status.TLabel", font=("Microsoft YaHei UI", 10, "bold"))
        outer = ttk.Frame(self, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="CNPDK AI辅助DRC修复控制台", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            outer,
            text="LVS硬门禁 · 固定器件保护 · 自动修复与人工交接",
        ).pack(anchor="w", pady=(2, 14))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x")
        self.input_button = ttk.Button(buttons, text="1  文件输入", command=self.select_project)
        self.debug_button = ttk.Button(buttons, text="2  系统调试", command=self.debug_system)
        self.run_button = ttk.Button(buttons, text="3  程序运行", command=self.run_repair)
        self.pause_button = ttk.Button(buttons, text="4  暂停", command=self.toggle_pause)
        self.stop_button = ttk.Button(buttons, text="5  终止运行", command=self.stop_repair)
        self.reset_button = ttk.Button(buttons, text="6  Reset重置", command=self.reset_ui)
        self.prompt_button = ttk.Button(buttons, text="提示词（可选）", command=self.show_prompt_window)
        self.help_button = ttk.Button(buttons, text="帮助", command=self.show_help_window)
        for button in (
            self.input_button, self.debug_button, self.run_button,
            self.pause_button, self.stop_button, self.reset_button,
            self.prompt_button, self.help_button,
        ):
            button.pack(side="left", padx=(0, 9), ipadx=9, ipady=5)

        project = ttk.LabelFrame(outer, text="工程输入", padding=10)
        project.pack(fill="x", pady=14)
        self.project_var = tk.StringVar(value="尚未选择工程文件夹")
        self.gds_var = tk.StringVar(value="GDS：未识别")
        self.netlist_var = tk.StringVar(value="Netlist：未识别（可选）")
        self.reference_var = tk.StringVar(value="LVS参考网表：未识别")
        self.prompt_var = tk.StringVar(value="工程师提示词：未设置（可选）")
        for variable in (self.project_var, self.gds_var, self.netlist_var, self.reference_var, self.prompt_var):
            ttk.Label(project, textvariable=variable).pack(anchor="w", pady=1)

        status = ttk.LabelFrame(outer, text="运行进度", padding=10)
        status.pack(fill="x")
        fields = ttk.Frame(status)
        fields.pack(fill="x")
        self.state_var = tk.StringVar(value="暂未运行")
        self.iteration_var = tk.StringVar(value="轮次：0 / 100")
        self.drc_var = tk.StringVar(value="DRC：--")
        self.rule_var = tk.StringVar(value="当前规则：--")
        self.lvs_var = tk.StringVar(value="LVS：--")
        self.token_var = tk.StringVar(value="Token：0（API 0次）")
        self.state_badge = tk.Label(
            fields, textvariable=self.state_var, bg="#6b7280", fg="white",
            font=("Microsoft YaHei UI", 10, "bold"), padx=12, pady=4,
        )
        self.state_badge.pack(side="left", padx=(0, 28))
        for variable in (self.iteration_var, self.drc_var, self.rule_var, self.lvs_var, self.token_var):
            ttk.Label(fields, textvariable=variable, style="Status.TLabel").pack(side="left", padx=(0, 28))
        self.progress = ttk.Progressbar(status, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=(10, 0))

        logs = ttk.LabelFrame(outer, text="系统日志", padding=8)
        logs.pack(fill="both", expand=True, pady=(14, 0))
        self.log = tk.Text(logs, wrap="word", state="disabled", font=("Consolas", 9))
        scroll = ttk.Scrollbar(logs, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

    def _append(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", f"[{datetime.now():%H:%M:%S}] {text.rstrip()}\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _set_state(self, state: str) -> None:
        colors = {
            "暂未运行": "#6b7280", "系统调试中": "#2563eb",
            "系统调试通过": "#15803d", "运行中": "#15803d",
            "等待安全暂停点": "#d97706", "已暂停": "#ca8a04",
            "正在安全终止": "#c2410c", "自动修复完成": "#15803d",
            "等待人工处理": "#ca8a04", "用户终止": "#6b7280",
            "异常结束": "#b91c1c",
        }
        self.state_var.set(state)
        self.state_badge.configure(bg=colors.get(state, "#475569"))

    def _discover(self, folder: Path) -> tuple[Path, Path | None, Path]:
        gds_files = [
            item for item in folder.glob("*.gds")
            if item.is_file()
        ]
        if len(gds_files) != 1:
            raise ValueError(f"工程文件夹必须恰好包含一个主GDS，当前找到{len(gds_files)}个。")
        reference = folder / "TOP_reference.cir"
        if not reference.is_file():
            raise ValueError("没有找到TOP_reference.cir；请先运行CNPDK网表转换工具。")
        netlist = folder / "netlist"
        return gds_files[0], (netlist if netlist.is_file() else None), reference

    def select_project(self) -> None:
        selected = filedialog.askdirectory(title="选择包含GDS、netlist和TOP_reference.cir的工程文件夹")
        if not selected:
            return
        try:
            folder = Path(selected)
            gds, netlist, reference = self._discover(folder)
            payload = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
            payload["paths"]["input_gds"] = str(gds)
            payload["paths"]["reference_netlist"] = str(reference)
            payload["paths"]["runs_directory"] = str(folder / "AIDRC_runs")
            payload["repair"]["engineer_prompt"] = self.engineer_prompt
            self.runtime_config.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            self.project_dir = folder
            self.project_var.set(f"工程文件夹：{folder}")
            self.gds_var.set(f"GDS：{gds.name}")
            self.netlist_var.set(f"Netlist：{netlist.name if netlist else '未提供（不影响已有TOP_reference.cir运行）'}")
            self.reference_var.set(f"LVS参考网表：{reference.name}")
            self._set_state("暂未运行")
            self._append(f"工程加载完成：{folder}")
        except (OSError, ValueError, json.JSONDecodeError) as error:
            messagebox.showerror("工程输入错误", str(error))

    def _launch(self, command: str) -> bool:
        if self.process and self.process.poll() is None:
            messagebox.showwarning("程序正在运行", "请先暂停或终止当前任务。")
            return False
        if not self.project_dir or not self.runtime_config.is_file():
            messagebox.showwarning("尚未输入文件", "请先选择工程文件夹。")
            return False
        self.latest_run = None
        self.session_dir.mkdir(exist_ok=True)
        self.control_dir.mkdir(exist_ok=True)
        for flag in (self.control_dir / "pause.request", self.control_dir / "stop.request"):
            if flag.exists():
                flag.unlink()
        self.progress_file.write_text("", encoding="utf-8")
        self.progress_position = 0
        environment = os.environ.copy()
        environment["CNPDK_CONTROL_DIR"] = str(self.control_dir)
        environment["CNPDK_PROGRESS_FILE"] = str(self.progress_file)
        args = [sys.executable, str(ROOT / "run.py"), command, "--config", str(self.runtime_config)]
        self.process = subprocess.Popen(
            args, cwd=ROOT, env=environment, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        threading.Thread(target=self._read_output, daemon=True).start()
        return True

    def _read_output(self) -> None:
        assert self.process and self.process.stdout
        for line in self.process.stdout:
            self.output_queue.put(line)

    def show_help_window(self) -> None:
        window = tk.Toplevel(self)
        window.title("CNPDK AI DRC 使用帮助")
        window.geometry("760x620")
        window.transient(self)
        frame = ttk.Frame(window, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="CNPDK AI辅助DRC修复系统", style="Title.TLabel").pack(anchor="w")
        help_text = tk.Text(frame, wrap="word", font=("Microsoft YaHei UI", 10), padx=10, pady=10)
        help_text.pack(fill="both", expand=True, pady=(10, 0))
        help_text.insert("1.0", """程序功能

本工具在保持LVS一致和固定器件不变的前提下，对CNPDK版图中的M1/M2/M3、Via及金属标签执行受约束的DRC辅助修复。复杂分支、PCell内部金属及无法安全自动处理的错误会转交版图设计师。

工程文件夹

必须包含一个主GDS和TOP_reference.cir；原始netlist可选。运行结果保存在工程目录下的AIDRC_runs文件夹。

推荐操作顺序

1. 文件输入：选择工程文件夹。
2. 提示词（可选）：输入本次布线偏好。
3. 系统调试：检查KLayout、规则文件、API与输入。
4. 程序运行：开始自动修复。
5. 暂停/继续：在DRC/LVS事务边界安全暂停。
6. 终止运行：保留最后一个LVS PASS版图并生成报告。
7. Reset：清空UI状态，不删除历史运行结果。

硬约束

提示词不能要求程序移动MOS、PMOS、电阻、电容、GuardRing或Contact阵列，也不能绕过DRC、LVS、连接保持和允许层限制。AI只能在已经生成并验证的候选之间进行规划选择。

报告

运行结束后报告会直接显示在程序内部，包含初始/剩余DRC、LVS、Token、自动修复类别和需要人工处理的问题。repair_report.json仍会保留，便于回归和审计。
""")
        help_text.configure(state="disabled")
        self._append("用户打开帮助窗口。")

    def show_prompt_window(self) -> None:
        window = tk.Toplevel(self)
        window.title("工程师提示词（可选）")
        window.geometry("720x470")
        window.transient(self)
        frame = ttk.Frame(window, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="布线规划提示词", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            frame,
            text="用于表达候选选择偏好，不会绕过固定器件、连接保持、DRC或LVS硬门禁。",
        ).pack(anchor="w", pady=(4, 10))
        editor = tk.Text(frame, wrap="word", height=14, font=("Microsoft YaHei UI", 10))
        editor.pack(fill="both", expand=True)
        editor.insert("1.0", self.engineer_prompt)
        ttk.Label(
            frame,
            text="示例：优先向右侧空白区移动；尽量减少VDD主干位移；同等DRC结果选择金属面积变化较小的候选。",
        ).pack(anchor="w", pady=(8, 8))
        actions = ttk.Frame(frame)
        actions.pack(fill="x")

        def save_prompt() -> None:
            value = editor.get("1.0", "end").strip()
            if len(value) > 2000:
                messagebox.showerror("提示词过长", "工程师提示词最多2000个字符。", parent=window)
                return
            self.engineer_prompt = value
            self.prompt_var.set(
                "工程师提示词：已设置（{}字符）".format(len(value))
                if value else "工程师提示词：未设置（可选）"
            )
            if self.runtime_config.is_file():
                payload = json.loads(self.runtime_config.read_text(encoding="utf-8"))
                payload["repair"]["engineer_prompt"] = value
                self.runtime_config.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            self._append("工程师提示词已保存。" if value else "工程师提示词已清空。")
            window.destroy()

        def clear_prompt() -> None:
            editor.delete("1.0", "end")

        ttk.Button(actions, text="保存", command=save_prompt).pack(side="right", padx=(8, 0))
        ttk.Button(actions, text="清空", command=clear_prompt).pack(side="right")

    def show_report_window(self, report_path: Path) -> None:
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            messagebox.showerror("报告读取失败", str(error))
            return
        window = tk.Toplevel(self)
        window.title("CNPDK AI DRC 修复与人工交接报告")
        window.geometry("1040x680")
        window.transient(self)
        outer = ttk.Frame(window, padding=14)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="修复与人工交接报告", style="Title.TLabel").pack(anchor="w")
        summary = ttk.Frame(outer)
        summary.pack(fill="x", pady=10)
        usage = report.get("api_usage", {})
        values = (
            ("运行状态", report.get("status", "--")),
            ("初始DRC", report.get("baseline_drc", "--")),
            ("剩余DRC", report.get("remaining_drc", "--")),
            ("最后安全LVS", report.get("lvs", "--")),
            ("运行轮次", report.get("iterations", "--")),
            ("Token", usage.get("total_tokens", 0)),
        )
        for title, value in values:
            card = ttk.LabelFrame(summary, text=title, padding=8)
            card.pack(side="left", fill="x", expand=True, padx=(0, 7))
            ttk.Label(card, text=str(value), style="Status.TLabel").pack()
        notebook = ttk.Notebook(outer)
        notebook.pack(fill="both", expand=True)
        auto_tab = ttk.Frame(notebook, padding=8)
        manual_tab = ttk.Frame(notebook, padding=8)
        token_tab = ttk.Frame(notebook, padding=8)
        notebook.add(auto_tab, text="自动修复")
        notebook.add(manual_tab, text="需要人工处理")
        notebook.add(token_tab, text="AI与Token")

        auto_tree = ttk.Treeview(auto_tab, columns=("category", "count"), show="headings")
        auto_tree.heading("category", text="DRC类别"); auto_tree.heading("count", text="减少数量")
        for category, count in report.get("automatically_repaired", {}).items():
            auto_tree.insert("", "end", values=(category, count))
        auto_tree.pack(fill="both", expand=True)

        columns = ("category", "count", "reason", "suggestion")
        manual_tree = ttk.Treeview(manual_tab, columns=columns, show="headings")
        for name, title, width in (
            ("category", "DRC类别", 190), ("count", "数量", 60),
            ("reason", "无法自动修复原因", 260), ("suggestion", "人工建议", 430),
        ):
            manual_tree.heading(name, text=title); manual_tree.column(name, width=width, anchor="w")
        for item in report.get("manual_required", []):
            manual_tree.insert("", "end", values=(item["category"], item["count"], item["reason"], item["suggestion"]))
        manual_tree.pack(fill="both", expand=True)

        token_text = (
            f"成功API调用：{usage.get('successful_calls', 0)}\n"
            f"失败API调用：{usage.get('failed_calls', 0)}\n"
            f"输入Token：{usage.get('prompt_tokens', 0)}\n"
            f"输出Token：{usage.get('completion_tokens', 0)}\n"
            f"推理Token：{usage.get('reasoning_tokens', 0)}\n"
            f"缓存命中：{usage.get('prompt_cache_hit_tokens', 0)}\n"
            f"缓存未命中：{usage.get('prompt_cache_miss_tokens', 0)}\n"
            f"总Token：{usage.get('total_tokens', 0)}"
        )
        ttk.Label(token_tab, text=token_text, justify="left", font=("Consolas", 11)).pack(anchor="nw")

    def debug_system(self) -> None:
        if self._launch("check"):
            self._set_state("系统调试中")
            self._append("用户点击系统调试：开始检查KLayout、Python、PDK文件、API与输入文件。")

    def run_repair(self) -> None:
        if self._launch("run"):
            self.paused = False
            self.pause_button.configure(text="4  暂停")
            self._set_state("运行中")
            self._append("用户点击程序运行：启动自动DRC修复；每个被接受状态必须通过LVS。")

    def toggle_pause(self) -> None:
        if not self.process or self.process.poll() is not None:
            return
        flag = self.control_dir / "pause.request"
        if not self.paused:
            flag.write_text("pause", encoding="utf-8")
            self.paused = True
            self.pause_button.configure(text="4  继续")
            self._set_state("等待安全暂停点")
            self._append("已请求暂停：当前DRC/LVS事务完成后暂停。")
        else:
            if flag.exists():
                flag.unlink()
            self.paused = False
            self.pause_button.configure(text="4  暂停")
            self._set_state("运行中")
            self._append("继续运行。")

    def stop_repair(self) -> None:
        if not self.process or self.process.poll() is not None:
            return
        if not messagebox.askyesno("安全终止", "将在当前安全检查点停止，并保留最后一个LVS PASS版本。继续吗？"):
            return
        (self.control_dir / "stop.request").write_text("stop", encoding="utf-8")
        pause = self.control_dir / "pause.request"
        if pause.exists():
            pause.unlink()
        self._set_state("正在安全终止")
        self._append("已请求终止，等待当前验证事务结束。")

    def reset_ui(self) -> None:
        if self.process and self.process.poll() is None:
            if not messagebox.askyesno(
                "运行中无法立即重置",
                "是否先安全终止当前任务，并在任务结束后自动Reset？",
            ):
                return
            self.reset_requested = True
            (self.control_dir / "stop.request").write_text("stop", encoding="utf-8")
            pause = self.control_dir / "pause.request"
            if pause.exists():
                pause.unlink()
            self._set_state("正在安全终止")
            self._append("已请求安全终止；结束后自动清空UI状态。")
            return
        self._perform_reset()

    def _perform_reset(self) -> None:
        self.project_dir = None
        self.latest_run = None
        self.paused = False
        self.reset_requested = False
        self.progress_position = 0
        self.pause_button.configure(text="4  暂停")
        self.project_var.set("尚未选择工程文件夹")
        self.gds_var.set("GDS：未识别")
        self.netlist_var.set("Netlist：未识别（可选）")
        self.reference_var.set("LVS参考网表：未识别")
        self.prompt_var.set("工程师提示词：未设置（可选）")
        self.engineer_prompt = ""
        self.iteration_var.set("轮次：0 / 100")
        self.drc_var.set("DRC：--")
        self.rule_var.set("当前规则：--")
        self.lvs_var.set("LVS：--")
        self.token_var.set("Token：0（API 0次）")
        self.progress["value"] = 0
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        for path in (self.runtime_config, self.progress_file):
            if path.exists():
                path.unlink()
        for flag in (self.control_dir / "pause.request", self.control_dir / "stop.request"):
            if flag.exists():
                flag.unlink()
        self._set_state("暂未运行")

    def _consume_progress(self) -> None:
        if not self.progress_file.is_file():
            return
        with self.progress_file.open("r", encoding="utf-8") as stream:
            stream.seek(self.progress_position)
            for line in stream:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                name = event.get("event")
                if name == "BASELINE_COMPLETE":
                    self.drc_var.set(f"DRC：{event.get('drc_count')}")
                    self.lvs_var.set(f"LVS：{event.get('lvs')}")
                    self.latest_run = Path(str(event.get("run_directory")))
                elif name == "ITERATION_STARTED":
                    current = int(event.get("iteration", 0)); total = int(event.get("max_iterations", 100))
                    self.iteration_var.set(f"轮次：{current} / {total}")
                    self.progress["value"] = current * 100 / max(total, 1)
                    self.rule_var.set(f"当前规则：{event.get('category', '--')}")
                    self.drc_var.set(f"DRC：{event.get('drc_count', '--')}")
                elif name == "PAUSED":
                    self._set_state("已暂停")
                elif name == "RESUMED":
                    self._set_state("运行中")
                elif name == "TOKEN_USAGE":
                    self.token_var.set(
                        "Token：{}（API {}次）".format(
                            event.get("total_tokens", 0),
                            event.get("successful_calls", 0),
                        )
                    )
                elif name == "RUN_FINISHED":
                    self.token_var.set(
                        "Token：{}（API {}次）".format(
                            event.get("total_tokens", 0),
                            event.get("successful_calls", 0),
                        )
                    )
                    final_status = str(event.get("status", ""))
                    if final_status == "PASS":
                        self._set_state("自动修复完成")
                    elif final_status == "STOPPED_BY_USER":
                        self._set_state("用户终止")
                    elif final_status.startswith("STOPPED_") or final_status == "INCOMPLETE":
                        self._set_state("等待人工处理")
                    else:
                        self._set_state("异常结束")
                    self.drc_var.set(f"DRC：{event.get('drc_count', '--')}")
                    self.latest_run = Path(str(event.get("run_directory")))
            self.progress_position = stream.tell()

    def _poll(self) -> None:
        while True:
            try:
                self._append(self.output_queue.get_nowait())
            except queue.Empty:
                break
        self._consume_progress()
        if self.process and self.process.poll() is not None:
            code = self.process.returncode
            self.process = None
            if self.reset_requested:
                self._perform_reset()
                self.after(150, self._poll)
                return
            if self.latest_run and (self.latest_run / "repair_report.json").is_file():
                report_path = self.latest_run / "repair_report.json"
                self._append(f"程序内报告已生成：{report_path}")
                self.show_report_window(report_path)
            elif code == 0:
                self._set_state("系统调试通过")
            else:
                self._set_state("异常结束")
                self._append(f"子进程异常结束，返回代码：{code}")
        self.after(150, self._poll)


if __name__ == "__main__":
    AIDRCApplication().mainloop()
