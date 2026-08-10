from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


ROOT = Path(__file__).resolve().parent


class LayoutUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("CNPDK AI自动布局布线控制台 v0.5.5")
        self.geometry("1180x760")
        self.project = None
        self.runtime_config = ROOT / "ui_layout_config.json"
        self.runtime = ROOT / "ui_runtime"
        self.control = self.runtime / "control"
        self.progress_file = self.runtime / "progress.jsonl"
        self.process = None
        self.queue = queue.Queue()
        self.progress_pos = 0
        self.latest_run = None
        self.prompt = ""
        self.paused = False
        self.ai_planning_started_at = None
        self.ai_strategy_current = 0
        self.ai_strategy_title = ""
        self.ai_token_total = 0
        self._build()
        self.reset(startup=True)
        self.after(150, self._poll)

    def _build(self):
        style = ttk.Style(self)
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 16, "bold"))
        style.configure("Status.TLabel", font=("Microsoft YaHei UI", 10, "bold"))
        root = ttk.Frame(self, padding=16); root.pack(fill="both", expand=True)
        ttk.Label(root, text="CNPDK AI辅助自动布局布线控制台", style="Title.TLabel").pack(anchor="w")
        ttk.Label(root, text="网表驱动 · AI Floorplan · PCell放置DRC硬门禁 · LVS硬门禁 · 候选评分").pack(anchor="w", pady=(2, 12))
        buttons = ttk.Frame(root); buttons.pack(fill="x")
        specs = [
            ("1  文件输入", self.select_project), ("2  系统调试", self.debug),
            ("3  程序运行", self.run), ("4  暂停", self.pause),
            ("5  终止运行", self.stop), ("6  Reset重置", self.reset),
            ("Floorplan提示词", self.prompt_window), ("帮助", self.help_window),
        ]
        self.buttons = []
        for text, command in specs:
            button = ttk.Button(buttons, text=text, command=command)
            button.pack(side="left", padx=(0, 8), ipadx=7, ipady=4)
            self.buttons.append(button)
        self.pause_button = self.buttons[3]

        project = ttk.LabelFrame(root, text="工程输入", padding=10); project.pack(fill="x", pady=12)
        self.project_var = tk.StringVar(value="工程文件夹：未选择")
        self.net_var = tk.StringVar(value="生成网表 netlist：未识别")
        self.lvs_var_input = tk.StringVar(value="LVS参考网表 TOP_reference.cir：未识别")
        self.prompt_var = tk.StringVar(value="Floorplan提示词：未设置（可选）")
        for var in (self.project_var, self.net_var, self.lvs_var_input, self.prompt_var):
            ttk.Label(project, textvariable=var).pack(anchor="w")

        status = ttk.LabelFrame(root, text="运行进度", padding=10); status.pack(fill="x")
        row = ttk.Frame(status); row.pack(fill="x")
        self.state_var = tk.StringVar(value="暂未运行")
        self.badge = tk.Label(row, textvariable=self.state_var, bg="#6b7280", fg="white", padx=12, pady=4, font=("Microsoft YaHei UI", 10, "bold"))
        self.badge.pack(side="left", padx=(0, 24))
        self.plan_var = tk.StringVar(value="候选：0 / 10")
        self.phase_var = tk.StringVar(value="阶段：--")
        self.drc_var = tk.StringVar(value="放置DRC：--  最终DRC：--")
        self.lvs_var = tk.StringVar(value="LVS：--")
        self.token_var = tk.StringVar(value="Token：0")
        for var in (self.plan_var, self.phase_var, self.drc_var, self.lvs_var, self.token_var):
            ttk.Label(row, textvariable=var, style="Status.TLabel").pack(side="left", padx=(0, 24))
        self.bar = ttk.Progressbar(status, maximum=100); self.bar.pack(fill="x", pady=(10, 0))

        logs = ttk.LabelFrame(root, text="系统日志", padding=8); logs.pack(fill="both", expand=True, pady=(12, 0))
        self.log = tk.Text(logs, state="disabled", wrap="word", font=("Consolas", 9)); self.log.pack(fill="both", expand=True)

    def _state(self, value):
        colors = {"暂未运行":"#6b7280","调试中":"#2563eb","运行中":"#15803d","已暂停":"#ca8a04","正在终止":"#c2410c","完成并可转交DRC修复":"#15803d","无合格版图":"#b91c1c","GDS生成失败":"#b91c1c","异常结束":"#b91c1c"}
        self.state_var.set(value); self.badge.configure(bg=colors.get(value, "#475569"))

    def _log(self, value):
        self.log.configure(state="normal"); self.log.insert("end", "[{}] {}\n".format(datetime.now().strftime("%H:%M:%S"), value.rstrip())); self.log.see("end"); self.log.configure(state="disabled")

    def select_project(self):
        selected = filedialog.askdirectory(title="选择包含netlist与TOP_reference.cir的工程文件夹")
        if not selected: return
        folder = Path(selected)
        files = {item.name.lower(): item for item in folder.iterdir() if item.is_file()}
        source = files.get("netlist")
        reference = files.get("top_reference.cir")
        if source is None or reference is None:
            messagebox.showerror("输入错误", "文件夹必须同时包含netlist和TOP_reference.cir；GDS将由程序自动生成。")
            return
        data = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        data["paths"]["source_netlist"] = str(source); data["paths"]["lvs_reference"] = str(reference)
        data["paths"]["output_directory"] = str(folder / "AI_layout_runs")
        data["layout"]["engineer_prompt"] = self.prompt
        self.runtime_config.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        self.project = folder; self.project_var.set("工程文件夹：" + str(folder)); self.net_var.set("生成网表：" + source.name); self.lvs_var_input.set("LVS参考网表：" + reference.name)
        self._log("工程加载完成：" + str(folder))

    def _launch(self, command):
        if self.process and self.process.poll() is None: return False
        if not self.project: messagebox.showwarning("未输入工程", "请先选择工程文件夹。"); return False
        self.runtime.mkdir(exist_ok=True); self.control.mkdir(exist_ok=True)
        for flag in (self.control/"pause.request", self.control/"stop.request"):
            if flag.exists(): flag.unlink()
        self.progress_file.write_text("", encoding="utf-8"); self.progress_pos = 0; self.latest_run = None
        env = os.environ.copy(); env["CNPDK_CONTROL_DIR"] = str(self.control); env["CNPDK_PROGRESS_FILE"] = str(self.progress_file)
        self.process = subprocess.Popen([sys.executable, str(ROOT/"run.py"), command, "--config", str(self.runtime_config)], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        threading.Thread(target=self._reader, daemon=True).start(); return True

    def _reader(self):
        for line in self.process.stdout: self.queue.put(line)

    def debug(self):
        if self._launch("check"): self._state("调试中"); self._log("用户启动系统调试。")

    def run(self):
        if self._launch("run"): self._state("运行中"); self._log("启动AI Floorplan、放置DRC、布线、LVS与评分。")

    def pause(self):
        if not self.process or self.process.poll() is not None: return
        flag = self.control/"pause.request"
        if not self.paused:
            flag.write_text("pause",encoding="utf-8"); self.paused=True; self.pause_button.configure(text="4  继续"); self._log("请求在候选之间安全暂停。")
        else:
            if flag.exists(): flag.unlink()
            self.paused=False; self.pause_button.configure(text="4  暂停"); self._state("运行中"); self._log("继续运行。")

    def stop(self):
        if self.process and self.process.poll() is None:
            (self.control/"stop.request").write_text("stop",encoding="utf-8"); self._state("正在终止"); self._log("请求安全终止。")

    def reset(self, startup=False):
        if self.process and self.process.poll() is None:
            if not startup: messagebox.showwarning("无法重置", "请先终止正在运行的任务。")
            return
        for path in (self.runtime_config, self.progress_file, self.control/"pause.request", self.control/"stop.request"):
            try:
                if path.exists(): path.unlink()
            except OSError:
                pass
        self.project=None; self.prompt=""; self.latest_run=None; self.progress_pos=0; self.paused=False; self.pause_button.configure(text="4  暂停"); self.ai_planning_started_at=None; self.ai_strategy_current=0; self.ai_strategy_title=""; self.ai_token_total=0; self.bar.stop(); self.bar.configure(mode="determinate"); self.project_var.set("工程文件夹：未选择"); self.net_var.set("生成网表 netlist：未识别"); self.lvs_var_input.set("LVS参考网表 TOP_reference.cir：未识别"); self.prompt_var.set("Floorplan提示词：未设置（可选）"); self.plan_var.set("候选：0 / 10"); self.phase_var.set("阶段：--"); self.drc_var.set("放置DRC：--  最终DRC：--"); self.lvs_var.set("LVS：--"); self.token_var.set("Token：0"); self.bar["value"]=0; self.log.configure(state="normal"); self.log.delete("1.0","end"); self.log.configure(state="disabled"); self._state("暂未运行")

    def prompt_window(self):
        win=tk.Toplevel(self); win.title("Floorplan提示词（可选）"); win.geometry("700x430"); frame=ttk.Frame(win,padding=14); frame.pack(fill="both",expand=True)
        ttk.Label(frame,text="描述器件顺序、匹配关系、外围走线空间和敏感网络偏好。提示词不能绕过DRC/LVS硬门禁。",wraplength=650).pack(anchor="w")
        edit=tk.Text(frame,wrap="word"); edit.pack(fill="both",expand=True,pady=10); edit.insert("1.0",self.prompt)
        def save():
            self.prompt=edit.get("1.0","end").strip()[:2000]; self.prompt_var.set("Floorplan提示词：已设置（{}字符）".format(len(self.prompt)) if self.prompt else "Floorplan提示词：未设置（可选)")
            if self.runtime_config.is_file():
                data=json.loads(self.runtime_config.read_text(encoding="utf-8")); data["layout"]["engineer_prompt"]=self.prompt; self.runtime_config.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
            self._log("Floorplan提示词已保存。"); win.destroy()
        ttk.Button(frame,text="保存",command=save).pack(anchor="e")

    def help_window(self):
        win=tk.Toplevel(self); win.title("CNPDK AI Layout帮助"); win.geometry("760x580"); text=tk.Text(win,wrap="word",font=("Microsoft YaHei UI",10),padx=14,pady=14); text.pack(fill="both",expand=True)
        text.insert("1.0","""本工具从工程文件夹中的netlist解析NMOS、PMOS、电阻和MIM电容，调用CNPDK PCell生成十个Floorplan候选，并自动创建GDS，不需要准备空白GDS。TOP_reference.cir仅作为最终LVS参考网表。v0.5.3采用五组配对策略：面积利用率、连通性与线长、可布通率与拥塞、模拟关系与电源、签核裕量。每组各生成一个确定性本地基线和一个AI变体；五个AI目标分别进行一次串行调用并关闭Thinking，每次只返回一个紧凑JSON。单组失败最多重试一次，仍失败只回退该组。每个候选先检查纯器件放置DRC，再进行M2横向/M3纵向外围布线和MOS端口全覆盖Via阵列生成，最后执行完整DRC与LVS。

LVS失败时，系统会从失败候选中选出最多三个结构最合理的版本，诊断短路、断路或器件不匹配，并为每个候选最多生成三张全新的修复GDS。初始GDS不占用修复次数，单条金属的多步几何计算也不单独计数。

硬门禁：放置DRC必须为0，关键Via/Contact错误必须为0，最终LVS必须PASS。硬门禁失败候选直接淘汰并显示“—”，不参与评分。合格候选按最终普通DRC、面积利用率、线长、绕行率、Via2数量、拐角/分支复杂度和长宽比进行本轮候选归一化评分；无差异或变化过小的指标自动退出并重分权重。得分范围0到100，保留四位小数。最高质量版图输出到final/AI_generated_layout.gds，再交给CNPDK AI DRC Repair处理局部错误。

第一版仅支持一个平坦SUBCKT及CNPDK_NMOS、CNPDK_PMOS、CNPDK_RPPOLY、CNPDK_MIMCAP。复杂模拟匹配关系请通过Floorplan提示词说明。"""); text.configure(state="disabled")

    def report_window(self,path):
        data=json.loads(path.read_text(encoding="utf-8")); win=tk.Toplevel(self); win.title("AI自动布局布线评分报告"); win.geometry("1260x820"); frame=ttk.Frame(win,padding=14); frame.pack(fill="both",expand=True)
        ttk.Label(frame,text="候选Floorplan评分与交接报告",font=("Microsoft YaHei UI",16,"bold")).pack(anchor="w")
        tree=ttk.Treeview(frame,columns=("plan","revision","place","drc","lvs","area","util","wire","detour","vias","score","status"),show="headings")
        for key,title,width in (("plan","中文策略",180),("revision","版本",65),("place","放置DRC",70),("drc","最终DRC",70),("lvs","LVS",55),("area","面积um²",80),("util","利用率",65),("wire","线长um",75),("detour","绕行率",65),("vias","Via2数量",65),("score","得分/100",90),("status","状态",125)):
            tree.heading(key,text=title); tree.column(key,width=width,anchor="center")
        status_names={"ELIGIBLE":"合格候选","REJECTED_HARD_GATE":"硬门禁淘汰","GENERATION_FAILED":"GDS生成失败","VERIFICATION_FAILED":"验证失败"}
        for item in data.get("candidates",[]):
            original_plan=item.get("original_plan",item.get("plan",{}))
            base_name=original_plan.get("display_name",original_plan.get("name","候选"))
            revisions=[item.get("initial_result",item)]+list(item.get("repair_attempts",[]))
            selected_revision=item.get("selected_revision","initial")
            for revision in revisions:
                revision_id=revision.get("revision","initial")
                if revision_id == "initial":
                    plan_name=base_name
                    revision_text="V0 初始版"
                else:
                    strategy=revision.get("plan",{}).get("repair_strategy","整版重布")
                    plan_name="↳ "+strategy
                    revision_text="V"+str(int(revision_id.split("_")[-1]))
                utilization=revision.get("utilization_ratio")
                utilization_text="--" if utilization is None else "{:.1f}%".format(100*utilization)
                status_text=status_names.get(revision.get("status","--"),revision.get("status","--"))
                if item.get("status") == "ELIGIBLE" and revision_id == selected_revision:
                    status_text += "（采用）"
                score_value=revision.get("score")
                score_text="—" if score_value is None else "{:.4f}".format(float(score_value))
                area=revision.get("area_um2")
                area_text="--" if area is None else "{:.2f}".format(float(area))
                wire=revision.get("routing_length_um")
                wire_text="--" if wire is None else "{:.2f}".format(float(wire))
                detour=revision.get("detour_ratio")
                detour_text="--" if detour is None else "{:.3f}".format(float(detour))
                tree.insert("","end",values=(plan_name,revision_text,revision.get("placement_drc","--"),revision.get("final_drc","--"),revision.get("lvs","--"),area_text,utilization_text,wire_text,detour_text,revision.get("via2_count","--"),score_text,status_text))
        tree.pack(fill="both",expand=True,pady=10)
        comparisons=data.get("strategy_pair_comparisons",[])
        if comparisons:
            ttk.Label(frame,text="AI相对同目标本地基线的差值（负DRC/面积/线长通常更优）",font=("Microsoft YaHei UI",10,"bold")).pack(anchor="w")
            pair_tree=ttk.Treeview(frame,columns=("family","source","lvs","score","drc","area","util","wire"),show="headings",height=5)
            for key,title,width in (("family","策略组",170),("source","AI来源",85),("lvs","LVS 本地/AI",100),("score","得分差",75),("drc","DRC差",65),("area","面积差um²",90),("util","利用率差pct",95),("wire","线长差um",85)):
                pair_tree.heading(key,text=title); pair_tree.column(key,width=width,anchor="center")
            for row in comparisons:
                delta=row.get("delta_ai_minus_local",{})
                fmt=lambda value: "—" if value is None else "{:+.4f}".format(float(value))
                pair_tree.insert("","end",values=(row.get("strategy_family"),row.get("ai_source"),"{}/{}".format(row.get("local_lvs","--"),row.get("ai_lvs","--")),fmt(delta.get("score")),fmt(delta.get("final_drc")),fmt(delta.get("area_um2")),fmt(delta.get("utilization_percentage_points")),fmt(delta.get("routing_length_um"))))
            pair_tree.pack(fill="x",pady=(0,8))
        winner=data.get("winner")
        generated=any(item.get("status") != "GENERATION_FAILED" for item in data.get("candidates",[]))
        if winner:
            message="胜出方案：{}；采用版本={}；得分={:.4f}/100；最终DRC={}；利用率={:.1f}%；线长={:.2f}µm；绕行率={:.3f}；版图已输出并可转交DRC修复器。".format(winner["plan"].get("display_name",winner["plan"]["name"]),winner.get("selected_revision","initial"),float(winner.get("score",0.0)),winner["final_drc"],100*winner.get("utilization_ratio",0.0),float(winner.get("routing_length_um",0.0)),float(winner.get("detour_ratio",1.0)))
        elif not generated:
            message="所有候选均在GDS生成阶段失败，请查看generation.log中的真实异常；尚未执行DRC/LVS。"
        else:
            message="候选GDS已经生成，但没有方案通过放置DRC、连接Via DRC与LVS硬门禁。"
        ttk.Label(frame,text=message,style="Status.TLabel").pack(anchor="w")

    def _events(self):
        if not self.progress_file.is_file(): return
        with self.progress_file.open("r",encoding="utf-8") as stream:
            stream.seek(self.progress_pos)
            for line in stream:
                try: event=json.loads(line)
                except: continue
                name=event.get("event")
                if name=="PLANNING_STARTED":
                    self.latest_run=Path(event["run_directory"]); self.ai_planning_started_at=time.monotonic(); self.ai_strategy_current=0; self.ai_strategy_title="准备中"; self.ai_token_total=0; self.plan_var.set("候选：0 / {}".format(event.get("expected_candidates",10))); self.phase_var.set("阶段：准备5次独立AI规划（0秒）"); self.bar.stop(); self.bar.configure(mode="determinate"); self.bar["value"]=0; self._log("AI Floorplan规划开始：5种目标分别独立调用，Thinking关闭。")
                elif name=="AI_STRATEGY_STARTED":
                    self.ai_strategy_current=int(event.get("current",0)); self.ai_strategy_title=event.get("strategy","--"); self.bar["value"]=100*(self.ai_strategy_current-1)/5; self._log("AI策略 {}/5 开始：{}。".format(self.ai_strategy_current,self.ai_strategy_title))
                elif name=="AI_STRATEGY_RETRY":
                    self._log("AI策略 {}/5 首次失败，正在精简重试：{}。".format(event.get("current","--"),event.get("strategy","--")))
                elif name=="AI_STRATEGY_COMPLETE":
                    tokens=int(event.get("total_tokens",0)); self.ai_token_total+=tokens; self.token_var.set("Token：{}".format(self.ai_token_total)); self.bar["value"]=100*int(event.get("current",0))/5; self._log("AI策略 {}/5 完成：{}；状态={}；尝试{}次；Token={}。".format(event.get("current","--"),event.get("strategy","--"),event.get("status","--"),event.get("attempts",0),tokens))
                elif name=="PLANNING_COMPLETE":
                    self.latest_run=Path(event["run_directory"]); self.ai_planning_started_at=None; self.bar.stop(); self.bar.configure(mode="determinate"); self.bar["value"]=0; self.token_var.set("Token：{}".format(event.get("total_tokens",0)))
                    planning_status=event.get("planning_status","UNKNOWN"); valid=int(event.get("valid_ai_plans",0)); fallback=int(event.get("fallback_plans",5)); elapsed=float(event.get("planning_seconds",0.0))
                    if planning_status=="SUCCESS": self.phase_var.set("阶段：AI规划成功 5/5（{:.1f}秒）".format(elapsed)); self._log("AI规划成功：5个AI策略全部有效，Token={}。".format(event.get("total_tokens",0)))
                    elif planning_status=="PARTIAL_FALLBACK": self.phase_var.set("阶段：AI部分成功 {}/5（{:.1f}秒）".format(valid,elapsed)); self._log("AI规划部分成功：有效{}组，回退{}组；原因：{}".format(valid,fallback,event.get("ai_error_message","--")))
                    else: self.phase_var.set("阶段：AI调用失败，已回退（{:.1f}秒）".format(elapsed)); self._log("AI调用失败：阶段={}；原因={}；已使用本地回退。".format(event.get("ai_error_stage","UNKNOWN"),event.get("ai_error_message","未记录")))
                elif name=="PLAN_STARTED": self.plan_var.set("候选：{} / {}".format(event["current"],event["total"])); self.phase_var.set("阶段：生成 {}".format(event["plan"])); self.bar["value"]=100*(event["current"]-1)/event["total"]
                elif name=="PLAN_COMPLETE": self.drc_var.set("放置DRC：{}  最终DRC：{}".format(event.get("placement_drc","--"),event.get("final_drc","--"))); self.lvs_var.set("LVS：{}".format(event.get("lvs","--")))
                elif name=="LVS_REPAIR_STARTED": self.phase_var.set("阶段：LVS修复{}（{}）".format(event.get("attempt","--"),event.get("classification","--"))); self._log("开始整版LVS修复：{}".format(event.get("plan","--")))
                elif name=="LVS_REPAIR_COMPLETE": self.drc_var.set("修复后DRC：{}".format(event.get("final_drc","--"))); self.lvs_var.set("LVS：{}".format(event.get("lvs","--"))); self._log("LVS修复{}结束：{}".format(event.get("attempt","--"),event.get("status","--")))
                elif name=="PAUSED": self._state("已暂停")
                elif name=="RUN_FINISHED":
                    self.latest_run=Path(event["run_directory"])
                    self.bar["value"]=100
                    self._state("完成并可转交DRC修复" if event["status"]=="PASS_TO_DRC_REPAIR" else ("GDS生成失败" if event["status"]=="GENERATION_FAILED" else "无合格版图"))
            self.progress_pos=stream.tell()

    def _poll(self):
        while True:
            try:self._log(self.queue.get_nowait())
            except queue.Empty:break
        self._events()
        if self.ai_planning_started_at is not None:
            elapsed=int(time.monotonic()-self.ai_planning_started_at)
            self.phase_var.set("阶段：AI策略 {}/5 {}（累计{}秒）".format(self.ai_strategy_current,self.ai_strategy_title,elapsed))
        if self.process and self.process.poll() is not None:
            code=self.process.returncode; self.process=None; self.ai_planning_started_at=None; self.bar.stop(); self.bar.configure(mode="determinate")
            if self.latest_run and (self.latest_run/"layout_report.json").is_file(): self.report_window(self.latest_run/"layout_report.json")
            elif code==0:self._state("暂未运行"); self._log("系统调试通过。")
            else:self._state("异常结束")
        self.after(150,self._poll)


if __name__ == "__main__":
    LayoutUI().mainloop()
