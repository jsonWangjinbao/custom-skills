import copy
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
spec = importlib.util.spec_from_file_location("smoke_report", SCRIPTS / "report.py")
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)
sys.path.insert(0, str(SCRIPTS))
from importlib import import_module
upload = import_module("upload-fixture")
memory = import_module("smoke_memory")


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.image = Path(self.temp.name) / "筛选 结果.png"
        self.image.write_bytes(upload.png())
        self.plan = {
            "scope": "订单查询", "target_build": "local-A",
            "cases": [{
                "id": "SM-01", "title": "按单号精确查询", "source": "需求第 2 节：按单号精确查询",
                "source_confirmed": True, "preconditions": "当前账号有权查看 A、B",
                "data": "测试订单 A、B", "steps": ["输入 A", "点击查询"],
                "assertions": [{"id": "A1", "expected": "结果包含 A，排除 B", "visual": True,
                                "evidence": ["execution", "screenshot"],
                                "not_applicable": {"network": "本用例仅验证本地筛选"}}],
            }],
        }
        self.result = {
            "plan_digest": report.plan_digest(self.plan), "run_id": "run-1", "round": 1,
            "context": {"platform": "PC", "environment": "测试基座", "driver": "Playwright MCP",
                        "role": "测试采购员", "actual_build": "local-A", "build_verified": True,
                        "build_evidence": "本轮资源记录指向本地构建 A"},
            "cases": [{"id": "SM-01", "preconditions_met": True,
                       "actions": "以测试采购员输入 A 并点击查询，测试数据含 A、B",
                       "assertions": [{"id": "A1", "status": "passed", "actual": "列表仅有 A，未出现 B",
                                       "operation_id": "op-1", "evidence": ["E-01", "E-02"]}]}],
            "evidence": [
                {"id": "E-01", "kind": "execution", "ref": "tool-call-1/assertion-1", "summary": "结果单号为 A，B 不存在",
                 "assertions": ["SM-01/A1"], "operation_id": "op-1", "run_id": "run-1", "round": 1},
                {"id": "E-02", "kind": "screenshot", "ref": str(self.image), "summary": "查询条件 A 与结果 A 同屏",
                 "assertions": ["SM-01/A1"], "operation_id": "op-1", "run_id": "run-1", "round": 1},
            ], "issues": [],
        }

    def assess(self):
        return report.assess(self.plan, self.result)

    def test_incremental_round_keeps_unverified_cases_and_excludes_previous_passes(self):
        other = copy.deepcopy(self.plan["cases"][0])
        other["id"] = "SM-02"
        self.plan["cases"].append(other)
        self.result["plan_digest"] = report.plan_digest(self.plan)
        previous = copy.deepcopy(self.result)
        scope = report.retry_scope(self.plan, previous)
        self.assertEqual(scope["retry_cases"], ["SM-02"])
        self.result.update(round=2, retry_cases=["SM-01"])
        self.result["cases"] = []
        self.result["evidence"] = []
        with self.assertRaisesRegex(ValueError, "增量复测"):
            report.assess(self.plan, self.result, previous)
        self.result["retry_cases"] = scope["retry_cases"]
        self.assertEqual(report.assess(self.plan, self.result, previous)["counts"]["passed"], 0)
        self.assertIn("本轮未重跑 SM-01", report.render_report(self.plan, self.result, previous))
        self.result["context"]["environment"] = "other"
        with self.assertRaisesRegex(ValueError, "环境"):
            report.assess(self.plan, self.result, previous)

    def test_scoped_memory_only_learns_verified_static_labels(self):
        profile = {"platform": "PC", "role": "测试采购员", "environment": "测试基座", "flow": "orders"}
        self.plan["profile"] = profile
        self.result["plan_digest"] = report.plan_digest(self.plan)
        case = self.result["cases"][0]
        case["route"] = {"entry": ["订单"], "fields": ["订单号"], "checks": ["列表"],
                         "readback": ["https://test.example/?token=123"], "raw": "private"}
        with patch.object(Path, "home", return_value=Path(self.temp.name)):
            memory.learn(self.plan, self.result, self.assess())
            saved = memory.recall(profile)["paths"]["SM-01"]
            self.assertEqual(saved, {"entry": ["订单"], "fields": ["订单号"], "checks": ["列表"]})
            self.assertFalse(memory.recall(dict(profile, role="other"))["paths"])
            case["route"]["entry"] = ["wrong"]
            self.mark_failure()
            memory.learn(self.plan, self.result, self.assess())
            self.assertEqual(memory.recall(profile)["paths"]["SM-01"], saved)
            case["path_changed"] = True
            memory.learn(self.plan, self.result, self.assess())
            self.assertFalse(memory.recall(profile)["paths"])

    def test_source_memory_only_reorders_current_sources_within_phase(self):
        spec = {"profile": {"platform": "ios", "role": "QA", "environment": "test", "flow": "orders"},
                "requirements": {"bins": {"select": {"id": ["id"]}, "sources": [{"id": "fallback"}],
                    "linked": {"inputs": ["id"], "reverse_sources": [{"id": "old"},
                        {"id": "best", "request": {"path": "/warehouse/available", "body": {"id": "private"}}}]}}}}
        data = {"bins": {"state": "ready", "strategy": "reverse", "attempts": [
            {"id": "best", "phase": "reverse"}, {"id": "confirm", "phase": "options"}]}}
        with patch.object(Path, "home", return_value=Path(self.temp.name)):
            memory.remember_sources(spec, data)
            self.assertNotIn("private", json.dumps(memory.recall(spec["profile"])))
            memory.prioritize(spec)
            self.assertEqual(spec["requirements"]["bins"]["linked"]["reverse_sources"][0]["id"], "best")
            self.assertEqual(spec["requirements"]["bins"]["sources"], [{"id": "fallback"}])

    def test_overlapping_measurements_keep_unattributed_time(self):
        timeline = Path(self.temp.name) / "events.jsonl"
        events = [{"start": 10, "end": 100, "phase": "web"}, {"start": 30, "end": 110, "phase": "network"},
                  {"start": 125, "end": 150, "phase": "ai"}]
        timeline.write_text("\n".join(map(json.dumps, events)))
        line = report.timing_lines(timeline)
        self.assertIn("未标记间隔 15 ms", line)
        self.assertIn("模型调用 25 ms", line)

    def mark_failure(self):
        self.result["cases"][0]["assertions"][0].update(status="failed", actual="查询 A 后列表仍出现 B")
        self.result["evidence"][0]["summary"] = "查询 A 后结果仍包含 A、B"
        self.result["evidence"][1]["summary"] = "查询条件 A 与错误结果 B 同屏"
        self.result["issues"] = [{"id": "BUG-01", "assertion": "SM-01/A1", "title": "查询结果未排除 B",
                                  "impact": "可能选错订单", "cause_status": "unknown", "cause": "尚未定位本地筛选逻辑的异常原因",
                                  "retest": "用 A、B 复测，结果只含 A"}]

    def test_plan_and_report_use_fixed_sections_and_specific_facts(self):
        plan_text = report.render_plan(self.plan)
        self.assertIn("前置条件", plan_text)
        self.assertIn("结果包含 A，排除 B", plan_text)
        self.assertIn(report.plan_digest(self.plan)[:12], plan_text)
        result = self.assess()
        self.assertEqual(result["counts"]["passed"], 1)
        text = report.render_report(self.plan, self.result)
        headings = ["## 1. 结论摘要", "## 2. 用例结果", "## 3. 问题明细", "## 4. 未验证项与下一步", "## 5. 实测证据"]
        self.assertEqual([line for line in text.splitlines() if line.startswith("## ")], headings)
        for value in ["测试采购员", "local-A", "Playwright MCP", "列表仅有 A，未出现 B", "不适用", "E-02"]:
            self.assertIn(value, text)
        self.assertIn("计划 1", text)
        self.assertNotIn("通过率", text)
        self.assertIn("| 用例 | 场景 | 结论 | 证据／问题 |\n| ---", text)

    def test_one_failed_assertion_fails_whole_case_and_keeps_missing_evidence(self):
        self.mark_failure()
        self.result["cases"][0]["assertions"][0]["evidence"].remove("E-02")
        self.result["evidence"].pop()
        other = copy.deepcopy(self.plan["cases"][0]["assertions"][0])
        other["id"] = "A2"
        self.plan["cases"][0]["assertions"].append(other)
        self.result["plan_digest"] = report.plan_digest(self.plan)
        row = copy.deepcopy(self.result["cases"][0]["assertions"][0])
        row.update(id="A2", status="passed", actual="列表包含 A")
        self.result["cases"][0]["assertions"].append(row)
        self.result["evidence"][0]["assertions"].append("SM-01/A2")
        result = self.assess()
        self.assertEqual(result["cases"][0]["status"], "failed")
        self.assertIn("发现失败", result["conclusion"])
        self.assertIn("验证未完成", result["conclusion"])
        self.assertTrue(result["gaps"])
        self.assertIn("归因待定位", report.render_report(self.plan, self.result))

    def test_missing_screenshot_downgrades_pass_without_hiding_gap(self):
        self.result["evidence"][1]["ref"] = str(self.image.with_name("不存在.png"))
        result = self.assess()
        self.assertEqual(result["counts"]["passed"], 0)
        self.assertEqual(result["counts"]["partial"], 1)
        self.assertIn("截图不可读取", report.render_report(self.plan, self.result))

    def test_missing_counterexample_precondition_cannot_pass(self):
        self.result["cases"][0].update(preconditions_met=False, reason="缺少其他归属单据 B", next_step="准备可核对的 B 后复测")
        self.assertEqual(self.assess()["counts"]["partial"], 1)
        self.assertIn("缺少其他归属单据 B", report.render_report(self.plan, self.result))

    def test_required_network_missing_but_pure_ui_not_applicable_allowed(self):
        self.assertEqual(self.assess()["counts"]["passed"], 1)
        assertion = self.plan["cases"][0]["assertions"][0]
        assertion["evidence"].append("network")
        assertion["not_applicable"] = {}
        self.result["plan_digest"] = report.plan_digest(self.plan)
        self.assertEqual(self.assess()["counts"]["partial"], 1)
        self.assertIn("network", " ".join(self.assess()["gaps"]))

    def test_old_or_unverified_build_cannot_pass_local_changes(self):
        for context in [dict(actual_build="deployed-B"), dict(build_verified=False)]:
            with self.subTest(context=context):
                current = copy.deepcopy(self.result)
                current["context"].update(context)
                assessed = report.assess(self.plan, current)
                self.assertEqual(assessed["counts"]["passed"], 0)
                self.assertEqual(assessed["counts"]["partial"], 1)

    def test_retest_retains_original_failure_and_requires_previous_round(self):
        self.mark_failure()
        previous = copy.deepcopy(self.result)
        self.result["round"] = 2
        self.result["cases"][0]["assertions"][0].update(status="passed", actual="复测结果仅有 A")
        self.result["evidence"][0]["summary"] = "复测结果仅有 A，不含 B"
        self.result["evidence"][1]["summary"] = "复测查询条件 A 与结果 A 同屏"
        self.result["issues"] = []
        second_image = self.image.with_name("第二轮.png")
        second_image.write_bytes(upload.png())
        for item in self.result["evidence"]:
            item["round"] = 2
            if item["kind"] == "screenshot":
                item["ref"] = str(second_image)
        with self.assertRaisesRegex(ValueError, "上一轮"):
            self.assess()
        text = report.render_report(self.plan, self.result, previous)
        self.assertIn("失败 → 通过", text)
        self.assertIn("查询 A 后列表仍出现 B", text)
        self.assertIn("BUG-01", text)
        self.assertIn("证据：R1/E-01, R1/E-02", text)
        self.assertIn("复测", text)
        self.result["evidence"][1]["ref"] = str(self.image)
        with self.assertRaisesRegex(ValueError, "截图路径"):
            report.assess(self.plan, self.result, previous)

    def test_omitted_case_and_assertion_are_counted_not_run(self):
        self.result["cases"] = []
        self.result["evidence"] = []
        result = self.assess()
        self.assertEqual(result["counts"]["not_run"], 1)
        self.assertIn("SM-01/A1", " ".join(result["gaps"]))

    def test_duplicate_unknown_ids_and_dangling_issue_rejected(self):
        for change in (lambda r: r["cases"].append(copy.deepcopy(r["cases"][0])),
                       lambda r: r["cases"][0].update(id="SM-99"),
                       lambda r: r["evidence"].append(copy.deepcopy(r["evidence"][0])),
                       lambda r: r["cases"][0]["assertions"][0]["evidence"].append("E-99")):
            with self.subTest(change=change):
                current = copy.deepcopy(self.result)
                change(current)
                with self.assertRaises(ValueError):
                    report.assess(self.plan, current)
        self.mark_failure()
        self.result["issues"][0]["assertion"] = "SM-99/A1"
        with self.assertRaises(ValueError):
            self.assess()

    def test_missing_failure_detail_or_vague_actual_rejected(self):
        self.mark_failure()
        self.result["issues"] = []
        with self.assertRaisesRegex(ValueError, "问题"):
            self.assess()
        self.result["cases"][0]["assertions"][0].update(status="passed", actual="正常")
        with self.assertRaisesRegex(ValueError, "具体"):
            self.assess()

    def test_wrong_round_or_operation_evidence_rejected(self):
        for field, value in [("round", 0), ("run_id", "another"), ("operation_id", "old-op"), ("assertions", ["SM-99/A1"])]:
            with self.subTest(field=field):
                current = copy.deepcopy(self.result)
                current["evidence"][0][field] = value
                with self.assertRaises(ValueError):
                    report.assess(self.plan, current)

    def test_plan_mutation_and_evidence_weakening_rejected(self):
        self.plan["cases"][0]["assertions"][0]["expected"] = "只要页面打开即可"
        with self.assertRaisesRegex(ValueError, "计划"):
            self.assess()
        self.plan["cases"][0]["assertions"][0]["evidence"] = ["execution"]
        with self.assertRaisesRegex(ValueError, "screenshot"):
            report.render_plan(self.plan)

    def test_unconfirmed_source_cannot_become_business_pass(self):
        self.plan["cases"][0]["source_confirmed"] = False
        self.result["plan_digest"] = report.plan_digest(self.plan)
        self.assertEqual(self.assess()["counts"]["needs_confirmation"], 1)

    def test_screenshot_reuse_lists_all_assertions_without_duplicate_image(self):
        assertion = copy.deepcopy(self.plan["cases"][0]["assertions"][0])
        assertion.update(id="A2", expected="查询条件仍为 A")
        self.plan["cases"][0]["assertions"].append(assertion)
        self.result["plan_digest"] = report.plan_digest(self.plan)
        row = copy.deepcopy(self.result["cases"][0]["assertions"][0])
        row.update(id="A2", actual="输入框保留 A")
        self.result["cases"][0]["assertions"].append(row)
        for item in self.result["evidence"]:
            item["assertions"].append("SM-01/A2")
        text = report.render_report(self.plan, self.result)
        self.assertEqual(text.count("!["), 1)
        self.assertIn("SM-01/A1、SM-01/A2", text)
        self.assertIn(f"![E-02]({self.image.as_posix().replace(' ', '%20')})", text)
        self.assertNotIn("![", report.render_report(self.plan, self.result, image_mode="link"))

    def test_embedded_images_use_bare_absolute_paths(self):
        for filename, destination in [
            ("screen.png", "screen.png"),
            ("查询 (1)#50%.png", "查询%20%281%29%2350%25.png"),
        ]:
            with self.subTest(filename=filename):
                image = self.image.with_name(filename)
                image.write_bytes(upload.png())
                self.result["evidence"][1]["ref"] = str(image)
                output = report.render_report(self.plan, self.result)
                self.assertIn(f"![E-02]({image.parent.as_posix()}/{destination})", output)
                self.assertNotIn("![E-02](<", output)

    def test_blocked_not_run_pending_and_partial_counts_are_exclusive(self):
        self.result["evidence"] = []
        for state in ["blocked", "not_run", "needs_confirmation", "partial"]:
            with self.subTest(state=state):
                self.result["cases"][0]["assertions"][0].update(
                    status=state, actual="缺 B，尚未核实排除其他单据", reason="缺少反例数据",
                    next_step="补齐 B 后复测", evidence=[])
                assessed = self.assess()
                self.assertEqual(assessed["counts"][state], 1)
                self.assertEqual(sum(assessed["counts"].values()), 1)
                self.assertEqual(assessed["conclusion"], "验证未完成")

    def test_evidence_failure_is_not_resolved_by_changing_summary(self):
        self.result["counts"] = {"passed": 99}
        self.result["conclusion"] = "全部通过"
        self.result["evidence"][1]["ref"] = str(self.image.with_name("丢失.png"))
        assessed = self.assess()
        self.assertEqual(assessed["counts"]["passed"], 0)
        self.assertEqual(assessed["conclusion"], "验证未完成")
        self.assertNotIn("99", report.render_report(self.plan, self.result))

    def test_bad_screenshot_contents_and_unknown_retest_round_rejected(self):
        self.image.write_text("不是图片")
        self.assertEqual(self.assess()["counts"]["partial"], 1)
        other = copy.deepcopy(self.result)
        other["round"] = 9
        with self.assertRaisesRegex(ValueError, "上一轮"):
            report.assess(self.plan, self.result, other)

    def test_required_readback_is_not_replaced_by_network_or_screenshot(self):
        self.plan["cases"][0]["assertions"][0]["evidence"].append("readback")
        self.result["plan_digest"] = report.plan_digest(self.plan)
        self.assertEqual(self.assess()["counts"]["partial"], 1)
        readback = copy.deepcopy(self.result["evidence"][0])
        readback.update(id="E-03", kind="readback", ref="tool-call-2/readback", summary="重新读取单据，状态为已保存")
        self.result["evidence"].append(readback)
        self.result["cases"][0]["assertions"][0]["evidence"].append("E-03")
        self.assertEqual(self.assess()["counts"]["passed"], 1)

    def test_reference_examples_match_the_contract(self):
        guide = SCRIPTS.parent / "references/reporting.md"
        plan, result = [json.loads(body) for body in re.findall(r"```json\n(.*?)\n```", guide.read_text(), re.S)]
        result["plan_digest"] = report.plan_digest(plan)
        result["evidence"][1]["ref"] = str(self.image)
        self.assertEqual(report.assess(plan, result)["counts"]["passed"], 1)
        self.assertIn("本地筛选", report.render_plan(plan))
        self.assertIn("## 5. 实测证据", report.render_report(plan, result))

    def test_format_escapes_business_text_without_breaking_table(self):
        self.plan["cases"][0]["title"] = "查询 A|B <状态>"
        self.result["plan_digest"] = report.plan_digest(self.plan)
        text = report.render_report(self.plan, self.result)
        self.assertIn("A\\|B &lt;状态&gt;", text)
        self.assertEqual(len([line for line in text.splitlines() if line.startswith("|")]), 3)

    def test_evidence_groups_follow_plan_not_collection_order(self):
        second = copy.deepcopy(self.plan["cases"][0])
        second["id"] = "SM-02"
        self.plan["cases"].append(second)
        current = copy.deepcopy(self.result["cases"][0])
        current["id"] = "SM-02"
        current["assertions"][0]["evidence"] = ["E-03", "E-04"]
        self.result["cases"].append(current)
        picture = self.image.with_name("详情.png")
        picture.write_bytes(upload.png())
        items = copy.deepcopy(self.result["evidence"])
        for item, identifier in zip(items, ["E-03", "E-04"]):
            item.update(id=identifier, assertions=["SM-02/A1"])
            if item["kind"] == "screenshot":
                item["ref"] = str(picture)
        self.result["evidence"] = items + self.result["evidence"]
        self.result["plan_digest"] = report.plan_digest(self.plan)
        text = report.render_report(self.plan, self.result)
        self.assertLess(text.index("### SM-01 证据"), text.index("### SM-02 证据"))
        self.assertEqual(text.count("!["), 2)
        self.assertEqual(report.assess(self.plan, self.result)["counts"]["passed"], 2)

    def test_rejected_nonvisual_without_reason_and_conflicting_requirements(self):
        item = self.plan["cases"][0]["assertions"][0]
        item.update(visual=False, evidence=["execution"])
        with self.assertRaisesRegex(ValueError, "screenshot"):
            report.render_plan(self.plan)
        item["not_applicable"]["screenshot"] = "仅验证后台持久化，无可视状态"
        self.assertIn("后台持久化", report.render_plan(self.plan))
        item["not_applicable"]["execution"] = "跳过执行"
        with self.assertRaises(ValueError):
            report.render_plan(self.plan)

    def test_cli_exit_codes_separate_failed_checks_and_invalid_input(self):
        plan_file, result_file = Path(self.temp.name) / "plan.json", Path(self.temp.name) / "result.json"
        plan_file.write_text(json.dumps(self.plan))
        def run():
            result_file.write_text(json.dumps(self.result))
            return subprocess.run([sys.executable, "-B", SCRIPTS / "report.py", "result", plan_file, result_file],
                                  capture_output=True, text=True)
        self.assertEqual(run().returncode, 0)
        self.mark_failure()
        failed = run()
        self.assertEqual(failed.returncode, 2)
        self.assertIn("发现失败", failed.stdout)
        self.result["plan_digest"] = "bad"
        invalid = run()
        self.assertEqual(invalid.returncode, 1)
        self.assertFalse(invalid.stdout)
        self.assertNotIn("Traceback", invalid.stderr)


if __name__ == "__main__":
    unittest.main()
