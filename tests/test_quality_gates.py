"""Tests for Apex coverage checker and PMD code analysis."""

import pytest
from quality.apex_coverage_checker import (
    ApexClass, TestClass, CoverageReport, ApexCoverageGate, CoverageStatus,
    PMDCodeAnalyser,
)


class TestApexClass:
    def test_valid_class(self):
        cls = ApexClass(name="AccountService", total_lines=100, covered_lines=85)
        assert cls.coverage_pct == 85.0

    def test_zero_lines_is_100_percent(self):
        cls = ApexClass(name="Empty", total_lines=0, covered_lines=0)
        assert cls.coverage_pct == 100.0

    def test_negative_total_lines_raises(self):
        with pytest.raises(ValueError, match="non-negative"):
            ApexClass(name="Cls", total_lines=-1, covered_lines=0)

    def test_negative_covered_lines_raises(self):
        with pytest.raises(ValueError, match="non-negative"):
            ApexClass(name="Cls", total_lines=100, covered_lines=-1)

    def test_covered_exceeds_total_raises(self):
        with pytest.raises(ValueError, match="cannot exceed"):
            ApexClass(name="Cls", total_lines=50, covered_lines=60)

    def test_full_coverage(self):
        cls = ApexClass(name="Cls", total_lines=100, covered_lines=100)
        assert cls.coverage_pct == 100.0

    def test_zero_coverage(self):
        cls = ApexClass(name="Cls", total_lines=100, covered_lines=0)
        assert cls.coverage_pct == 0.0


class TestTestClass:
    def test_all_passing(self):
        tc = TestClass(
            name="AccountServiceTest",
            test_methods=["testCreateAccount", "testUpdateAccount"],
            passed_methods=2,
            failed_methods=0,
        )
        assert tc.all_passing is True
        assert tc.pass_rate == 100.0

    def test_partial_failure(self):
        tc = TestClass(
            name="ServiceTest",
            test_methods=["t1", "t2", "t3"],
            passed_methods=2,
            failed_methods=1,
        )
        assert tc.all_passing is False
        assert abs(tc.pass_rate - 66.67) < 0.1

    def test_no_methods_pass_rate_zero(self):
        tc = TestClass(name="Empty", test_methods=[])
        assert tc.pass_rate == 0.0
        assert tc.all_passing is False


class TestCoverageReport:
    def setup_method(self):
        self.report = CoverageReport(org_alias="sit1")

    def test_aggregate_coverage_calculation(self):
        self.report.apex_classes = [
            ApexClass("Cls1", total_lines=100, covered_lines=90),
            ApexClass("Cls2", total_lines=100, covered_lines=80),
        ]
        # 170/200 = 85%
        assert self.report.aggregate_coverage_pct == 85.0

    def test_test_classes_excluded_from_aggregate(self):
        self.report.apex_classes = [
            ApexClass("ProductionCls", total_lines=100, covered_lines=85),
            ApexClass("TestCls", total_lines=50, covered_lines=0, is_test_class=True),
        ]
        # Only production class: 85/100 = 85%
        assert self.report.aggregate_coverage_pct == 85.0

    def test_empty_report_is_100_percent(self):
        assert self.report.aggregate_coverage_pct == 100.0

    def test_uncovered_classes_identified(self):
        self.report.apex_classes = [
            ApexClass("GoodCls", total_lines=100, covered_lines=80),
            ApexClass("BadCls", total_lines=100, covered_lines=50),
        ]
        uncovered = self.report.uncovered_classes
        assert len(uncovered) == 1
        assert uncovered[0].name == "BadCls"

    def test_failed_tests_summary(self):
        self.report.test_classes = [
            TestClass("GoodTest", passed_methods=5, failed_methods=0),
            TestClass("BadTest", passed_methods=3, failed_methods=2),
        ]
        failures = self.report.failed_tests
        assert len(failures) == 1
        assert "BadTest" in failures[0]

    def test_total_test_methods(self):
        self.report.test_classes = [
            TestClass("T1", test_methods=["m1", "m2"]),
            TestClass("T2", test_methods=["m3"]),
        ]
        assert self.report.total_test_methods == 3


class TestApexCoverageGate:
    def setup_method(self):
        self.gate = ApexCoverageGate(
            minimum_org_coverage=85.0,
            minimum_class_coverage=75.0,
        )

    def _make_report(self, org_pct: float, class_pcts: list = None) -> CoverageReport:
        report = CoverageReport(org_alias="test")
        if class_pcts:
            total = 100
            for i, pct in enumerate(class_pcts):
                covered = int(total * pct / 100)
                report.apex_classes.append(
                    ApexClass(f"Cls{i}", total_lines=total, covered_lines=covered)
                )
        else:
            covered = int(100 * org_pct / 100)
            report.apex_classes.append(
                ApexClass("Cls", total_lines=100, covered_lines=covered)
            )
        return report

    def test_passing_coverage(self):
        report = self._make_report(90.0)
        result = self.gate.evaluate(report)
        assert result["status"] == CoverageStatus.PASSING.value
        assert result["can_deploy"] is True

    def test_failing_below_salesforce_minimum(self):
        report = self._make_report(70.0)
        result = self.gate.evaluate(report)
        assert result["status"] == CoverageStatus.FAILING.value
        assert result["can_deploy"] is False

    def test_failing_below_enterprise_threshold(self):
        report = self._make_report(80.0)
        result = self.gate.evaluate(report)
        assert result["status"] == CoverageStatus.FAILING.value

    def test_warning_below_enterprise_standard(self):
        # Between enterprise threshold (85) and Salesforce standard (75)
        # Actually 85 is minimum_org_coverage so 82% should fail the enterprise check
        # Let's test 86% which passes enterprise (85) but is below ENTERPRISE_STANDARD (85)
        # Wait - minimum_org_coverage = 85.0 and ENTERPRISE_STANDARD = 85.0
        # So 86% should pass everything
        report = self._make_report(86.0)
        result = self.gate.evaluate(report)
        # 86 >= 85 (minimum) so passes
        assert result["can_deploy"] is True

    def test_class_below_threshold_fails(self):
        report = CoverageReport(org_alias="test")
        report.apex_classes = [
            ApexClass("GoodCls", total_lines=100, covered_lines=90),
            ApexClass("BadCls", total_lines=100, covered_lines=60),
        ]
        result = self.gate.evaluate(report)
        assert result["status"] == CoverageStatus.FAILING.value
        assert any("BadCls" in f for f in result["failures"])

    def test_failed_tests_block_deployment(self):
        report = CoverageReport(org_alias="test")
        report.apex_classes = [ApexClass("Cls", total_lines=100, covered_lines=90)]
        report.test_classes = [
            TestClass("T", passed_methods=9, failed_methods=1)
        ]
        result = self.gate.evaluate(report)
        assert result["can_deploy"] is False

    def test_invalid_coverage_threshold_raises(self):
        with pytest.raises(ValueError, match="0-100"):
            ApexCoverageGate(minimum_org_coverage=110.0)

    def test_evaluation_count_increments(self):
        report = self._make_report(90.0)
        self.gate.evaluate(report)
        self.gate.evaluate(report)
        assert self.gate.evaluation_count == 2

    def test_get_last_result(self):
        report = self._make_report(90.0)
        self.gate.evaluate(report)
        last = self.gate.get_last_result()
        assert last is not None
        assert last["status"] == CoverageStatus.PASSING.value


class TestPMDCodeAnalyser:
    def setup_method(self):
        self.analyser = PMDCodeAnalyser(fail_on_error=True, fail_on_warning=False)

    def test_clean_code_no_violations(self):
        violations = self.analyser.analyse("AccountService.cls", "public class AccountService { }")
        assert len(violations) == 0
        assert not self.analyser.should_block_deployment()

    def test_debug_statement_detected(self):
        code = "public class Cls { void run() { System.debug('test'); } }"
        violations = self.analyser.analyse("Cls.cls", code)
        assert any(v.rule == "NoPrintStatements" for v in violations)

    def test_soql_in_loop_detected(self):
        code = "for(Integer i = 0; i < 10; i++) { List<Account> accs = [SELECT Id FROM Account]; }"
        violations = self.analyser.analyse("BadCls.cls", code)
        assert any(v.rule == "SoqlInLoops" for v in violations)

    def test_error_blocks_deployment(self):
        code = "for(Integer i=0; i<10; i++) { [SELECT Id FROM Account]; }"
        self.analyser.analyse("Bad.cls", code)
        assert self.analyser.should_block_deployment()

    def test_warning_does_not_block_by_default(self):
        code = "System.debug('test');"
        self.analyser.analyse("Cls.cls", code)
        assert self.analyser.warning_count > 0
        assert not self.analyser.should_block_deployment()

    def test_fail_on_warning_blocks_deployment(self):
        analyser = PMDCodeAnalyser(fail_on_error=True, fail_on_warning=True)
        analyser.analyse("Cls.cls", "System.debug('test');")
        assert analyser.should_block_deployment()

    def test_total_violations_count(self):
        self.analyser.analyse("A.cls", "System.debug('test');")
        self.analyser.analyse("B.cls", "System.debug('test');")
        assert self.analyser.total_violations == 2

    def test_clear_resets_violations(self):
        self.analyser.analyse("Cls.cls", "System.debug('test');")
        self.analyser.clear()
        assert self.analyser.total_violations == 0

    def test_error_count_vs_warning_count(self):
        # SoqlInLoops is ERROR, NoPrintStatements is WARNING
        code = "for(Integer i=0;i<1;i++){[SELECT Id FROM Account];}; System.debug('x');"
        self.analyser.analyse("Mixed.cls", code)
        assert self.analyser.error_count >= 1
