# -*- coding: utf-8 -*-
"""xlsx 读取、上传校验和证据工作簿写出。"""

from datetime import date, datetime
import hashlib
import os
import re

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from ..domain import Dataset, Record


class SourceUploadError(ValueError):
    pass


def portable_basename(path):
    """同时识别 Windows 反斜杠和 POSIX 斜杠，便于跨平台校验与测试。"""
    return re.split(r"[\\/]", str(path))[-1]


def detect_source_codes(filename, known_codes):
    upper = portable_basename(filename).upper()
    return [code for code in known_codes if code.upper() in upper]


def display_cell(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        if value.hour == 0 and value.minute == 0 and value.second == 0:
            return value.strftime("%Y-%m-%d")
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    if re.match(r"^-?\d+\.0$", text):
        return text[:-2]
    return text


def fingerprint_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        while True:
            block = source.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def validate_upload_name(code, path):
    filename = portable_basename(path)
    if not filename.lower().endswith(".xlsx") or filename.startswith("~$"):
        raise SourceUploadError("只能上传非临时的 .xlsx 文件：%s" % filename)
    if code.upper() not in filename.upper():
        raise SourceUploadError(
            "文件名必须包含表代码 %s（不区分大小写）：%s" % (code, filename))
    if not os.path.isfile(path):
        raise SourceUploadError("文件不存在：%s" % path)


def read_source_xlsx(path, source_code):
    """读取首表；返回 (Dataset, warnings)。"""
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise SourceUploadError("无法读取 Excel：%s" % exc)
    try:
        if not workbook.sheetnames:
            raise SourceUploadError("工作簿没有工作表")
        sheet = workbook.active
        if hasattr(sheet, "reset_dimensions"):
            sheet.reset_dimensions()
        iterator = sheet.iter_rows(values_only=True)
        header_row = None
        for raw_header in iterator:
            if raw_header and any(display_cell(cell) for cell in raw_header):
                header_row = list(raw_header)
                break
        if not header_row:
            raise SourceUploadError("首表没有有效表头")
        headers = []
        seen = set()
        for index, cell in enumerate(header_row, 1):
            name = display_cell(cell) or "未命名列_%d" % index
            if name in seen:
                raise SourceUploadError("表头存在重复列名：%s" % name)
            seen.add(name)
            headers.append(name)

        records = []
        warnings = []
        for row_number, cells in enumerate(iterator, 2):
            if cells is None or all(display_cell(cell) == "" for cell in cells):
                continue
            values = {}
            for column, value in zip(headers, cells):
                values[column] = display_cell(value)
            origins = ()
            if row_number > 0:
                from ..domain import Origin
                origins = (Origin(source_code, row_number),)
            records.append(Record(values, origins))
        if not records:
            raise SourceUploadError("首表只有表头，没有可核对的数据行")
        dataset = Dataset(headers, records, portable_basename(path))
        return dataset, warnings
    finally:
        workbook.close()


def _safe_sheet_name(value, used):
    name = re.sub(r"[:\\/?*\[\]]", "_", value).strip("'") or "数据"
    name = name[:31]
    base = name
    counter = 2
    while name in used:
        suffix = "_%d" % counter
        name = base[:31 - len(suffix)] + suffix
        counter += 1
    used.add(name)
    return name


def _safe_text(value):
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return value
    return ILLEGAL_CHARACTERS_RE.sub("", str(value))


def _append_dataset(sheet, dataset, include_origins):
    headers = list(dataset.columns)
    if include_origins:
        headers.extend(("_证据_来源表", "_证据_来源行", "_证据_来源说明"))
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="245A81")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for row_index, record in enumerate(dataset.records, 2):
        values = [_safe_text(record.values.get(column, ""))
                  for column in dataset.columns]
        if include_origins:
            values.extend((
                _safe_text(" | ".join(sorted(set(x.source for x in record.origins)))),
                _safe_text(" | ".join(str(x.row_number) for x in record.origins
                                      if x.row_number)),
                _safe_text(" | ".join(x.note for x in record.origins if x.note)),
            ))
        sheet.append(values)
        for column_index in range(1, len(values) + 1):
            cell = sheet.cell(row=row_index, column=column_index)
            if isinstance(cell.value, str):
                cell.data_type = "s"
    sheet.freeze_panes = "A2"
    if sheet.max_column:
        sheet.auto_filter.ref = sheet.dimensions
    for index, header in enumerate(headers, 1):
        width = max(10, min(32, len(str(header)) * 2 + 4))
        sheet.column_dimensions[get_column_letter(index)].width = width


def write_workbook(path, sheets):
    """sheets: list[(sheet_name, Dataset, include_origins)]。"""
    workbook = Workbook()
    workbook.remove(workbook.active)
    used = set()
    for title, dataset, include_origins in sheets:
        sheet = workbook.create_sheet(_safe_sheet_name(title, used))
        _append_dataset(sheet, dataset, include_origins)
    workbook.save(path)
    workbook.close()
