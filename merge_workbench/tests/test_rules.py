# -*- coding: utf-8 -*-

import unittest

from merge_workbench.domain import Dataset, Origin, Record
from merge_workbench.engine import execute_pipeline
from merge_workbench.rules import (
    BRANCH_CHARGEDOFF, BRANCH_IDS, BRANCH_LEGAL, BRANCH_OVERDUE,
    BRANCH_PERSONAL, BRANCH_SECURITIZED, REGISTRY,
)


def table(code, columns, rows):
    records = []
    for index, values in enumerate(rows, 2):
        records.append(Record(values, (Origin(code, index),)))
    return Dataset(columns, records, code)


def sources():
    return {
        "HKQ003": table("HKQ003", (
            "贷款性质分类", "借款凭证编号", "借款合同编号", "客户姓名",
            "客户代码", "凭证余额", "逾期天数", "放款机构名称", "业务品种",
            "担保方式",
        ), (
            {"贷款性质分类": "自营常规贷款", "借款凭证编号": "V1",
             "借款合同编号": "C1", "客户姓名": "甲", "客户代码": "1600000000000001",
             "凭证余额": "100", "逾期天数": "30", "放款机构名称": "支行",
             "业务品种": "消费贷", "担保方式": "保证"},
            {"贷款性质分类": "自营常规贷款", "借款凭证编号": "V2",
             "借款合同编号": "C2", "客户姓名": "乙", "客户代码": "1600000000000002",
             "凭证余额": "50", "逾期天数": "10", "放款机构名称": "支行",
             "业务品种": "消费贷", "担保方式": "信用"},
            {"贷款性质分类": "信贷资产证券化", "借款凭证编号": "V9",
             "借款合同编号": "C9", "客户姓名": "丙", "客户代码": "1600000000000009",
             "凭证余额": "1", "逾期天数": "1"},
            {"贷款性质分类": "自营常规贷款", "借款凭证编号": "V8",
             "借款合同编号": "C8", "客户姓名": "丁", "客户代码": "123",
             "凭证余额": "1", "逾期天数": "1"},
        )),
        "HKQ001": table("HKQ001", ("借款合同编号", "客户姓名"),
                        ({"借款合同编号": "C1", "客户姓名": "甲"},)),
        "YXQ007": table("YXQ007", (
            "借款凭证编号", "借款合同编号", "客户名称", "客户代码",
            "凭证余额", "逾期天数", "借款日期", "到期日", "风险分类",
            "放款机构名称", "业务品种", "担保方式",
        ), (
            {"借款凭证编号": "L1", "借款合同编号": "C-L1",
             "客户名称": "法人甲", "客户代码": "6600000000000001",
             "凭证余额": "500", "逾期天数": "5", "借款日期": "20260101",
             "到期日": "2026-12-31", "风险分类": "次级", "放款机构名称": "支行",
             "业务品种": "流贷", "担保方式": "抵押"},
            {"借款凭证编号": "L2", "借款合同编号": "C-L2",
             "客户名称": "法人乙", "客户代码": "6600000000000002",
             "凭证余额": "20", "逾期天数": "0", "借款日期": "20260101",
             "到期日": "2026-12-31", "风险分类": "正常", "放款机构名称": "支行",
             "业务品种": "流贷", "担保方式": "抵押"},
        )),
        "HKQ006": table("HKQ006", ("借款凭证编号", "借款合同编号", "逾期天数"),
                        ({"借款凭证编号": "L2", "借款合同编号": "C-L2",
                          "逾期天数": "5"},)),
        "BLQ038": table("BLQ038", (
            "借款凭证编号", "借款合同编号", "客户名称", "客户代码",
            "本金余额", "所属支行名称", "放款机构名称", "业务品种",
            "风险分类",
        ), (
            {"借款凭证编号": "V1", "借款合同编号": "", "客户名称": "甲",
             "客户代码": "1600000000000001", "本金余额": "150",
             "所属支行名称": "支行", "放款机构名称": "机构",
             "业务品种": "消费贷", "风险分类": "正常"},
            {"借款凭证编号": "V2", "借款合同编号": "C-S2", "客户名称": "乙",
             "客户代码": "1600000000000002", "本金余额": "0",
             "所属支行名称": "支行", "放款机构名称": "机构",
             "业务品种": "消费贷", "风险分类": "正常"},
            {"借款凭证编号": "V3", "借款合同编号": "", "客户名称": "丙",
             "客户代码": "1600000000000003", "本金余额": "10",
             "所属支行名称": "支行", "放款机构名称": "机构",
             "业务品种": "消费贷", "风险分类": "正常"},
        )),
        "BLQ028": table("BLQ028", (
            "借款凭证编号", "清收日期", "担保方式", "风险分类",
        ), (
            {"借款凭证编号": "V1", "清收日期": "20260101",
             "担保方式": "旧担保", "风险分类": "关注"},
            {"借款凭证编号": "V1", "清收日期": "20260301",
             "担保方式": "新担保", "风险分类": "次级"},
        )),
        "BLQ001": table("BLQ001", (
            "借款凭证编号", "借款合同编号", "法人客户名称", "客户代码",
            "核销本金余额（折人民币）", "机构名称", "业务品种", "担保方式",
        ), (
            {"借款凭证编号": "W1", "借款合同编号": "", "法人客户名称": "法人丙",
             "客户代码": "6600000000000003", "核销本金余额（折人民币）": "800",
             "机构名称": "支行", "业务品种": "流贷", "担保方式": "抵押"},
            {"借款凭证编号": "W2", "借款合同编号": "", "法人客户名称": "法人丁",
             "客户代码": "6600000000000004", "核销本金余额（折人民币）": "8",
             "机构名称": "支行", "业务品种": "流贷", "担保方式": "抵押"},
            {"借款凭证编号": "W3", "借款合同编号": "C-W3", "法人客户名称": "法人戊",
             "客户代码": "6600000000000005", "核销本金余额（折人民币）": "0",
             "机构名称": "支行", "业务品种": "流贷", "担保方式": "抵押"},
        )),
        "BLQ003": table("BLQ003", (
            "借款凭证编号", "变动日期", "借款合同编号", "五级分类", "客户类型",
        ), (
            {"借款凭证编号": "W1", "变动日期": "20260101",
             "借款合同编号": "OLD", "五级分类": "关注", "客户类型": "法人"},
            {"借款凭证编号": "W1", "变动日期": "20260201",
             "借款合同编号": "C-W1", "五级分类": "损失", "客户类型": "法人"},
        )),
    }


class RuleTests(unittest.TestCase):
    def setUp(self):
        self.source_tables = sources()

    def run_branch(self, branch_id):
        definition = REGISTRY[branch_id]
        selected = dict((code, self.source_tables[code])
                        for code in definition.source_codes)
        return execute_pipeline(definition, selected)

    def test_personal_keeps_unmatched_contract_and_quarantines_reason(self):
        result = self.run_branch(BRANCH_PERSONAL)
        self.assertEqual(result.dataset.row_count, 2)
        self.assertEqual(result.quarantine.row_count, 2)
        codes = [record.get("问题编码") for record in result.quarantine.records]
        self.assertEqual(codes.count("P4"), 1)
        self.assertEqual(codes.count("P-INVALID"), 1)
        check_step = result.steps[1]
        unmatched = [item for item in check_step.evidence
                     if item.key == "unmatched"][0]
        # V8 尚未做字段校验，因此合同核对阶段也应显示为未命中。
        self.assertEqual(unmatched.dataset.row_count, 2)

    def test_legal_zero_overdue_is_boundary_not_accepted(self):
        result = self.run_branch(BRANCH_LEGAL)
        self.assertEqual([record.get("借款合同编号")
                          for record in result.dataset.records], ["C-L1"])
        self.assertEqual(result.quarantine.records[0].get("问题编码"),
                         "P-BOUNDARY")

    def test_securitized_uses_latest_clearing_and_first_voucher_index(self):
        result = self.run_branch(BRANCH_SECURITIZED)
        self.assertEqual(result.dataset.row_count, 1)
        record = result.dataset.records[0]
        self.assertEqual(record.get("借款合同编号"), "C1")
        self.assertEqual(record.get("担保方式"), "保证")
        self.assertEqual(record.get("风险分类"), "次级")
        self.assertEqual(result.quarantine.row_count, 2)
        latest = [item for item in result.steps[1].evidence
                  if item.key == "latest_blq028"][0]
        used = [record for record in latest.dataset.records
                if record.get("_本步处理") == "采用为最新行"]
        self.assertEqual(len(used), 1)
        self.assertEqual(used[0].get("清收日期"), "20260301")

    def test_chargedoff_uses_latest_change_and_keeps_quarantine(self):
        result = self.run_branch(BRANCH_CHARGEDOFF)
        self.assertEqual(result.dataset.row_count, 1)
        record = result.dataset.records[0]
        self.assertEqual(record.get("借款合同编号"), "C-W1")
        self.assertEqual(record.get("风险分类"), "损失")
        reasons = sorted(item.get("问题编码") for item in result.quarantine.records)
        self.assertEqual(reasons, ["P2", "P6"])

    def test_overdue_aggregates_all_four_branches(self):
        branches = dict((key, self.run_branch(key)) for key in BRANCH_IDS)
        result = execute_pipeline(REGISTRY[BRANCH_OVERDUE], {},
                                  branches)
        by_contract = dict((record.get("借款合同编号"), record)
                           for record in result.dataset.records)
        self.assertEqual(by_contract["C1"].get("凭证余额"), "250")
        self.assertEqual(by_contract["C1"].get("类别"), "证券化")
        self.assertEqual(by_contract["C1"].get("逾期天数"), "30")
        self.assertEqual(by_contract["C1"].get("到期日"), "")
        self.assertEqual(by_contract["C1"].get("序号"), "1")
        self.assertEqual(len(by_contract), 4)
        self.assertEqual(result.quarantine.row_count, 7)


if __name__ == "__main__":
    unittest.main()
