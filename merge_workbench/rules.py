# -*- coding: utf-8 -*-
"""工作台的业务规则目录。

这些规则不导入主项目代码，也不读写文件。以后验证通过的规则包可以整体
移动到正式拼表项目中，再由项目自己的 Excel/数据库适配器调用。
"""

from collections import OrderedDict
from datetime import datetime
import re

from .domain import (
    Dataset, EvidenceTable, Origin, PipelineDefinition, Record,
    SourceSpec, StepDefinition, StepOutcome,
)


ONBOOK = "表内逾期"
CHARGEDOFF = "已核销"
SECURITIZED = "证券化"
LEGAL = "法人普惠"
PERSONAL = "个人"
ONBOOK_NATURE = "自营常规贷款"

SOURCE_SPECS = (
    SourceSpec("YXQ007", "法人借款凭证查询", "表内法人基准，只有逾期天数 > 0 才纳入"),
    SourceSpec("HKQ001", "个贷应还未还明细", "个人侧按合同做存在性核对，不据此删除记录"),
    SourceSpec("BLQ003", "信贷资产金额变动", "为已核销基准按凭证取最新变动行补录"),
    SourceSpec("BLQ028", "证券化现金清收监测", "为证券化基准按凭证取最新清收行补录"),
    SourceSpec("HKQ003", "个人逾期查询", "表内个人基准，并给证券化个人侧补录字段"),
    SourceSpec("BLQ001", "已核销呆账查询", "已核销基准"),
    SourceSpec("HKQ006", "法人逾期借款凭证", "只给证券化法人侧补录，也可解释法人边界差异"),
    SourceSpec("BLQ038", "证券化收益权转让台账", "证券化基准"),
)

BRANCH_PERSONAL = "branch_onbook_personal"
BRANCH_LEGAL = "branch_onbook_legal"
BRANCH_SECURITIZED = "branch_securitized"
BRANCH_CHARGEDOFF = "branch_chargedoff"
BRANCH_OVERDUE = "overdue_list"
BRANCH_IDS = (BRANCH_PERSONAL, BRANCH_LEGAL, BRANCH_SECURITIZED,
              BRANCH_CHARGEDOFF)

HEADERS = (
    "序号", "所属支行", "放款机构", "客户姓名", "客户代码", "借款合同编号",
    "贷款业务品种", "凭证余额", "借款日期", "到期日", "风险分类", "逾期天数",
    "担保方式", "客户类型", "类别",
)
BRANCH_COLUMNS = HEADERS[1:]
PENDING_COLUMNS = (
    "问题编码", "来源表", "借款凭证编号", "借款合同编号", "客户姓名",
    "客户代码", "凭证余额", "原因",
)
CATEGORY_PRIORITY = {ONBOOK: 1, SECURITIZED: 2, CHARGEDOFF: 3}

P_ZERO_SECURITIZED = "P1"
P_ZERO_CHARGEDOFF = "P2"
P_SECURITIZED_CLASS = "P4"
P_NO_CONTRACT_SECURITIZED = "P5"
P_NO_CONTRACT_CHARGEDOFF = "P6"
P_LEGAL_BOUNDARY = "P-BOUNDARY"
P_INVALID = "P-INVALID"


def text(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    result = str(value).strip()
    if re.match(r"^-?\d+\.0$", result):
        return result[:-2]
    return result


def field(record, *names):
    for name in names:
        value = record.get(name)
        if value is not None and text(value) != "":
            return text(value)
    return ""


def number(value):
    raw = text(value).replace(",", "")
    if raw == "":
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def amount_text(value):
    value_as_number = number(value)
    if value_as_number is None:
        return ""
    if value_as_number == int(value_as_number):
        return str(int(value_as_number))
    return ("%.2f" % value_as_number).rstrip("0").rstrip(".")


def normalize_amount(value):
    raw = text(value)
    if raw == "":
        return ""
    try:
        value_as_number = float(raw)
    except (TypeError, ValueError):
        return raw
    if value_as_number == int(value_as_number):
        return str(int(value_as_number))
    return repr(value_as_number)


def _valid_date(value):
    raw = text(value)
    if raw == "":
        return True, ""
    formats = ("%Y%m%d", "%Y-%m-%d")
    for fmt in formats:
        try:
            datetime.strptime(raw, fmt)
            return True, ""
        except ValueError:
            pass
    return False, "日期格式应为 yyyyMMdd 或 yyyy-MM-dd"


def normalize_date(value):
    raw = text(value)
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return raw


def date_key(value):
    normalized = normalize_date(value)
    compact = normalized.replace("-", "")
    return compact if re.match(r"^\d{8}$", compact) else text(value)


def customer_type(customer_code, supplied_type=""):
    raw = text(supplied_type)
    if raw:
        if "法人" in raw or "普惠" in raw:
            return LEGAL
        if "个人" in raw:
            return PERSONAL
    if text(customer_code).startswith("66"):
        return LEGAL
    if text(customer_code).startswith("16"):
        return PERSONAL
    return PERSONAL


def voucher_of(record):
    return field(record, "借款凭证编号", "凭证编号")


def contract_of(record):
    return field(record, "借款合同编号", "合同编号")


def pending(code, source, reason, voucher="", contract="", name="",
            customer_code="", amount="", origin=None):
    values = {
        "问题编码": code,
        "来源表": source,
        "借款凭证编号": voucher,
        "借款合同编号": contract,
        "客户姓名": name,
        "客户代码": customer_code,
        "凭证余额": amount,
        "原因": reason,
    }
    return Record(values, (origin,) if origin else ())


def quarantine_table(records, title="未纳入记录"):
    return EvidenceTable("quarantine", title,
                         Dataset(PENDING_COLUMNS, list(records), title),
                         role="quarantine")


def reason_table(columns, records, reasons, title, key="excluded"):
    extra_columns = list(columns)
    if "_本步处理" not in extra_columns:
        extra_columns.append("_本步处理")
    output = []
    for record, reason in zip(records, reasons):
        values = dict(record.values)
        values["_本步处理"] = reason
        output.append(Record(values, record.origins))
    dataset = Dataset(extra_columns, output, title)
    return EvidenceTable(key, title, dataset, role="excluded")


def _base_values(columns):
    return OrderedDict((column, "") for column in columns)


def standard_values(category, **values):
    record = _base_values(BRANCH_COLUMNS)
    record.update(values)
    record["类别"] = category
    return record


def validate_and_normalize(values):
    contract = text(values.get("借款合同编号"))
    if not contract:
        return None, "借款合同编号不能为空"
    customer_code = text(values.get("客户代码"))
    if customer_code and (len(customer_code) != 16 or
                          not customer_code.isalnum()):
        return None, "客户代码必须为16位数字或字母"
    amount = text(values.get("凭证余额"))
    if amount:
        try:
            float(amount)
        except (TypeError, ValueError):
            return None, "字段「凭证余额」必须是数字"
    for column in ("借款日期", "到期日"):
        valid, reason = _valid_date(values.get(column))
        if not valid:
            return None, "字段「%s」%s" % (column, reason)

    normalized = OrderedDict()
    for column in BRANCH_COLUMNS:
        value = values.get(column, "")
        if column == "凭证余额":
            normalized[column] = normalize_amount(value)
        elif column in ("借款日期", "到期日"):
            normalized[column] = normalize_date(value)
        else:
            normalized[column] = text(value)
    return normalized, ""


def _invalid_pending(values, source, reason, origin):
    return pending(
        P_INVALID, source, reason,
        contract=values.get("借款合同编号", ""),
        name=values.get("客户姓名", ""),
        customer_code=values.get("客户代码", ""),
        amount=values.get("凭证余额", ""),
        origin=origin,
    )


def _accepted(values, source, origins, quarantined):
    normalized, reason = validate_and_normalize(values)
    if reason:
        quarantined.append(_invalid_pending(values, source, reason,
                                            origins[0] if origins else None))
        return None
    return Record(normalized, tuple(origins))


def _source(dataset, code):
    if code not in dataset:
        raise ValueError("规则所需的 %s 源表未进入上下文" % code)
    return dataset[code]


def index_by_voucher(dataset, code):
    selected = OrderedDict()
    duplicated = []
    conflicts = set()
    for record in dataset.records:
        voucher = voucher_of(record)
        if not voucher:
            continue
        if voucher not in selected:
            selected[voucher] = record
            continue
        old = selected[voucher]
        old_contract = contract_of(old)
        new_contract = contract_of(record)
        reason = "同一凭证重复，采用首次出现的行"
        if old_contract and new_contract and old_contract != new_contract:
            conflicts.add(voucher)
            reason += "；合同号冲突：%s / %s" % (old_contract, new_contract)
        duplicated.append((record, reason))
    warnings = []
    if conflicts:
        warnings.append("%s 存在同一凭证对应不同合同号：%s" %
                        (code, "、".join(sorted(conflicts)[:10])))
    return selected, duplicated, warnings


def latest_by_voucher(dataset, code, date_fields):
    selected = OrderedDict()
    selected_keys = {}
    unselected = []
    conflicts = set()
    for record in dataset.records:
        voucher = voucher_of(record)
        if not voucher:
            unselected.append((record, "凭证编号为空"))
            continue
        key = date_key(field(record, *date_fields))
        if voucher not in selected:
            selected[voucher] = record
            selected_keys[voucher] = key
            continue
        old = selected[voucher]
        if key >= selected_keys[voucher]:
            old_contract = contract_of(old)
            new_contract = contract_of(record)
            if (old_contract and new_contract and
                    old_contract != new_contract):
                conflicts.add(voucher)
            unselected.append((old, "被日期更晚或同日的后续记录替代"))
            selected[voucher] = record
            selected_keys[voucher] = key
        else:
            unselected.append((record, "日期早于该凭证已选中的最新行"))
    warnings = []
    if conflicts:
        warnings.append("%s 最新变动行存在合同号冲突：%s" %
                        (code, "、".join(sorted(conflicts)[:10])))
    return selected, unselected, warnings


def _with_columns(columns, extras):
    result = list(columns)
    for column in extras:
        if column not in result:
            result.append(column)
    return result


def _selection_evidence(columns, selected, unselected, title, key):
    rows = []
    for record in selected.values():
        rows.append((record, "采用为最新行"))
    rows.extend(unselected)
    return reason_table(columns, [item[0] for item in rows],
                        [item[1] for item in rows], title, key)


# ---------------------------------------------------------------------------
# 表内个人

def personal_filter(context, current):
    dataset = _source(context.sources, "HKQ003")
    kept = []
    excluded = []
    excluded_reasons = []
    quarantined = []
    for record in dataset.records:
        nature = field(record, "贷款性质分类")
        if nature == ONBOOK_NATURE:
            kept.append(record.copy())
            continue
        excluded.append(record)
        excluded_reasons.append("贷款性质分类不是「%s」" % ONBOOK_NATURE)
        if nature in ("信贷资产证券化", "信贷资产流转"):
            quarantined.append(pending(
                P_SECURITIZED_CLASS, "HKQ003",
                "贷款性质分类为「%s」，归属待确认" % nature,
                voucher_of(record), contract_of(record),
                field(record, "客户姓名"), field(record, "客户代码"),
                amount_text(field(record, "凭证余额")),
                record.origins[0] if record.origins else None,
            ))
    evidence = [
        reason_table(dataset.columns, excluded, excluded_reasons,
                     "未通过贷款性质筛选"),
        quarantine_table(quarantined, "证券化性质待确认"),
    ]
    return StepOutcome(Dataset(dataset.columns, kept, "自营常规贷款"),
                       evidence)


def personal_check(context, current):
    dataset = _source(context.sources, "HKQ001")
    by_contract = OrderedDict()
    duplicates = []
    for record in dataset.records:
        contract = contract_of(record)
        if not contract:
            continue
        if contract in by_contract:
            duplicates.append((record, "同一合同在 HKQ001 中重复出现"))
        else:
            by_contract[contract] = record
    columns = _with_columns(current.columns, ("_证据_HKQ001核对",))
    kept = []
    matched_rows = []
    unmatched_rows = []
    for record in current.records:
        contract = contract_of(record)
        match = by_contract.get(contract)
        values = dict(record.values)
        origins = list(record.origins)
        if match:
            values["_证据_HKQ001核对"] = "按合同号命中"
            origins.extend(match.origins)
            matched_rows.append(record.copy(values={"借款合同编号": contract,
                                                     "_本步处理": "命中"}))
        else:
            values["_证据_HKQ001核对"] = "未命中（仅提示，不删除）"
            unmatched_rows.append(record.copy(values={"借款合同编号": contract,
                                                       "_本步处理": "未命中"}))
        kept.append(Record(values, tuple(origins)))
    evidence = [
        EvidenceTable("matched", "HKQ001 合同命中",
                      Dataset(("借款合同编号", "_本步处理"), matched_rows)),
        EvidenceTable("unmatched", "HKQ001 合同未命中",
                      Dataset(("借款合同编号", "_本步处理"), unmatched_rows)),
        reason_table(dataset.columns, [x[0] for x in duplicates],
                     [x[1] for x in duplicates], "HKQ001 重复合同"),
    ]
    return StepOutcome(Dataset(columns, kept, "完成合同核对"), evidence)


def personal_build(context, current):
    accepted = []
    quarantined = []
    for record in current.records:
        values = standard_values(
            ONBOOK,
            所属支行="",
            放款机构=field(record, "放款机构名称", "放款机构"),
            客户姓名=field(record, "客户姓名", "客户名称"),
            客户代码=field(record, "客户代码"),
            借款合同编号=contract_of(record),
            贷款业务品种=field(record, "业务品种", "贷款业务品种"),
            凭证余额=field(record, "凭证余额", "本外币凭证余额"),
            借款日期="",
            到期日="",
            风险分类="",
            逾期天数=field(record, "逾期天数"),
            担保方式=field(record, "担保方式"),
            客户类型=customer_type(field(record, "客户代码")),
        )
        built = _accepted(values, "HKQ003", record.origins, quarantined)
        if built is not None:
            accepted.append(built)
    return StepOutcome(
        Dataset(BRANCH_COLUMNS, accepted, "表内个人"),
        [quarantine_table(quarantined, "字段校验未通过")],
    )


# ---------------------------------------------------------------------------
# 表内法人

def legal_filter(context, current):
    dataset = _source(context.sources, "YXQ007")
    hkq006, _, index_warnings = index_by_voucher(
        _source(context.sources, "HKQ006"), "HKQ006")
    kept = []
    excluded = []
    reasons = []
    quarantined = []
    for record in dataset.records:
        overdue = number(field(record, "逾期天数"))
        if overdue is not None and overdue > 0:
            kept.append(record.copy())
            continue
        excluded.append(record)
        reasons.append("逾期天数为 0、" + "空或无法解析")
        other = hkq006.get(voucher_of(record))
        other_overdue = number(field(other or {}, "逾期天数"))
        if other_overdue is not None and other_overdue > 0:
            quarantined.append(pending(
                P_LEGAL_BOUNDARY, "YXQ007",
                "YXQ007 逾期天数为 0，HKQ006 为 %s，按新口径未进入表内清单"
                % amount_text(other_overdue),
                voucher_of(record), contract_of(record),
                field(record, "客户名称"), field(record, "客户代码"),
                amount_text(field(record, "凭证余额")),
                record.origins[0] if record.origins else None,
            ))
    evidence = [
        reason_table(dataset.columns, excluded, reasons, "未通过逾期天数筛选"),
        quarantine_table(quarantined, "YXQ007 与 HKQ006 边界差异"),
    ]
    return StepOutcome(Dataset(dataset.columns, kept, "逾期天数大于0"),
                       evidence, index_warnings)


def legal_build(context, current):
    accepted = []
    quarantined = []
    for record in current.records:
        overdue = number(field(record, "逾期天数"))
        values = standard_values(
            ONBOOK,
            所属支行="",
            放款机构=field(record, "放款机构名称", "放款机构"),
            客户姓名=field(record, "客户名称", "客户姓名"),
            客户代码=field(record, "客户代码"),
            借款合同编号=contract_of(record),
            贷款业务品种=field(record, "业务品种", "贷款业务品种"),
            凭证余额=field(record, "凭证余额", "本外币凭证余额"),
            借款日期=field(record, "借款日期"),
            到期日=field(record, "最终到期日期", "到期日"),
            风险分类=field(record, "风险分类"),
            逾期天数=amount_text(overdue),
            担保方式=field(record, "担保方式"),
            客户类型=customer_type(field(record, "客户代码"), "法人"),
        )
        built = _accepted(values, "YXQ007", record.origins, quarantined)
        if built is not None:
            accepted.append(built)
    return StepOutcome(
        Dataset(BRANCH_COLUMNS, accepted, "表内法人"),
        [quarantine_table(quarantined, "字段校验未通过")],
    )


# ---------------------------------------------------------------------------
# 证券化

def securitized_filter(context, current):
    dataset = _source(context.sources, "BLQ038")
    kept = []
    excluded = []
    reasons = []
    quarantined = []
    for record in dataset.records:
        raw_balance = field(record, "本金余额", "凭证余额")
        balance = number(raw_balance)
        if balance is not None and balance > 0:
            kept.append(record.copy())
            continue
        excluded.append(record)
        reasons.append("本金余额为 0、空或无法解析")
        quarantined.append(pending(
            P_ZERO_SECURITIZED, "BLQ038",
            "本金余额为 0（或空），未纳入逾期清单",
            voucher_of(record), contract_of(record),
            field(record, "客户名称"), field(record, "客户代码"),
            amount_text(raw_balance),
            record.origins[0] if record.origins else None,
        ))
    return StepOutcome(
        Dataset(dataset.columns, kept, "本金余额大于0"),
        [reason_table(dataset.columns, excluded, reasons, "零余额记录"),
         quarantine_table(quarantined, "零余额未纳入")],
    )


def securitized_enrich(context, current):
    hkq003_source = _source(context.sources, "HKQ003")
    hkq006_source = _source(context.sources, "HKQ006")
    blq028_source = _source(context.sources, "BLQ028")
    hkq003, hkq003_dupes, warn3 = index_by_voucher(hkq003_source, "HKQ003")
    hkq006, hkq006_dupes, warn6 = index_by_voucher(hkq006_source, "HKQ006")
    blq028, blq028_unused, warn28 = latest_by_voucher(
        blq028_source, "BLQ028", ("清收日期", "变动日期", "基准日"))

    extras = ("_补录_合同编号", "_补录_逾期天数", "_补录_担保方式",
              "_补录_风险分类", "_补录_来源说明")
    columns = _with_columns(current.columns, extras)
    kept = []
    kept_reasons = []
    quarantined = []
    matches = []

    for record in current.records:
        voucher = voucher_of(record)
        contract = contract_of(record)
        ref3 = hkq003.get(voucher)
        ref6 = hkq006.get(voucher)
        ref28 = blq028.get(voucher)
        if not contract and ref3:
            contract = contract_of(ref3)
        if not contract and ref6:
            contract = contract_of(ref6)
        if not contract:
            quarantined.append(pending(
                P_NO_CONTRACT_SECURITIZED, "BLQ038",
                "HKQ003/HKQ006 均无法补到借款合同编号",
                voucher, "", field(record, "客户名称"),
                field(record, "客户代码"),
                amount_text(field(record, "本金余额", "凭证余额")),
                record.origins[0] if record.origins else None,
            ))
            continue

        overdue = ""
        if ref6 and field(ref6, "逾期天数") != "":
            overdue = field(ref6, "逾期天数")
        elif ref3 and field(ref3, "逾期天数") != "":
            overdue = field(ref3, "逾期天数")
        guarantee = field(ref3, "担保方式") if ref3 else ""
        if not guarantee:
            guarantee = field(ref28 or {}, "担保方式")
        risk = field(ref6, "风险分类") if ref6 else ""
        if not risk:
            risk = field(ref28 or {}, "风险分类")
        if not risk:
            risk = field(record, "风险分类")

        sources = []
        origins = list(record.origins)
        for code, ref in (("BLQ038", record), ("HKQ003", ref3),
                          ("HKQ006", ref6), ("BLQ028", ref28)):
            if ref is None:
                continue
            sources.append(code)
            origins.extend(ref.origins)
        values = dict(record.values)
        values.update({
            "_补录_合同编号": contract,
            "_补录_逾期天数": overdue,
            "_补录_担保方式": guarantee,
            "_补录_风险分类": risk,
            "_补录_来源说明": "+".join(sources),
        })
        kept.append(Record(values, tuple(origins)))
        kept_reasons.append("凭证 %s 补录来源：%s" % (voucher, "+".join(sources)))
        matches.append(Record({
            "借款凭证编号": voucher,
            "借款合同编号": contract,
            "命中来源": "+".join(sources),
            "HKQ006逾期天数": field(ref6 or {}, "逾期天数"),
            "采用到期担保方式": guarantee,
            "采用风险分类": risk,
        }, record.origins + ((ref3.origins if ref3 else ()) +
                             (ref6.origins if ref6 else ()) +
                             (ref28.origins if ref28 else ()))))

    evidence = [
        quarantine_table(quarantined, "无法补到合同号的记录"),
        _selection_evidence(blq028_source.columns, blq028, blq028_unused,
                            "BLQ028 最新清收行选择", "latest_blq028"),
        reason_table(_source(context.sources, "HKQ003").columns,
                     [x[0] for x in hkq003_dupes],
                     [x[1] for x in hkq003_dupes], "HKQ003 重复凭证"),
        reason_table(_source(context.sources, "HKQ006").columns,
                     [x[0] for x in hkq006_dupes],
                     [x[1] for x in hkq006_dupes], "HKQ006 重复凭证"),
        EvidenceTable("matches", "凭证补录命中明细", Dataset(
            ("借款凭证编号", "借款合同编号", "命中来源", "HKQ006逾期天数",
             "采用到期担保方式", "采用风险分类"), matches)),
    ]
    dataset = Dataset(columns, kept, "完成凭证补录")
    dataset_values = []
    # 保留与 kept 一一对应的选择说明，作为本步结果的附注 sheet。
    for record, reason in zip(kept, kept_reasons):
        values = dict(record.values)
        values["_本步处理"] = reason
        dataset_values.append(Record(values, record.origins))
    evidence.append(EvidenceTable("decisions", "逐条处理说明", Dataset(
        _with_columns(columns, ("_本步处理",)), dataset_values)))
    return StepOutcome(dataset, evidence, warn3 + warn6 + warn28)


def securitized_build(context, current):
    accepted = []
    quarantined = []
    for record in current.records:
        contract = field(record, "_补录_合同编号") or contract_of(record)
        values = standard_values(
            SECURITIZED,
            所属支行=field(record, "所属支行名称", "所属支行"),
            放款机构=field(record, "放款机构名称", "放款机构"),
            客户姓名=field(record, "客户名称", "客户姓名"),
            客户代码=field(record, "客户代码"),
            借款合同编号=contract,
            贷款业务品种=field(record, "业务品种", "贷款业务品种"),
            凭证余额=field(record, "本金余额", "凭证余额"),
            借款日期="",
            到期日="",
            风险分类=field(record, "_补录_风险分类"),
            逾期天数=amount_text(field(record, "_补录_逾期天数")),
            担保方式=field(record, "_补录_担保方式"),
            客户类型=customer_type(field(record, "客户代码")),
        )
        built = _accepted(values, "BLQ038", record.origins, quarantined)
        if built is not None:
            accepted.append(built)
    return StepOutcome(
        Dataset(BRANCH_COLUMNS, accepted, "证券化"),
        [quarantine_table(quarantined, "字段校验未通过")],
    )


# ---------------------------------------------------------------------------
# 已核销

def chargedoff_filter(context, current):
    dataset = _source(context.sources, "BLQ001")
    kept = []
    excluded = []
    reasons = []
    quarantined = []
    for record in dataset.records:
        raw_balance = field(record, "核销本金余额（折人民币）", "核销本金余额")
        balance = number(raw_balance)
        if balance is not None and balance > 0:
            kept.append(record.copy())
            continue
        excluded.append(record)
        reasons.append("核销本金余额为 0、空或无法解析")
        quarantined.append(pending(
            P_ZERO_CHARGEDOFF, "BLQ001",
            "核销本金余额为 0（或空），未纳入逾期清单",
            voucher_of(record), contract_of(record),
            field(record, "法人客户名称", "客户名称"),
            field(record, "客户代码"), amount_text(raw_balance),
            record.origins[0] if record.origins else None,
        ))
    return StepOutcome(
        Dataset(dataset.columns, kept, "核销本金余额大于0"),
        [reason_table(dataset.columns, excluded, reasons, "零余额记录"),
         quarantine_table(quarantined, "零余额未纳入")],
    )


def chargedoff_enrich(context, current):
    blq003_source = _source(context.sources, "BLQ003")
    blq003, unused, warnings = latest_by_voucher(
        blq003_source, "BLQ003", ("变动日期", "核销日期"))
    extras = ("_补录_合同编号", "_补录_风险分类", "_补录_客户类型")
    columns = _with_columns(current.columns, extras)
    kept = []
    decisions = []
    matches = []
    quarantined = []
    for record in current.records:
        voucher = voucher_of(record)
        contract = contract_of(record)
        ref = blq003.get(voucher)
        if not contract:
            contract = contract_of(ref or {})
        if not contract:
            quarantined.append(pending(
                P_NO_CONTRACT_CHARGEDOFF, "BLQ001",
                "BLQ003 最新变动行无法补到借款合同编号",
                voucher, "", field(record, "法人客户名称", "客户名称"),
                field(record, "客户代码"),
                amount_text(field(record, "核销本金余额（折人民币）",
                                  "核销本金余额")),
                record.origins[0] if record.origins else None,
            ))
            continue
        origins = list(record.origins)
        if ref:
            origins.extend(ref.origins)
        values = dict(record.values)
        values.update({
            "_补录_合同编号": contract,
            "_补录_风险分类": field(ref or {}, "五级分类", "风险分类"),
            "_补录_客户类型": field(ref or {}, "客户类型"),
        })
        kept.append(Record(values, tuple(origins)))
        decision = "凭证 %s %s BLQ003 最新变动行" % (
            voucher, "命中" if ref else "未命中")
        decisions.append(Record(dict(values, _本步处理=decision), tuple(origins)))
        matches.append(Record({
            "借款凭证编号": voucher,
            "借款合同编号": contract,
            "BLQ003命中": "是" if ref else "否",
            "采用风险分类": values["_补录_风险分类"],
            "采用客户类型": values["_补录_客户类型"],
        }, tuple(origins)))
    evidence = [
        quarantine_table(quarantined, "无法补到合同号的记录"),
        _selection_evidence(blq003_source.columns, blq003, unused,
                            "BLQ003 最新变动行选择", "latest_blq003"),
        EvidenceTable("matches", "凭证补录命中明细", Dataset(
            ("借款凭证编号", "借款合同编号", "BLQ003命中",
             "采用风险分类", "采用客户类型"), matches)),
        EvidenceTable("decisions", "逐条处理说明", Dataset(
            _with_columns(columns, ("_本步处理",)), decisions)),
    ]
    return StepOutcome(Dataset(columns, kept, "完成凭证补录"), evidence,
                       warnings)


def chargedoff_build(context, current):
    accepted = []
    quarantined = []
    for record in current.records:
        customer_name = field(record, "法人客户名称") or field(
            record, "客户名称")
        values = standard_values(
            CHARGEDOFF,
            所属支行=field(record, "机构名称", "所属支行名称"),
            放款机构="",
            客户姓名=customer_name,
            客户代码=field(record, "客户代码"),
            借款合同编号=field(record, "_补录_合同编号") or contract_of(record),
            贷款业务品种=field(record, "业务品种", "贷款业务品种"),
            凭证余额=field(record, "核销本金余额（折人民币）", "核销本金余额"),
            借款日期="",
            到期日="",
            风险分类=field(record, "_补录_风险分类"),
            逾期天数="",
            担保方式=field(record, "担保方式"),
            客户类型=customer_type(field(record, "客户代码"),
                                    field(record, "_补录_客户类型")),
        )
        built = _accepted(values, "BLQ001", record.origins, quarantined)
        if built is not None:
            accepted.append(built)
    return StepOutcome(
        Dataset(BRANCH_COLUMNS, accepted, "已核销"),
        [quarantine_table(quarantined, "字段校验未通过")],
    )


# ---------------------------------------------------------------------------
# 四分支汇合为逾期清单

BRANCH_TITLES = OrderedDict((
    (BRANCH_PERSONAL, "表内个人"),
    (BRANCH_LEGAL, "表内法人"),
    (BRANCH_SECURITIZED, "证券化"),
    (BRANCH_CHARGEDOFF, "已核销"),
))


def overdue_combine(context, current):
    records = []
    summary = []
    quarantine_records = []
    quarantine_origins = []
    for branch_id in BRANCH_IDS:
        branch = context.branch_results[branch_id]
        title = BRANCH_TITLES[branch_id]
        contracts = set()
        total = 0.0
        for record in branch.dataset.records:
            contracts.add(text(record.get("借款合同编号")))
            total += number(record.get("凭证余额")) or 0.0
            origins = list(record.origins)
            origins.append(Origin("分支:" + title, 0, "汇入逾期清单"))
            records.append(Record(dict(record.values), tuple(origins)))
        summary.append(Record({
            "分支": title,
            "结果行数": str(branch.dataset.row_count),
            "合同数": str(len([item for item in contracts if item])),
            "余额合计": amount_text(total),
            "未纳入行数": str(branch.quarantine.row_count),
        }, (Origin("分支:" + title, 0, "汇总"),)))
        for record in branch.quarantine.records:
            quarantine_records.append(record.copy())
            quarantine_origins.append(record)
    evidence = [
        quarantine_table(quarantine_records, "四个分支累计的未纳入记录"),
        EvidenceTable("branches", "分支汇入汇总", Dataset(
            ("分支", "结果行数", "合同数", "余额合计", "未纳入行数"),
            summary)),
    ]
    return StepOutcome(Dataset(BRANCH_COLUMNS, records, "四分支汇合"),
                       evidence)


def _min_date(left, right):
    left = text(left)
    right = text(right)
    if not left:
        return right
    if not right:
        return left
    return left if left <= right else right


def _integer(value):
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def overdue_aggregate(context, current):
    grouped = OrderedDict()
    composition = []
    for record in current.records:
        contract = text(record.get("借款合同编号"))
        if not contract:
            continue
        branch_names = sorted(set(
            origin.source[3:] for origin in record.origins
            if origin.source.startswith("分支:")))
        composition.append(Record({
            "借款合同编号": contract,
            "参与类别": "、".join(branch_names),
            "凭证余额": text(record.get("凭证余额")),
            "到期日": text(record.get("到期日")),
            "逾期天数": text(record.get("逾期天数")),
            "原类别": text(record.get("类别")),
            "来源定位": "；".join(
                "%s#%s" % (origin.source, origin.row_number)
                for origin in record.origins if origin.row_number),
        }, record.origins))
        if contract not in grouped:
            values = dict(record.values)
            values["凭证余额"] = number(record.get("凭证余额")) or 0.0
            grouped[contract] = Record(values, tuple(record.origins))
            continue
        current_record = grouped[contract]
        values = current_record.values
        values["凭证余额"] = ((number(values.get("凭证余额")) or 0.0) +
                             (number(record.get("凭证余额")) or 0.0))
        values["到期日"] = _min_date(values.get("到期日"),
                                    record.get("到期日"))
        if _integer(record.get("逾期天数")) > _integer(
                values.get("逾期天数")):
            values["逾期天数"] = text(record.get("逾期天数"))
        old_category = text(values.get("类别"))
        new_category = text(record.get("类别"))
        if CATEGORY_PRIORITY.get(new_category, 0) > CATEGORY_PRIORITY.get(
                old_category, 0):
            values["类别"] = new_category
            values["客户类型"] = text(record.get("客户类型"))
        current_record.origins = tuple(
            list(current_record.origins) + list(record.origins))
    result = [grouped[key] for key in grouped]
    return StepOutcome(
        Dataset(BRANCH_COLUMNS, result, "按借款合同编号聚合"),
        [EvidenceTable("composition", "合同聚合组成",
                       Dataset(("借款合同编号", "参与类别", "凭证余额",
                                "到期日", "逾期天数", "原类别", "来源定位"),
                               composition))],
    )


def overdue_finalize(context, current):
    output = []
    for index, record in enumerate(current.records, 1):
        values = OrderedDict()
        for column in HEADERS:
            if column == "序号":
                values[column] = str(index)
            elif column == "凭证余额":
                values[column] = amount_text(record.get(column))
            else:
                values[column] = text(record.get(column))
        output.append(Record(values, record.origins))
    return StepOutcome(Dataset(HEADERS, output, "逾期清单"))


def _step(identifier, title, description, version, function):
    return StepDefinition(identifier, title, description, version, function)


def build_pipelines():
    branches = (
        PipelineDefinition(
            BRANCH_PERSONAL, "表内个人",
            "以 HKQ003 为基准，只保留自营常规贷款；HKQ001 只做合同存在性旁证，"
            "不命中不会删除。",
            ("HKQ003", "HKQ001"), (),
            (
                _step("personal.filter", "筛选自营常规贷款",
                      "逐行读取 HKQ003 的贷款性质分类；只纳入「自营常规贷款」。"
                      "证券化、流转等分类单独留证。", "1.0", personal_filter),
                _step("personal.check", "按合同核对 HKQ001",
                      "用借款合同编号核对 HKQ001。命中和未命中都保留本分支记录，"
                      "仅用于解释合同来源。", "1.0", personal_check),
                _step("personal.build", "映射标准字段并校验",
                      "映射客户、机构、余额、逾期天数等字段，判定个人客户类型，"
                      "规范化金额和日期；不合格记录进入未纳入表。", "1.0",
                      personal_build),
            ),
            "表内个人",
        ),
        PipelineDefinition(
            BRANCH_LEGAL, "表内法人",
            "只以 YXQ007 的逾期天数大于 0 记录为表内法人基准；HKQ006 只用于"
            "说明两表边界差异，不替代 YXQ007。",
            ("YXQ007", "HKQ006"), (),
            (
                _step("legal.filter", "筛选逾期天数大于0",
                      "读取 YXQ007 逾期天数，只纳入大于 0 的行；逾期为 0 而 "
                      "HKQ006 大于 0 的凭证单独标记为边界差异。", "1.0",
                      legal_filter),
                _step("legal.build", "映射标准字段并校验",
                      "映射法人客户、机构、余额、借款日、到期日、风险分类等字段，"
                      "规范化并校验；失败行保留原因。", "1.0", legal_build),
            ),
            "表内法人",
        ),
        PipelineDefinition(
            BRANCH_SECURITIZED, "证券化",
            "以 BLQ038 为基准，按借款凭证编号从 HKQ003/HKQ006 补合同号、"
            "逾期天数，从 HKQ003 或最新 BLQ028 补担保与风险分类。",
            ("BLQ038", "HKQ003", "HKQ006", "BLQ028"), (),
            (
                _step("securitized.filter", "筛选正本金余额",
                      "以 BLQ038 本金余额为基准，只保留大于 0 的凭证；"
                      "零余额单独留证。", "1.0", securitized_filter),
                _step("securitized.enrich", "按凭证补录合同和风险字段",
                      "HKQ003/HKQ006 同凭证有重复时采用首次出现行并提示冲突；"
                      "BLQ028 按清收日期、变动日期、基准日依次取非空日期的最大值，"
                      "同日采用后出现行。合同号先看基准表，再查 HKQ003、HKQ006。",
                      "1.0", securitized_enrich),
                _step("securitized.build", "映射证券化字段并校验",
                      "将补录结果映射成标准列，判定客户类型并校验；"
                      "没有合同号的行已在补录步骤隔离。", "1.0",
                      securitized_build),
            ),
            "证券化",
        ),
        PipelineDefinition(
            BRANCH_CHARGEDOFF, "已核销",
            "以 BLQ001 核销本金余额大于 0 的行为基准，按凭证取 BLQ003 最新"
            "变动行补合同号、风险分类和客户类型。",
            ("BLQ001", "BLQ003"), (),
            (
                _step("chargedoff.filter", "筛选正核销本金余额",
                      "只保留 BLQ001 核销本金余额大于 0 的行；零余额单独留证。",
                      "1.0", chargedoff_filter),
                _step("chargedoff.enrich", "按凭证取最新变动行补录",
                      "BLQ003 按变动日期、核销日期依次取最大非空日期，"
                      "同日采用后出现行；基准缺合同号时用该行补齐并记录来源。",
                      "1.0", chargedoff_enrich),
                _step("chargedoff.build", "映射已核销字段并校验",
                      "映射机构、客户、余额、担保、补录风险分类和客户类型；"
                      "校验失败行保留原因。", "1.0", chargedoff_build),
            ),
            "已核销",
        ),
    )
    overdue = PipelineDefinition(
        BRANCH_OVERDUE, "逾期清单",
        "只消费本次最新的四张分支结果：汇合类别、按借款合同编号聚合余额、"
        "取最早到期日和最大逾期天数，再生成连续序号。",
        (), BRANCH_IDS,
        (
            _step("overdue.combine", "汇合四张分支表",
                  "按表内个人、表内法人、证券化、已核销顺序汇入并保留来源；"
                  "同时汇总各分支产生的未纳入记录。", "1.0", overdue_combine),
            _step("overdue.aggregate", "按借款合同编号聚合",
                  "同一合同只保留首次出现行的基础字段；凭证余额求和、"
                  "到期日取最早非空值、逾期天数取最大整数；类别按"
                  "已核销、证券化、表内逾期顺序进位，并同步客户类型。", "1.0",
                  overdue_aggregate),
            _step("overdue.finalize", "生成最终序号和展示格式",
                  "按聚合后的合同首次出现顺序编号；金额转成不带多余零的文本，"
                  "其余字段去除首尾空格。", "1.0", overdue_finalize),
        ),
        "逾期清单",
    )
    return branches + (overdue,)


PIPELINES = build_pipelines()
REGISTRY = OrderedDict((pipeline.id, pipeline) for pipeline in PIPELINES)
SOURCE_MAP = dict((spec.code, spec) for spec in SOURCE_SPECS)


def pipeline(pipeline_id):
    if pipeline_id not in REGISTRY:
        raise KeyError("未知流水线：%s" % pipeline_id)
    return REGISTRY[pipeline_id]
