# -*- coding: utf-8 -*-
"""把一次运行保存为可独立检查的目录。"""

from datetime import datetime
import json
import os

from ..domain import Dataset, Record, RunSnapshot
from ..engine import execute_pipeline
from .excel import write_workbook


RULESET_VERSION = "initial-c4-2026-12-22"


def _relative(root, path):
    return os.path.relpath(path, root).replace(os.sep, "/")


def _method_text(snapshot, pipeline):
    lines = [
        "# %s 拼接方法与本次证据" % snapshot.pipeline_title,
        "",
        "- 运行编号：`%s`" % snapshot.run_id,
        "- 生成时间：%s" % snapshot.created_at,
        "- 规则集版本：`%s`" % snapshot.rule_set_version,
        "- 结果行数：%d" % snapshot.result.dataset.row_count,
        "- 未纳入行数：%d" % snapshot.result.quarantine.row_count,
        "",
        "## 本次输入",
        "",
    ]
    for item in snapshot.inputs:
        lines.append("- `%s`：%s，%d 行，SHA-256 `%s`" % (
            item.key, item.filename, item.rows, item.fingerprint))
    lines.extend(("", "## 拼接步骤", ""))
    for index, step in enumerate(snapshot.result.steps, 1):
        lines.extend((
            "### %d. %s" % (index, step.title),
            "",
            "规则：%s" % step.description,
            "",
            "本步输入 %d 行，输出 %d 行；规则版本 `%s`。" % (
                step.input_rows, step.output_rows, step.version),
            "证据文件：`%s`" % step.artifact,
            "",
        ))
        if step.evidence:
            lines.append("旁证工作表：" + "、".join(
                item.title for item in step.evidence))
            lines.append("")
        if step.warnings:
            lines.append("警告：")
            for warning in step.warnings:
                lines.append("- %s" % warning)
            lines.append("")
    if snapshot.result.warnings:
        lines.extend(("## 运行警告", ""))
        for warning in snapshot.result.warnings:
            lines.append("- %s" % warning)
        lines.append("")
    lines.extend((
        "## 文件关系",
        "",
        "每个步骤工作簿的「本步结果」保存该步主结果，其余工作表保存未采用、"
        "未命中或未纳入记录。末列 `_证据_来源表/来源行` 可回查源表。最终结果"
        "另存为干净业务列，来源和未纳入记录放在其他工作表。",
        "",
    ))
    return "\n".join(lines)


def _manifest(snapshot):
    result = snapshot.result
    return {
        "schema": 1,
        "run_id": snapshot.run_id,
        "pipeline_id": snapshot.pipeline_id,
        "pipeline_title": snapshot.pipeline_title,
        "created_at": snapshot.created_at,
        "rule_set_version": snapshot.rule_set_version,
        "inputs": [
            {
                "key": item.key,
                "filename": item.filename,
                "fingerprint_sha256": item.fingerprint,
                "rows": item.rows,
                "version": item.version,
            }
            for item in snapshot.inputs
        ],
        "result": {
            "rows": result.dataset.row_count,
            "quarantine_rows": result.quarantine.row_count,
            "file": _relative(snapshot.output_dir, snapshot.result_path),
        },
        "steps": [
            {
                "id": step.step_id,
                "title": step.title,
                "description": step.description,
                "version": step.version,
                "input_rows": step.input_rows,
                "output_rows": step.output_rows,
                "warnings": step.warnings,
                "artifact": step.artifact,
                "evidence": [
                    {"key": item.key, "title": item.title,
                     "role": item.role, "rows": item.dataset.row_count}
                    for item in step.evidence
                ],
            }
            for step in result.steps
        ],
        "method_file": _relative(snapshot.output_dir, snapshot.method_path),
    }


def run_and_save(pipeline, sources, branch_results, input_refs, runs_root):
    run_id = None
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    result = execute_pipeline(pipeline, sources, branch_results)
    from ..engine import new_run_id
    run_id = new_run_id(pipeline.id)
    output_dir = os.path.abspath(os.path.join(runs_root, run_id))
    os.makedirs(output_dir)

    artifacts = []
    for index, step in enumerate(result.steps, 1):
        path = os.path.join(output_dir, "%02d_%s.xlsx" % (index, step.title))
        sheets = [("本步结果", step.dataset, True)]
        for evidence in step.evidence:
            sheets.append((evidence.title, evidence.dataset, True))
        write_workbook(path, sheets)
        artifacts.append(_relative(output_dir, path))

    for step, artifact in zip(result.steps, artifacts):
        step.artifact = artifact

    result_filename = "结果_%s.xlsx" % pipeline.result_title
    result_path = os.path.join(output_dir, result_filename)
    result_sheets = [("逾期清单" if pipeline.branch_inputs else "结果",
                      result.dataset, False)]
    if pipeline.branch_inputs:
        result_sheets.append(("未纳入", result.quarantine, True))
        # 聚合组成来自聚合步骤。
        for step in result.steps:
            if step.step_id == "overdue.aggregate":
                for evidence in step.evidence:
                    result_sheets.append((evidence.title, evidence.dataset, True))
    else:
        result_sheets.append(("来源定位", _origin_dataset(result.dataset), True))
    write_workbook(result_path, result_sheets)

    method_path = os.path.join(output_dir, "拼接方法.md")
    manifest_path = os.path.join(output_dir, "运行清单.json")
    snapshot = RunSnapshot(
        run_id=run_id,
        pipeline_id=pipeline.id,
        pipeline_title=pipeline.title,
        created_at=created_at,
        rule_set_version=RULESET_VERSION,
        inputs=list(input_refs),
        result=result,
        output_dir=output_dir,
        method_path=method_path,
        manifest_path=manifest_path,
        result_path=result_path,
    )
    method_text = _method_text(snapshot, pipeline)
    with open(method_path, "w", encoding="utf-8", newline="\n") as target:
        target.write(method_text)
    manifest = _manifest(snapshot)
    with open(manifest_path, "w", encoding="utf-8", newline="\n") as target:
        json.dump(manifest, target, ensure_ascii=False, indent=2)
        target.write("\n")
    return snapshot


def _origin_dataset(dataset):
    rows = []
    keys = ("借款合同编号", "借款凭证编号")
    for index, record in enumerate(dataset.records, 1):
        values = {"结果行号": str(index)}
        for key in keys:
            if key in dataset.columns:
                values[key] = record.get(key)
        rows.append(Record(values, record.origins))
    return Dataset(("结果行号", "借款合同编号", "借款凭证编号"), rows)
