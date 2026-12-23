# -*- coding: utf-8 -*-
"""与界面、文件格式无关的流水线执行器。"""

from datetime import datetime
import uuid

from .domain import (
    Dataset, PipelineResult, StepContext, StepSnapshot, PipelineDefinition,
)


class PipelineExecutionError(ValueError):
    pass


def _quarantine_from_steps(steps):
    columns = ()
    records = []
    for step in steps:
        for table in step.evidence:
            if table.role != "quarantine":
                continue
            if not columns:
                columns = table.dataset.columns
            records.extend(table.dataset.records)
    if not columns:
        columns = ("问题编码", "来源表", "借款凭证编号", "借款合同编号",
                   "客户姓名", "客户代码", "凭证余额", "原因")
    return Dataset(columns, records, "未纳入记录")


def execute_pipeline(pipeline, sources=None, branch_results=None):
    """执行流水线并返回不含文件路径的结果。"""
    sources = dict(sources or {})
    branch_results = dict(branch_results or {})
    missing_sources = [code for code in pipeline.source_codes
                       if code not in sources]
    if missing_sources:
        raise PipelineExecutionError(
            "缺少源表：%s" % "、".join(missing_sources))
    missing_branches = [key for key in pipeline.branch_inputs
                        if key not in branch_results]
    if missing_branches:
        raise PipelineExecutionError(
            "缺少分支结果：%s" % "、".join(missing_branches))

    context = StepContext(sources=sources, branch_results=branch_results)
    current = Dataset((), [], "起点")
    snapshots = []
    all_warnings = []

    for step in pipeline.steps:
        input_rows = current.row_count
        outcome = step.func(context, current)
        if outcome is None or outcome.dataset is None:
            raise PipelineExecutionError("步骤未返回结果：%s" % step.id)
        current = outcome.dataset
        unique_warnings = []
        for warning in outcome.warnings:
            if warning and warning not in unique_warnings:
                unique_warnings.append(warning)
        all_warnings.extend(item for item in unique_warnings
                            if item not in all_warnings)
        snapshots.append(StepSnapshot(
            step_id=step.id,
            title=step.title,
            description=step.description,
            version=step.version,
            input_rows=input_rows,
            output_rows=current.row_count,
            evidence=list(outcome.evidence),
            warnings=unique_warnings,
            dataset=current,
        ))

    quarantine = _quarantine_from_steps(snapshots)
    return PipelineResult(
        pipeline_id=pipeline.id,
        dataset=current,
        quarantine=quarantine,
        steps=snapshots,
        warnings=all_warnings,
    )


def new_run_id(pipeline_id):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    return "%s_%s_%s" % (stamp, pipeline_id, uuid.uuid4().hex[:6])
