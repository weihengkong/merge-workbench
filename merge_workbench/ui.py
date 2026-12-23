# -*- coding: utf-8 -*-
"""tkinter 拓扑界面。界面只调度控制器并展示运行快照。"""

import os
import subprocess
import sys
import threading

try:
    import queue
except ImportError:  # pragma: no cover
    import Queue as queue

import tkinter as tk
from tkinter import filedialog, messagebox

import ttkbootstrap as ttk

from .adapters.evidence import run_and_save
from .controller import (
    DONE, FAILED, LOCKED, MISSING, READY, RUNNING, STALE,
    WorkbenchController,
)
from .rules import (
    BRANCH_CHARGEDOFF, BRANCH_LEGAL, BRANCH_OVERDUE, BRANCH_PERSONAL,
    BRANCH_SECURITIZED, SOURCE_SPECS,
)


STATE_TEXT = {
    MISSING: "未上传",
    READY: "可运行",
    RUNNING: "处理中…",
    DONE: "已生成",
    STALE: "源表已变化，需重跑",
    FAILED: "失败，可重试",
    LOCKED: "等待四张分支表",
}
STATE_COLOR = {
    MISSING: "#455a64",
    READY: "#147d64",
    RUNNING: "#b7791f",
    DONE: "#1f6f43",
    STALE: "#b45309",
    FAILED: "#a61b1b",
    LOCKED: "#4b5563",
}


def open_with_default(path):
    if sys.platform.startswith("win"):
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def compute_ui_scale(root):
    """按 Tk 对点字号的缩放比例换算画布坐标比例，保证两端布局一致。"""
    try:
        scaling = float(root.tk.call("tk", "scaling"))
    except (tk.TclError, ValueError):
        scaling = 96.0 / 72.0
    scale = scaling / (96.0 / 72.0)
    return max(1.0, min(scale, 2.0))


class MergeWorkbenchView:
    branch_positions = (
        (BRANCH_PERSONAL, 92),
        (BRANCH_LEGAL, 218),
        (BRANCH_SECURITIZED, 344),
        (BRANCH_CHARGEDOFF, 470),
    )

    def __init__(self, root, controller, runs_root):
        self.root = root
        self.controller = controller
        self.runs_root = runs_root
        self.scale = compute_ui_scale(root)
        self.offset_x = 0.0
        self.messages = queue.Queue()
        self.current_snapshot = None
        self.targets = []
        self._build()
        self.root.bind_all("<Control-z>", self._undo_shortcut)
        self.root.bind_all("<Command-z>", self._undo_shortcut)
        self.redraw()
        self.root.after(100, self._poll)

    def _build(self):
        top = ttk.Frame(self.root, padding=(12, 8))
        top.pack(fill="x")
        ttk.Label(top, text="拼表验证工作台",
                  font=("Microsoft YaHei UI", 16, "bold")).pack(side="left")
        self.undo_button = ttk.Button(
            top, text="撤销", command=self._undo, state="disabled")
        self.undo_button.pack(side="right")
        self.batch_button = ttk.Button(
            top, text="一键上传多个源表", command=self._choose_batch)
        self.batch_button.pack(side="right", padx=(0, 8))
        ttk.Label(
            top,
            text="点击源表上传，点“取消”移出；只有四张当前分支表才能生成逾期清单",
            bootstyle="secondary",
        ).pack(side="left", padx=18)

        panes = ttk.Panedwindow(self.root, orient="vertical")
        panes.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        topology = ttk.Frame(panes)
        evidence = ttk.Frame(panes, padding=8)
        panes.add(topology, weight=3)
        panes.add(evidence, weight=2)

        self.canvas = tk.Canvas(
            topology, height=int(round(460 * self.scale)), bg="#eef3f8",
            highlightthickness=0)
        topology.rowconfigure(0, weight=1)
        topology.columnconfigure(0, weight=1)
        hscroll = ttk.Scrollbar(
            topology, orient="horizontal", command=self.canvas.xview)
        vscroll = ttk.Scrollbar(
            topology, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=hscroll.set,
                              yscrollcommand=vscroll.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        vscroll.grid(row=0, column=1, sticky="ns")
        hscroll.grid(row=1, column=0, sticky="ew")
        self.canvas.configure(scrollregion=(
            0, 0, int(round(1080 * self.scale)), int(round(600 * self.scale))))
        self.canvas.bind("<Configure>", self._on_canvas_resize)
        self.canvas.bind("<MouseWheel>", self._scroll_canvas)
        self.canvas.bind("<Button-4>",
                         lambda event: self.canvas.yview_scroll(-3, "units"))
        self.canvas.bind("<Button-5>",
                         lambda event: self.canvas.yview_scroll(3, "units"))

        bar = ttk.Frame(evidence)
        bar.pack(fill="x", pady=(0, 6))
        self.summary = ttk.Label(bar, text="尚未选择证据")
        self.summary.pack(side="left")
        ttk.Button(bar, text="打开本步表格",
                   command=self._open_selected).pack(side="right", padx=(6, 0))
        ttk.Button(bar, text="打开产物目录",
                   command=self._open_folder).pack(side="right")

        body = ttk.Frame(evidence)
        body.pack(fill="both", expand=True)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)

        list_frame = ttk.Frame(body)
        list_frame.grid(row=0, column=0, sticky="ns")
        self.target_list = tk.Listbox(
            list_frame, width=40, height=8, activestyle="none",
            bg="#f8fafc", fg="#17202a", selectbackground="#245a81",
            selectforeground="white", exportselection=False)
        list_scroll = ttk.Scrollbar(
            list_frame, orient="vertical", command=self.target_list.yview)
        self.target_list.configure(yscrollcommand=list_scroll.set)
        self.target_list.pack(side="left", fill="both", expand=True)
        list_scroll.pack(side="right", fill="y")
        self.target_list.bind("<<ListboxSelect>>", self._show_target)
        self.target_list.bind("<Double-Button-1>", lambda event: self._open_selected())

        detail_frame = ttk.Frame(body)
        detail_frame.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        detail_frame.rowconfigure(0, weight=1)
        detail_frame.columnconfigure(0, weight=1)
        self.detail = tk.Text(
            detail_frame, wrap="word", height=8, bg="#f8fafc", fg="#17202a",
            relief="flat", padx=10, pady=8)
        detail_scroll = ttk.Scrollbar(
            detail_frame, orient="vertical", command=self.detail.yview)
        self.detail.configure(yscrollcommand=detail_scroll.set)
        self.detail.grid(row=0, column=0, sticky="nsew")
        detail_scroll.grid(row=0, column=1, sticky="ns")

    def _sx(self, value):
        return self.offset_x + value * self.scale

    def _sy(self, value):
        return value * self.scale

    def _on_canvas_resize(self, event):
        if event.width != getattr(self, "_last_canvas_width", 0):
            self._last_canvas_width = event.width
            self.redraw()

    def _scroll_canvas(self, event):
        delta = event.delta
        if abs(delta) >= 120:
            units = -int(delta / 120)
        else:
            units = -1 if delta > 0 else 1
        self.canvas.yview_scroll(units, "units")
        return "break"

    def redraw(self):
        canvas = self.canvas
        self._update_actions()
        canvas.delete("all")
        content_width = 1080 * self.scale
        canvas_width = canvas.winfo_width()
        if canvas_width <= 1:
            canvas_width = content_width
        self.offset_x = max(0.0, (canvas_width - content_width) / 2.0)
        canvas.create_rectangle(
            self._sx(20), self._sy(22), self._sx(286), self._sy(570),
            outline="#c5d1dc", dash=(4, 3))
        canvas.create_text(
            self._sx(30), self._sy(10), anchor="w", text="八张源表",
            fill="#334155", font=("Microsoft YaHei UI", 10, "bold"))
        canvas.create_rectangle(
            self._sx(358), self._sy(22), self._sx(650), self._sy(570),
            outline="#c5d1dc", dash=(4, 3))
        canvas.create_text(
            self._sx(368), self._sy(10), anchor="w", text="四个独立分支",
            fill="#334155", font=("Microsoft YaHei UI", 10, "bold"))

        source_centers = {}
        for index, spec in enumerate(SOURCE_SPECS):
            y = 48 + index * 65
            source_centers[spec.code] = (self._sx(296), self._sy(y + 27))
        branch_centers = {}
        for branch_id, y in self.branch_positions:
            branch_centers[branch_id] = (self._sx(680), self._sy(y + 28))
            definition = self.controller.registry[branch_id]
            for code in definition.source_codes:
                start = source_centers[code]
                end = (self._sx(680 - 140), branch_centers[branch_id][1])
                canvas.create_line(start[0], start[1], end[0], end[1],
                                   fill="#93a6b8", width=2, smooth=True)

        overdue_y = 270
        canvas.create_line(
            self._sx(680), self._sy(overdue_y + 28),
            self._sx(792), self._sy(overdue_y + 28),
            fill="#93a6b8", width=3, arrow="last")
        for branch_id, y in self.branch_positions:
            canvas.create_line(
                self._sx(680), self._sy(y + 28),
                self._sx(700), self._sy(overdue_y + 28),
                fill="#c0ccd8", width=1, smooth=True)

        for index, spec in enumerate(SOURCE_SPECS):
            y = 48 + index * 65
            state = self.controller.card_state_for_source(spec.code)
            source = self.controller.sources.get(spec.code)
            label = spec.code + "  " + spec.name
            status = STATE_TEXT[state]
            if source:
                status += " · %d 行 · v%d" % (source.dataset.row_count,
                                               source.version)
            self._draw_card(
                "source:" + spec.code, 28, y, 246, 54,
                label, status, STATE_COLOR[state], 11,
                reserve_right=52 if source else 0)
            if source:
                left = self._sx(28 + 246 - 48)
                top = self._sy(y + 35)
                cancel_box = canvas.create_rectangle(
                    left, top, left + 40 * self.scale,
                    top + 15 * self.scale,
                    fill="#173b56", outline="#dbeafe", width=1)
                cancel_text = canvas.create_text(
                    left + 20 * self.scale, top + 8 * self.scale,
                    text="取消", fill="white",
                    font=("Microsoft YaHei UI", 8))
                for item in (cancel_box, cancel_text):
                    canvas.tag_bind(
                        item, "<Button-1>",
                        lambda event, key=spec.code:
                        self._click_cancel_source(key))

        for branch_id, y in self.branch_positions:
            state = self.controller.state(branch_id)
            snapshot = self.controller.states[branch_id].snapshot
            status = STATE_TEXT[state]
            if snapshot and state == DONE:
                status += " · %d 行 / 未纳入 %d" % (
                    snapshot.result.dataset.row_count,
                    snapshot.result.quarantine.row_count)
            self._draw_card(
                "pipeline:" + branch_id, 395, y, 250, 56,
                self.controller.registry[branch_id].title, status,
                STATE_COLOR[state], 12)

        overdue_state = self.controller.state(BRANCH_OVERDUE)
        overdue_snapshot = self.controller.states[BRANCH_OVERDUE].snapshot
        overdue_status = STATE_TEXT[overdue_state]
        if overdue_snapshot and overdue_state == DONE:
            overdue_status += " · %d 个合同" % (
                overdue_snapshot.result.dataset.row_count)
        self._draw_card(
            "pipeline:" + BRANCH_OVERDUE, 792, overdue_y, 235, 56,
            "逾期清单", overdue_status, STATE_COLOR[overdue_state], 12)

        canvas.create_text(
            self._sx(792), self._sy(348), anchor="nw",
            width=235 * self.scale, fill="#475569",
            text="解锁条件：四张分支表均已基于当前源表成功生成。\n"
                 "替换任一源表后，受影响分支及本清单会立即标记为过期。")
        bounds = canvas.bbox("all")
        if bounds:
            canvas.configure(scrollregion=(
                0, 0,
                max(int(round(1080 * self.scale)),
                    bounds[2] + int(round(24 * self.scale))),
                max(int(round(600 * self.scale)),
                    bounds[3] + int(round(24 * self.scale)))))

    def _draw_card(self, tag, x, y, width, height, title, subtitle, color,
                   title_size, reserve_right=0):
        left = self._sx(x)
        top = self._sy(y)
        card_width = width * self.scale
        card_height = height * self.scale
        pad = 12 * self.scale
        text_width = card_width - 2 * pad - reserve_right * self.scale
        rectangle = self.canvas.create_rectangle(
            left, top, left + card_width, top + card_height,
            fill=color, outline=color)
        title_item = self.canvas.create_text(
            left + pad, top + 17 * self.scale, anchor="w", text=title,
            fill="white",
            font=("Microsoft YaHei UI", title_size, "bold"),
            width=text_width)
        subtitle_item = self.canvas.create_text(
            left + pad, top + 39 * self.scale, anchor="w", text=subtitle,
            fill="#e8f1f8",
            font=("Microsoft YaHei UI", 9),
            width=text_width)
        for item in (rectangle, title_item, subtitle_item):
            self.canvas.tag_bind(
                item, "<Button-1>",
                lambda event, value=tag: self._click_card(value))

    def _update_actions(self):
        if not hasattr(self, "undo_button"):
            return
        self.batch_button.configure(
            state="disabled" if self.controller.is_busy else "normal")
        if self.controller.can_undo():
            self.undo_button.configure(
                state="normal",
                text="撤销 (%d)" % self.controller.undo_count())
        else:
            self.undo_button.configure(state="disabled", text="撤销")

    def _click_card(self, tag):
        if self.controller.is_busy:
            messagebox.showinfo("正在处理", "当前已有任务在运行，请稍候。")
            return
        kind, key = tag.split(":", 1)
        if kind == "source":
            self._choose_source(key)
            return
        state = self.controller.state(key)
        if state in (READY, STALE, FAILED):
            self._start_pipeline(key)
        elif state == LOCKED:
            messagebox.showinfo("尚未解锁", "请先生成当前最新的四张分支表。")
        elif state == DONE:
            self.show_snapshot(self.controller.states[key].snapshot)

    def _click_cancel_source(self, code):
        if self.controller.is_busy:
            messagebox.showinfo("正在处理", "当前有任务在运行，请稍候。")
            return
        try:
            changed = self.controller.cancel_source(code)
        except Exception as exc:
            messagebox.showerror("无法取消", str(exc))
            return
        if not changed:
            return
        self.current_snapshot = None
        self.target_list.delete(0, "end")
        self.targets = []
        self.summary.configure(text="已取消源表 %s" % code)
        self._set_detail(
            "源表 %s 已从当前会话移出，可以重新上传或使用“一键上传”。\n\n"
            "依赖它的历史结果不会被删除，但会显示为已过期；点击顶部“撤销”"
            "可以恢复源表和之前仍有效的状态。" % code)
        self.redraw()

    def _choose_source(self, code):
        path = filedialog.askopenfilename(
            title="选择 %s 源表" % code,
            filetypes=(("Excel 工作簿", "*.xlsx"), ("所有文件", "*.*")))
        if not path:
            return
        try:
            source = self.controller.upload(code, path)
        except Exception as exc:
            messagebox.showerror("上传失败", str(exc))
            return
        self.redraw()
        self._show_source(source)

    def _choose_batch(self):
        if self.controller.is_busy:
            messagebox.showinfo("正在处理", "当前有任务在运行，请稍候。")
            return
        paths = filedialog.askopenfilenames(
            title="一次选择多个源表（同表多选时靠后的文件生效）",
            filetypes=(("Excel 工作簿", "*.xlsx"), ("所有文件", "*.*")))
        if not paths:
            return
        try:
            task = self.controller.begin_batch_upload(list(paths))
        except Exception as exc:
            messagebox.showerror("无法上传", str(exc))
            return
        self.redraw()
        self.summary.configure(
            text="正在后台校验 %d 个文件…" % len(task.paths))
        self._set_detail("正在逐个读取工作簿并按文件名匹配源表。完成后会列出"
                         "采用、替代、同批被替代和跳过的文件。")

        def worker():
            try:
                attempts = self.controller.prepare_upload_batch(task.paths)
                self.messages.put(("batch_ok", task, attempts))
            except Exception as exc:
                self.messages.put(("batch_err", task, exc))

        threading.Thread(target=worker, daemon=True).start()

    def _show_batch_result(self, outcomes):
        accepted = [item for item in outcomes if item.status == "accepted"]
        replaced = [item for item in outcomes if item.status == "replaced"]
        superseded = [item for item in outcomes if item.status == "superseded"]
        skipped = [item for item in outcomes if item.status == "skipped"]
        self.summary.configure(text="批量上传完成：采用 %d，替代 %d，跳过 %d" % (
            len(accepted) + len(replaced), len(replaced), len(skipped)))
        lines = []
        for item in outcomes:
            if item.status == "accepted":
                lines.append("采用 %s ← %s（%d 行）" % (
                    item.code, item.filename, item.rows))
            elif item.status == "replaced":
                lines.append("替代 %s ← %s（%d 行，原源表已失效）" % (
                    item.code, item.filename, item.rows))
            elif item.status == "superseded":
                lines.append("同批未采用 %s：由 %s 替代" % (
                    item.filename, item.superseded_by))
            else:
                lines.append("跳过 %s：%s" % (item.filename, item.message))
        if replaced:
            lines.append("")
            lines.append("被新文件替代的原源表可通过顶部“撤销”一次恢复。")
        if superseded or skipped:
            lines.append("")
            lines.append("未采用或跳过的文件没有改变对应卡片。")
        self._set_detail("\n".join(lines) or "没有可处理的文件。")
        self.current_snapshot = None
        self.target_list.delete(0, "end")
        self.targets = []

    def _undo(self):
        if self.controller.is_busy:
            messagebox.showinfo("正在处理", "当前有任务在运行，请稍候。")
            return
        try:
            label = self.controller.undo()
        except Exception as exc:
            messagebox.showerror("无法撤销", str(exc))
            return
        if not label:
            return
        self.current_snapshot = None
        self.target_list.delete(0, "end")
        self.targets = []
        self.summary.configure(text="已撤销：%s" % label)
        self._set_detail(
            "已恢复上一次操作之前的源表、卡片和结果关联。\n\n"
            "拼表已经生成的文件没有删除，仍可在产物目录中查看。")
        self.redraw()

    def _undo_shortcut(self, event=None):
        if not self.controller.is_busy:
            self._undo()
        return "break"

    def _show_source(self, source):
        self.current_snapshot = None
        self.target_list.delete(0, "end")
        self.target_list.insert("end", "源表 " + source.spec.code)
        self.target_list.selection_set(0)
        self.targets = [source.path]
        self.summary.configure(text="%s · %d 行 · v%d" % (
            source.filename, source.dataset.row_count, source.version))
        content = "%s\n\n%s\n\nSHA-256：%s\n\n字段：%s" % (
            source.spec.name, source.spec.description, source.fingerprint,
            "、".join(source.dataset.columns))
        if source.warnings:
            content += "\n\n警告：\n" + "\n".join(source.warnings)
        self._set_detail(content)

    def _start_pipeline(self, pipeline_id):
        try:
            payload = self.controller.begin(pipeline_id)
        except Exception as exc:
            messagebox.showerror("无法运行", str(exc))
            return
        self.redraw()
        self.summary.configure(
            text="%s 正在后台处理并写出每一步证据…" %
                 self.controller.registry[pipeline_id].title)
        self._set_detail("计算在后台线程执行。完成后这里会列出方法、每步数量、"
                         "旁证工作表和可打开的文件。")

        def worker():
            try:
                snapshot = run_and_save(
                    self.controller.registry[pipeline_id],
                    payload.sources, payload.branch_results,
                    payload.input_refs, self.runs_root)
                self.messages.put(("ok", payload, snapshot))
            except Exception as exc:
                self.messages.put(("err", payload, exc))

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self):
        try:
            while True:
                kind, payload, value = self.messages.get_nowait()
                if kind == "batch_ok":
                    outcomes = self.controller.complete_batch_upload(payload, value)
                    self.redraw()
                    self._show_batch_result(outcomes)
                elif kind == "batch_err":
                    self.controller.abort_batch_upload(str(value))
                    self.redraw()
                    self.summary.configure(text="批量上传失败")
                    self._set_detail("批量上传失败：%s" % value)
                    messagebox.showerror("批量上传失败", str(value))
                elif kind == "ok":
                    self.controller.complete(payload, value)
                    self.show_snapshot(value)
                else:
                    self.controller.fail(payload.pipeline_id, value)
                    self.summary.configure(text="运行失败")
                    self._set_detail("运行失败：%s" % value)
                    messagebox.showerror("拼表失败", str(value))
                if kind in ("ok", "err"):
                    self.redraw()
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def show_snapshot(self, snapshot):
        self.current_snapshot = snapshot
        self.target_list.delete(0, "end")
        self.targets = []
        self.target_list.insert("end", "最终结果 · %d 行" %
                                snapshot.result.dataset.row_count)
        self.targets.append(("summary", snapshot.result_path))
        self.target_list.insert("end", "拼接方法说明")
        self.targets.append(("summary", snapshot.method_path))
        for index, step in enumerate(snapshot.result.steps, 1):
            self.target_list.insert(
                "end", "%d. %s · %d → %d 行" % (
                    index, step.title, step.input_rows, step.output_rows))
            self.targets.append((
                "step", os.path.join(snapshot.output_dir, step.artifact)))
        self.target_list.selection_set(0)
        self.summary.configure(text="%s · %s · 未纳入 %d" % (
            snapshot.pipeline_title, snapshot.created_at,
            snapshot.result.quarantine.row_count))
        self._show_target()

    def _show_target(self, event=None):
        selection = self.target_list.curselection()
        if not selection or not self.current_snapshot:
            if not selection:
                return
            snapshot = None
        else:
            snapshot = self.current_snapshot
        if snapshot is None:
            return
        index = selection[0]
        if index == 0:
            text = (
                "这是最终可比较的业务结果，保存在：\n%s\n\n"
                "结果 %d 行，未纳入 %d 行。\n\n"
                "运行编号：%s\n规则集版本：%s"
            ) % (
                os.path.basename(snapshot.result_path),
                snapshot.result.dataset.row_count,
                snapshot.result.quarantine.row_count,
                snapshot.run_id, snapshot.rule_set_version)
        elif index == 1:
            text = (
                "拼接方法文件由本次实际步骤、参数、数量和警告生成：\n%s\n\n"
                "选择此项后点击「打开本步表格」，可用文本编辑器查看。"
            ) % os.path.basename(snapshot.method_path)
        else:
            style = snapshot.result.steps[index - 2]
            text = "%s\n\n%s\n\n规则版本：%s\n输入 %d 行 → 输出 %d 行\n文件：%s" % (
                style.title, style.description, style.version,
                style.input_rows, style.output_rows,
                os.path.basename(style.artifact))
            if style.evidence:
                text += "\n\n旁证工作表：\n" + "\n".join(
                    "- %s（%d 行）" % (table.title, table.dataset.row_count)
                    for table in style.evidence)
            if style.warnings:
                text += "\n\n警告：\n" + "\n".join(
                    "- " + warning for warning in style.warnings)
        self._set_detail(text)

    def _set_detail(self, value):
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", value)

    def _open_selected(self):
        selection = self.target_list.curselection()
        if not selection:
            return
        index = selection[0]
        path = self.targets[index]
        if isinstance(path, tuple):
            path = path[1]
        if path and os.path.exists(path):
            open_with_default(path)
        else:
            messagebox.showwarning("文件不存在", "找不到证据文件：%s" % path)

    def _open_folder(self):
        self._ensure_runs_root()
        open_with_default(self.runs_root)

    def _ensure_runs_root(self):
        if not os.path.isdir(self.runs_root):
            os.makedirs(self.runs_root)


def run_app(base_dir):
    runs_root = os.path.join(base_dir, "runs")
    root = ttk.Window(themename="flatly",
                      title="拼表验证工作台")
    scale = compute_ui_scale(root)
    screen_width = root.winfo_screenwidth()
    screen_height = root.winfo_screenheight()
    width = min(int(round(1320 * scale)), max(760, screen_width - 80))
    height = min(int(round(900 * scale)), max(560, screen_height - 130))
    left = max(0, (screen_width - width) // 2)
    top = max(20, (screen_height - height) // 2)
    root.geometry("%dx%d+%d+%d" % (width, height, left, top))
    root.minsize(int(round(760 * scale)), int(round(560 * scale)))
    MergeWorkbenchView(root, WorkbenchController(), runs_root)
    root.mainloop()
