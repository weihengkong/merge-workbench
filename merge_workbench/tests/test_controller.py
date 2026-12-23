# -*- coding: utf-8 -*-

import os
import shutil
import tempfile
import unittest

from openpyxl import Workbook

from merge_workbench.adapters.excel import (
    SourceUploadError, detect_source_codes, portable_basename,
)
from merge_workbench.adapters.evidence import run_and_save
from merge_workbench.controller import (
    DONE, FAILED, LOCKED, READY, STALE, WorkbenchController,
)
from merge_workbench.domain import Dataset
from merge_workbench.rules import BRANCH_IDS, BRANCH_OVERDUE


def make_xlsx(path, name):
    target = os.path.join(path, name)
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["示例列", "数值"])
    sheet.append(["中文", "1"])
    workbook.save(target)
    workbook.close()
    return target


class FakeSnapshot(object):
    def __init__(self, run_id):
        self.run_id = run_id
        self.result = type("Result", (), {
            "dataset": Dataset(("列",), []),
        })()


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="拼表控制-")
        self.controller = WorkbenchController()

    def tearDown(self):
        shutil.rmtree(self.directory)

    def upload(self, code, filename=None, subdir=None):
        directory = subdir or self.directory
        path = make_xlsx(directory, filename or (code.lower() + "_样例.XLSX"))
        return self.controller.upload(code, path)

    def test_filename_code_is_case_insensitive_and_required(self):
        with self.assertRaises(SourceUploadError):
            self.upload("HKQ003", "个人逾期.xlsx")
        source = self.upload("HKQ003", "hkq003_小写.xlsx")
        self.assertEqual(source.version, 1)
        source2 = self.upload("HKQ003", "第二份_HKQ003.xlsx")
        self.assertEqual(source2.version, 2)

    def test_branch_unlocks_with_only_its_own_sources(self):
        personal = BRANCH_IDS[0]
        self.assertEqual(self.controller.state(personal), "missing")
        self.upload("HKQ003")
        self.assertEqual(self.controller.state(personal), "missing")
        self.upload("HKQ001")
        self.assertEqual(self.controller.state(personal), READY)
        self.assertEqual(self.controller.state(BRANCH_OVERDUE), LOCKED)

    def test_replacing_shared_source_stales_branch_and_locks_overdue(self):
        for code in ("HKQ003", "HKQ001", "YXQ007", "HKQ006",
                     "BLQ038", "BLQ028", "BLQ001", "BLQ003"):
            self.upload(code)
        for branch_id in BRANCH_IDS:
            state = self.controller.states[branch_id]
            state.snapshot = FakeSnapshot("run-" + branch_id)
            definition = self.controller.registry[branch_id]
            state.source_versions = dict(
                (code, self.controller.sources[code].version)
                for code in definition.source_codes)
        self.assertEqual(self.controller.state(BRANCH_OVERDUE), READY)
        self.upload("BLQ038", "替换_BLQ038.xlsx")
        self.assertEqual(self.controller.state(BRANCH_IDS[2]), STALE)
        self.assertEqual(self.controller.state(BRANCH_OVERDUE), LOCKED)

    def test_rerunning_branch_with_same_sources_stales_linked_overdue(self):
        for code in ("HKQ003", "HKQ001", "YXQ007", "HKQ006",
                     "BLQ038", "BLQ028", "BLQ001", "BLQ003"):
            self.upload(code)
        run_ids = {}
        for branch_id in BRANCH_IDS:
            run_ids[branch_id] = "run-" + branch_id
            state = self.controller.states[branch_id]
            state.snapshot = FakeSnapshot(run_ids[branch_id])
            state.source_versions = dict(
                (code, self.controller.sources[code].version)
                for code in self.controller.registry[branch_id].source_codes)
        overdue = self.controller.states[BRANCH_OVERDUE]
        overdue.snapshot = FakeSnapshot("overdue")
        overdue.branch_runs = dict(run_ids)
        self.assertEqual(self.controller.state(BRANCH_OVERDUE), DONE)
        self.controller.states[BRANCH_IDS[0]].snapshot = FakeSnapshot("new-run")
        self.assertEqual(self.controller.state(BRANCH_OVERDUE), STALE)

    def batch(self, paths):
        task = self.controller.begin_batch_upload(paths)
        attempts = self.controller.prepare_upload_batch(task.paths)
        return self.controller.complete_batch_upload(task, attempts)

    def test_batch_match_duplicates_skips_and_single_undo(self):
        first = make_xlsx(self.directory, "01_HKQ003_第一份.xlsx")
        second = make_xlsx(self.directory, "02_hkq003_第二份.xlsx")
        unknown = make_xlsx(self.directory, "个人逾期.xlsx")
        ambiguous = make_xlsx(self.directory, "YXQ007_HKQ003_两个代码.xlsx")
        broken = os.path.join(self.directory, "03_HKQ003_损坏.xlsx")
        with open(broken, "w", encoding="utf-8") as target:
            target.write("不是工作簿")
        outcomes = self.batch([first, unknown, ambiguous, second, broken])
        self.assertEqual(
            [item.status for item in outcomes],
            ["superseded", "skipped", "skipped", "accepted", "skipped"])
        self.assertEqual(outcomes[0].superseded_by, "02_hkq003_第二份.xlsx")
        self.assertEqual(
            self.controller.sources["HKQ003"].filename,
            "02_hkq003_第二份.xlsx")
        self.assertEqual(self.controller.undo_count(), 1)
        self.assertEqual(self.controller.undo(), "批量上传 5 张源表")
        self.assertNotIn("HKQ003", self.controller.sources)
        self.assertFalse(self.controller.can_undo())

    def test_batch_valid_after_invalid_duplicate_still_wins_and_can_undo(self):
        old = self.upload("HKQ003", "旧_HKQ003.xlsx")
        good = make_xlsx(self.directory, "新_HKQ003.xlsx")
        broken = os.path.join(self.directory, "坏_HKQ003.xlsx")
        with open(broken, "w", encoding="utf-8") as target:
            target.write("broken")
        outcomes = self.batch([good, broken])
        self.assertEqual([item.status for item in outcomes],
                         ["replaced", "skipped"])
        self.assertEqual(self.controller.sources["HKQ003"].filename,
                         "新_HKQ003.xlsx")
        self.controller.undo()
        self.assertIs(self.controller.sources["HKQ003"], old)

    def test_cancel_reupload_and_multilevel_undo_keep_versions_monotonic(self):
        first = self.upload("HKQ003", "一_HKQ003.xlsx")
        self.assertEqual(first.version, 1)
        self.assertTrue(self.controller.cancel_source("HKQ003"))
        self.assertNotIn("HKQ003", self.controller.sources)
        second = self.upload("HKQ003", "二_HKQ003.xlsx")
        self.assertEqual(second.version, 2)
        self.controller.undo()
        self.assertNotIn("HKQ003", self.controller.sources)
        self.controller.undo()
        self.assertIs(self.controller.sources["HKQ003"], first)
        third = self.upload("HKQ003", "三_HKQ003.xlsx")
        # 撤销不会倒退计数器，新上传不能复用旧版本号。
        self.assertEqual(third.version, 3)

    def test_pipeline_run_undo_restores_cards_but_keeps_artifacts(self):
        self.upload("HKQ003")
        self.upload("HKQ001")
        personal = BRANCH_IDS[0]
        payload = self.controller.begin(personal)
        snapshot = run_and_save(
            self.controller.registry[personal], payload.sources,
            payload.branch_results, payload.input_refs, self.directory)
        self.controller.complete(payload, snapshot)
        self.assertEqual(self.controller.state(personal), DONE)
        self.assertTrue(os.path.isfile(snapshot.result_path))
        self.assertEqual(self.controller.undo(), "运行 表内个人")
        self.assertEqual(self.controller.state(personal), READY)
        self.assertTrue(os.path.isfile(snapshot.result_path))
        self.assertTrue(os.path.isdir(snapshot.output_dir))

    def test_undo_cancel_restores_previous_result_then_new_upload_stales_it(self):
        self.upload("HKQ003", "原_HKQ003.xlsx")
        self.upload("HKQ001")
        personal = BRANCH_IDS[0]
        payload = self.controller.begin(personal)
        snapshot = run_and_save(
            self.controller.registry[personal], payload.sources,
            payload.branch_results, payload.input_refs, self.directory)
        self.controller.complete(payload, snapshot)
        self.controller.cancel_source("HKQ003")
        self.upload("HKQ003", "临时_HKQ003.xlsx")
        self.controller.undo()
        self.controller.undo()
        self.assertEqual(self.controller.state(personal), DONE)
        source = self.upload("HKQ003", "后来_HKQ003.xlsx")
        self.assertGreater(source.version, 1)
        self.assertEqual(self.controller.state(personal), STALE)

    def test_failed_run_undo_and_busy_rejections(self):
        self.upload("HKQ003")
        self.upload("HKQ001")
        personal = BRANCH_IDS[0]
        self.controller.begin(personal)
        self.controller.fail(personal, "模拟失败")
        self.assertEqual(self.controller.state(personal), FAILED)
        self.controller.undo()
        self.assertEqual(self.controller.state(personal), READY)

        task = self.controller.begin_batch_upload(
            [os.path.join(self.directory, "不存在_HKQ003.xlsx")])
        self.assertTrue(self.controller.is_busy)
        with self.assertRaises(SourceUploadError):
            self.upload("HKQ003")
        with self.assertRaises(SourceUploadError):
            self.controller.cancel_source("HKQ003")
        with self.assertRaises(ValueError):
            self.controller.undo()
        self.assertFalse(self.controller.can_run(personal))
        self.controller.abort_batch_upload()
        self.assertFalse(task is None)

    def test_windows_style_filename_matching(self):
        filename = r"C:\案件 数据\子目录\yxq007_法人 凭证.XLSX"
        self.assertEqual(portable_basename(filename), "yxq007_法人 凭证.XLSX")
        self.assertEqual(
            detect_source_codes(filename, ("YXQ007", "HKQ003")),
            ["YXQ007"])


if __name__ == "__main__":
    unittest.main()
