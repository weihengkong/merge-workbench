# -*- coding: utf-8 -*-

import json
import os
import shutil
import tempfile
import unittest

from openpyxl import load_workbook

from merge_workbench.adapters.evidence import run_and_save
from merge_workbench.domain import InputReference
from merge_workbench.rules import BRANCH_PERSONAL, REGISTRY
from merge_workbench.tests.test_rules import sources


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="拼表证据-")

    def tearDown(self):
        shutil.rmtree(self.directory)

    def test_chinese_relative_manifest_and_formula_like_text(self):
        definition = REGISTRY[BRANCH_PERSONAL]
        all_sources = sources()
        selected = dict((code, all_sources[code])
                        for code in definition.source_codes)
        selected["HKQ003"].records[0].values["客户姓名"] = "=1+1"
        refs = [
            InputReference("HKQ003", "个人逾期_HKQ003.xlsx", "abc", 4, 1),
            InputReference("HKQ001", "应还_HKQ001.xlsx", "def", 1, 1),
        ]
        snapshot = run_and_save(
            definition, selected, {}, refs, self.directory)

        self.assertTrue(os.path.isfile(snapshot.result_path))
        self.assertTrue(os.path.isfile(snapshot.method_path))
        self.assertTrue(os.path.isfile(snapshot.manifest_path))
        with open(snapshot.manifest_path, "r", encoding="utf-8") as source:
            manifest = json.load(source)
        self.assertFalse(os.path.isabs(manifest["result"]["file"]))
        self.assertTrue(os.path.isfile(os.path.join(
            snapshot.output_dir, manifest["result"]["file"])))
        for step in manifest["steps"]:
            self.assertFalse(os.path.isabs(step["artifact"]))
            self.assertTrue(os.path.isfile(os.path.join(
                snapshot.output_dir, step["artifact"])))

        workbook = load_workbook(snapshot.result_path, data_only=False)
        try:
            self.assertEqual(workbook.sheetnames, ["结果", "来源定位"])
            sheet = workbook["结果"]
            headers = [cell.value for cell in sheet[1]]
            self.assertNotIn("_证据_来源表", headers)
            formula_like = sheet.cell(row=2, column=3)
            self.assertEqual(formula_like.value, "=1+1")
            self.assertEqual(formula_like.data_type, "s")
        finally:
            workbook.close()

        step_book = load_workbook(
            os.path.join(snapshot.output_dir,
                         snapshot.result.steps[0].artifact),
            read_only=True)
        try:
            self.assertEqual(step_book.sheetnames[0], "本步结果")
            self.assertGreaterEqual(len(step_book.sheetnames), 2)
        finally:
            step_book.close()


if __name__ == "__main__":
    unittest.main()
