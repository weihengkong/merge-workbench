# -*- coding: utf-8 -*-
"""工作台核心数据契约。

本模块只使用 Python 标准库。规则、执行引擎和验证界面共享这里的对象，
但不依赖 Excel、tkinter 或主项目。
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class SourceSpec:
    code: str
    name: str
    description: str


@dataclass(frozen=True)
class Origin:
    source: str
    row_number: int
    note: str = ""


@dataclass
class Record:
    values: Dict[str, Any]
    origins: Tuple[Origin, ...] = ()

    def get(self, name, default=""):
        value = self.values.get(name, default)
        return default if value is None else value

    def copy(self, values=None, origins=None):
        return Record(dict(self.values if values is None else values),
                      tuple(self.origins if origins is None else origins))


@dataclass
class Dataset:
    columns: Sequence[str]
    records: List[Record] = field(default_factory=list)
    title: str = ""

    def __post_init__(self):
        self.columns = tuple(self.columns)

    @property
    def row_count(self):
        return len(self.records)


@dataclass
class EvidenceTable:
    key: str
    title: str
    dataset: Dataset
    role: str = "evidence"


@dataclass
class StepOutcome:
    dataset: Dataset
    evidence: List[EvidenceTable] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class StepDefinition:
    id: str
    title: str
    description: str
    version: str
    func: Callable


@dataclass(frozen=True)
class PipelineDefinition:
    id: str
    title: str
    description: str
    source_codes: Tuple[str, ...]
    branch_inputs: Tuple[str, ...]
    steps: Tuple[StepDefinition, ...]
    result_title: str


@dataclass
class StepContext:
    sources: Dict[str, Dataset]
    branch_results: Dict[str, "PipelineResult"]


@dataclass
class StepSnapshot:
    step_id: str
    title: str
    description: str
    version: str
    input_rows: int
    output_rows: int
    evidence: List[EvidenceTable]
    warnings: List[str]
    dataset: Dataset = None
    artifact: str = ""


@dataclass
class PipelineResult:
    pipeline_id: str
    dataset: Dataset
    quarantine: Dataset
    steps: List[StepSnapshot]
    warnings: List[str]


@dataclass
class InputReference:
    key: str
    filename: str
    fingerprint: str
    rows: int
    version: int = 0


@dataclass
class RunSnapshot:
    run_id: str
    pipeline_id: str
    pipeline_title: str
    created_at: str
    rule_set_version: str
    inputs: List[InputReference]
    result: PipelineResult
    output_dir: str
    method_path: str
    manifest_path: str
    result_path: str


@dataclass
class UploadedSource:
    spec: SourceSpec
    path: str
    filename: str
    fingerprint: str
    dataset: Dataset
    version: int
    warnings: List[str] = field(default_factory=list)
