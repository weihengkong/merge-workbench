# -*- coding: utf-8 -*-
"""不依赖图形界面的上传、解锁、失效、撤销和运行状态控制。"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .adapters.excel import (
    SourceUploadError, detect_source_codes, fingerprint_file,
    portable_basename, read_source_xlsx, validate_upload_name,
)
from .domain import InputReference, RunSnapshot, UploadedSource
from .rules import (
    BRANCH_IDS, BRANCH_OVERDUE, SOURCE_MAP, pipeline,
)


MISSING = "missing"
READY = "ready"
RUNNING = "running"
DONE = "done"
STALE = "stale"
FAILED = "failed"
LOCKED = "locked"
MAX_UNDO = 50


@dataclass
class PipelineState:
    snapshot: Optional[RunSnapshot] = None
    source_versions: Dict[str, int] = field(default_factory=dict)
    branch_runs: Dict[str, str] = field(default_factory=dict)
    error: str = ""


@dataclass
class SessionCheckpoint:
    label: str
    sources: Dict[str, UploadedSource]
    states: Dict[str, PipelineState]


@dataclass
class TaskPayload:
    pipeline_id: str
    sources: Dict[str, object]
    branch_results: Dict[str, object]
    input_refs: List[InputReference]
    source_versions: Dict[str, int]
    branch_runs: Dict[str, str]


@dataclass
class BatchUploadTask:
    paths: List[str]
    checkpoint: SessionCheckpoint


@dataclass
class BatchAttempt:
    path: str
    filename: str
    code: str = ""
    dataset: object = None
    fingerprint: str = ""
    warnings: List[str] = field(default_factory=list)
    error: str = ""


@dataclass
class BatchOutcome:
    path: str
    filename: str
    code: str = ""
    status: str = ""
    message: str = ""
    superseded_by: str = ""
    rows: int = 0


class WorkbenchController:
    def __init__(self, registry=None):
        self.registry = registry or dict(
            (item.id, item) for item in (
                pipeline(BRANCH_IDS[0]), pipeline(BRANCH_IDS[1]),
                pipeline(BRANCH_IDS[2]), pipeline(BRANCH_IDS[3]),
                pipeline(BRANCH_OVERDUE)))
        self.sources = {}
        self.states = dict((key, PipelineState()) for key in self.registry)
        self.active_pipeline = ""
        self.active_operation = ""
        self._version_counters = {}
        self._undo_stack = []

    @property
    def is_busy(self):
        return bool(self.active_operation)

    def _clone_states(self, states=None):
        source = self.states if states is None else states
        return dict(
            (key, PipelineState(
                snapshot=state.snapshot,
                source_versions=dict(state.source_versions),
                branch_runs=dict(state.branch_runs),
                error=state.error,
            ))
            for key, state in source.items()
        )

    def _capture(self, label):
        return SessionCheckpoint(
            label=label,
            sources=dict(self.sources),
            states=self._clone_states(),
        )

    def _push_checkpoint(self, checkpoint):
        self._undo_stack.append(checkpoint)
        if len(self._undo_stack) > MAX_UNDO:
            self._undo_stack = self._undo_stack[-MAX_UNDO:]

    def can_undo(self):
        return not self.is_busy and bool(self._undo_stack)

    def undo_count(self):
        if self.is_busy:
            return 0
        return len(self._undo_stack)

    def undo(self):
        if self.is_busy:
            raise ValueError("当前任务正在运行，不能撤销")
        if not self._undo_stack:
            return ""
        checkpoint = self._undo_stack.pop()
        self.sources = dict(checkpoint.sources)
        self.states = self._clone_states(checkpoint.states)
        self.active_pipeline = ""
        return checkpoint.label

    def _next_version(self, code):
        version = self._version_counters.get(code, 0) + 1
        self._version_counters[code] = version
        return version

    def source_versions(self):
        return dict((code, source.version)
                    for code, source in self.sources.items())

    def _build_source(self, code, path, version, dataset, fingerprint,
                      warnings):
        return UploadedSource(
            spec=SOURCE_MAP[code],
            path=path,
            filename=portable_basename(path),
            fingerprint=fingerprint,
            dataset=dataset,
            version=version,
            warnings=list(warnings),
        )

    def upload(self, code, path):
        if self.is_busy:
            raise SourceUploadError("当前有任务正在运行，请完成后再替换源表")
        if code not in SOURCE_MAP:
            raise SourceUploadError("未知表代码：%s" % code)
        validate_upload_name(code, path)
        dataset, warnings = read_source_xlsx(path, code)
        fingerprint = fingerprint_file(path)
        checkpoint = self._capture("上传 %s" % code)
        source = self._build_source(
            code, path, self._next_version(code), dataset, fingerprint,
            warnings)
        self._push_checkpoint(checkpoint)
        self.sources[code] = source
        return source

    def begin_batch_upload(self, paths):
        if self.is_busy:
            raise SourceUploadError("当前有任务正在运行，请完成后再批量上传")
        paths = list(paths)
        if not paths:
            raise SourceUploadError("没有选择文件")
        checkpoint = self._capture("批量上传 %d 张源表" % len(paths))
        self.active_operation = "batch_upload"
        return BatchUploadTask(paths=paths, checkpoint=checkpoint)

    def prepare_upload_batch(self, paths):
        """只读取和校验，不修改会话；可在后台线程执行。"""
        known_codes = tuple(SOURCE_MAP.keys())
        attempts = []
        for path in paths:
            filename = portable_basename(path)
            attempt = BatchAttempt(path=path, filename=filename)
            codes = detect_source_codes(filename, known_codes)
            if not codes:
                attempt.error = "文件名未包含八张源表中的任何表代码"
                attempts.append(attempt)
                continue
            if len(codes) > 1:
                attempt.error = "文件名同时包含多个表代码：%s" % "、".join(codes)
                attempts.append(attempt)
                continue
            attempt.code = codes[0]
            try:
                validate_upload_name(attempt.code, path)
                dataset, warnings = read_source_xlsx(path, attempt.code)
                attempt.dataset = dataset
                attempt.warnings = list(warnings)
                attempt.fingerprint = fingerprint_file(path)
            except Exception as exc:
                attempt.error = str(exc)
            attempts.append(attempt)
        return attempts

    def abort_batch_upload(self, message=""):
        if self.active_operation == "batch_upload":
            self.active_operation = ""

    def complete_batch_upload(self, task, attempts):
        if self.active_operation != "batch_upload":
            return []
        final_indexes = {}
        for index, attempt in enumerate(attempts):
            if not attempt.error and attempt.dataset is not None:
                final_indexes[attempt.code] = index

        outcomes = [None] * len(attempts)
        committed = 0
        for index, attempt in enumerate(attempts):
            if attempt.error or attempt.dataset is None:
                outcomes[index] = BatchOutcome(
                    path=attempt.path, filename=attempt.filename,
                    code=attempt.code, status="skipped",
                    message=attempt.error or "文件未通过校验")
                continue
            final_index = final_indexes[attempt.code]
            if index != final_index:
                winner = attempts[final_index]
                outcomes[index] = BatchOutcome(
                    path=attempt.path, filename=attempt.filename,
                    code=attempt.code, status="superseded",
                    message="同批中被靠后的文件替代",
                    superseded_by=winner.filename,
                    rows=attempt.dataset.row_count)
                continue
            existed = attempt.code in self.sources
            source = self._build_source(
                attempt.code, attempt.path,
                self._next_version(attempt.code),
                attempt.dataset, attempt.fingerprint, attempt.warnings)
            self.sources[attempt.code] = source
            committed += 1
            outcomes[index] = BatchOutcome(
                path=attempt.path, filename=attempt.filename,
                code=attempt.code,
                status="replaced" if existed else "accepted",
                message=("已替代原源表" if existed else "上传成功"),
                rows=source.dataset.row_count)

        if committed:
            self._push_checkpoint(task.checkpoint)
        self.active_operation = ""
        return outcomes

    def cancel_source(self, code):
        if self.is_busy:
            raise SourceUploadError("当前有任务正在运行，不能取消源表")
        if code not in self.sources:
            return False
        checkpoint = self._capture("取消 %s" % code)
        del self.sources[code]
        self._push_checkpoint(checkpoint)
        return True

    def _source_ready(self, definition):
        return all(code in self.sources for code in definition.source_codes)

    def _branch_is_current(self, branch_id):
        state = self.states[branch_id]
        if state.snapshot is None:
            return False
        definition = self.registry[branch_id]
        return all(self.sources.get(code) is not None and
                   self.sources[code].version == state.source_versions.get(code)
                   for code in definition.source_codes)

    def state(self, pipeline_id):
        if self.active_pipeline == pipeline_id:
            return RUNNING
        definition = self.registry[pipeline_id]
        state = self.states[pipeline_id]
        if definition.branch_inputs:
            branches_current = all(self._branch_is_current(key)
                                   for key in definition.branch_inputs)
            links_current = bool(state.snapshot) and all(
                self.states[key].snapshot is not None and
                state.branch_runs.get(key) == self.states[key].snapshot.run_id
                for key in definition.branch_inputs)
            if state.snapshot is not None:
                return DONE if branches_current and links_current else STALE
            if branches_current:
                return FAILED if state.error else READY
            return LOCKED
        if state.snapshot is not None:
            return DONE if self._branch_is_current(pipeline_id) else STALE
        if not self._source_ready(definition):
            return MISSING
        return FAILED if state.error else READY

    def can_run(self, pipeline_id):
        return (not self.is_busy and
                self.state(pipeline_id) in (READY, STALE, FAILED))

    def begin(self, pipeline_id):
        if not self.can_run(pipeline_id):
            raise ValueError("流水线当前不可运行：%s" % pipeline_id)
        definition = self.registry[pipeline_id]
        source_versions = {}
        branch_runs = {}
        inputs = []
        source_tables = {}
        branch_results = {}
        if definition.branch_inputs:
            for key in definition.branch_inputs:
                branch_state = self.states[key]
                branch_runs[key] = branch_state.snapshot.run_id
                branch_results[key] = branch_state.snapshot.result
                inputs.append(InputReference(
                    key=key,
                    filename=self.registry[key].title + "结果",
                    fingerprint=branch_state.snapshot.run_id,
                    rows=branch_state.snapshot.result.dataset.row_count,
                    version=0,
                ))
        else:
            for code in definition.source_codes:
                source = self.sources[code]
                source_versions[code] = source.version
                source_tables[code] = source.dataset
                inputs.append(InputReference(
                    key=code,
                    filename=source.filename,
                    fingerprint=source.fingerprint,
                    rows=source.dataset.row_count,
                    version=source.version,
                ))
        checkpoint = self._capture("运行 %s" % definition.title)
        payload = TaskPayload(
            pipeline_id=pipeline_id,
            sources=source_tables,
            branch_results=branch_results,
            input_refs=inputs,
            source_versions=source_versions,
            branch_runs=branch_runs,
        )
        self._push_checkpoint(checkpoint)
        self.active_pipeline = pipeline_id
        self.active_operation = pipeline_id
        return payload

    def complete(self, payload, snapshot):
        if self.active_pipeline != payload.pipeline_id:
            return
        state = self.states[payload.pipeline_id]
        state.snapshot = snapshot
        state.source_versions = dict(payload.source_versions)
        state.branch_runs = dict(payload.branch_runs)
        state.error = ""
        self.active_pipeline = ""
        self.active_operation = ""

    def fail(self, pipeline_id, message):
        if self.active_pipeline != pipeline_id:
            return
        state = self.states[pipeline_id]
        state.snapshot = None
        state.error = message or "运行失败"
        self.active_pipeline = ""
        self.active_operation = ""

    def card_state_for_source(self, code):
        if code not in self.sources:
            return MISSING
        return DONE

    def source_dependents(self, code):
        return [definition.id for definition in self.registry.values()
                if code in definition.source_codes]
