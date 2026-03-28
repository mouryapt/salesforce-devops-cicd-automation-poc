"""
Apex Test Coverage Checker
Enforces Salesforce's minimum 75% Apex test coverage requirement and
implements quality gates with configurable coverage thresholds.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Dict, Optional
from enum import Enum


class CoverageStatus(Enum):
    PASSING = "passing"
    FAILING = "failing"
    WARNING = "warning"


@dataclass
class ApexClass:
    name: str
    total_lines: int
    covered_lines: int
    is_test_class: bool = False

    def __post_init__(self):
        if self.total_lines < 0:
            raise ValueError("total_lines must be non-negative")
        if self.covered_lines < 0:
            raise ValueError("covered_lines must be non-negative")
        if self.covered_lines > self.total_lines:
            raise ValueError(
                f"covered_lines ({self.covered_lines}) cannot exceed total_lines ({self.total_lines})"
            )

    @property
    def coverage_pct(self) -> float:
        if self.total_lines == 0:
            return 100.0
        return (self.covered_lines / self.total_lines) * 100.0


@dataclass
class TestClass:
    name: str
    test_methods: List[str] = field(default_factory=list)
    passed_methods: int = 0
    failed_methods: int = 0
    total_assertions: int = 0

    @property
    def pass_rate(self) -> float:
        total = self.passed_methods + self.failed_methods
        if total == 0:
            return 0.0
        return (self.passed_methods / total) * 100.0

    @property
    def all_passing(self) -> bool:
        return self.failed_methods == 0 and self.passed_methods > 0


@dataclass
class CoverageReport:
    org_alias: str
    apex_classes: List[ApexClass] = field(default_factory=list)
    test_classes: List[TestClass] = field(default_factory=list)

    @property
    def aggregate_coverage_pct(self) -> float:
        non_test_classes = [c for c in self.apex_classes if not c.is_test_class]
        if not non_test_classes:
            return 100.0
        total_lines = sum(c.total_lines for c in non_test_classes)
        total_covered = sum(c.covered_lines for c in non_test_classes)
        if total_lines == 0:
            return 100.0
        return (total_covered / total_lines) * 100.0

    @property
    def uncovered_classes(self) -> List[ApexClass]:
        return [c for c in self.apex_classes if not c.is_test_class and c.coverage_pct < 75.0]

    @property
    def total_test_methods(self) -> int:
        return sum(len(tc.test_methods) for tc in self.test_classes)

    @property
    def failed_tests(self) -> List[str]:
        failures = []
        for tc in self.test_classes:
            if tc.failed_methods > 0:
                failures.append(f"{tc.name}: {tc.failed_methods} failed")
        return failures


class ApexCoverageGate:
    """
    Enforces Apex test coverage quality gates for deployment.
    Salesforce minimum: 75% — enterprise standard: 85%+
    """

    SALESFORCE_MINIMUM = 75.0
    ENTERPRISE_STANDARD = 85.0

    def __init__(
        self,
        minimum_org_coverage: float = 85.0,
        minimum_class_coverage: float = 75.0,
        require_all_tests_pass: bool = True,
        exclude_test_classes: bool = True,
    ):
        if not (0 <= minimum_org_coverage <= 100):
            raise ValueError(f"minimum_org_coverage must be 0-100, got {minimum_org_coverage}")
        if not (0 <= minimum_class_coverage <= 100):
            raise ValueError(f"minimum_class_coverage must be 0-100, got {minimum_class_coverage}")

        self.minimum_org_coverage = minimum_org_coverage
        self.minimum_class_coverage = minimum_class_coverage
        self.require_all_tests_pass = require_all_tests_pass
        self.exclude_test_classes = exclude_test_classes
        self._gate_results: List[Dict] = []

    def evaluate(self, report: CoverageReport) -> Dict:
        failures: List[str] = []
        warnings: List[str] = []

        # Org-level coverage check
        org_coverage = report.aggregate_coverage_pct
        if org_coverage < self.SALESFORCE_MINIMUM:
            failures.append(
                f"Org coverage {org_coverage:.1f}% is below Salesforce minimum {self.SALESFORCE_MINIMUM}%"
            )
        elif org_coverage < self.minimum_org_coverage:
            failures.append(
                f"Org coverage {org_coverage:.1f}% is below enterprise threshold {self.minimum_org_coverage}%"
            )
        elif org_coverage < self.ENTERPRISE_STANDARD:
            warnings.append(
                f"Org coverage {org_coverage:.1f}% is below recommended standard {self.ENTERPRISE_STANDARD}%"
            )

        # Class-level coverage check
        for apex_class in report.apex_classes:
            if apex_class.is_test_class and self.exclude_test_classes:
                continue
            if apex_class.coverage_pct < self.minimum_class_coverage:
                failures.append(
                    f"Class '{apex_class.name}' coverage {apex_class.coverage_pct:.1f}% "
                    f"below threshold {self.minimum_class_coverage}%"
                )

        # Test pass check
        if self.require_all_tests_pass and report.failed_tests:
            for failure in report.failed_tests:
                failures.append(f"Test failure: {failure}")

        status = CoverageStatus.FAILING if failures else (
            CoverageStatus.WARNING if warnings else CoverageStatus.PASSING
        )

        result = {
            "status": status.value,
            "org_coverage_pct": org_coverage,
            "failures": failures,
            "warnings": warnings,
            "can_deploy": status != CoverageStatus.FAILING,
        }
        self._gate_results.append(result)
        return result

    def get_last_result(self) -> Optional[Dict]:
        return self._gate_results[-1] if self._gate_results else None

    @property
    def evaluation_count(self) -> int:
        return len(self._gate_results)


class PMDCodeAnalyser:
    """
    Simulates PMD/SFDX Scanner static code analysis for Apex.
    Checks for common anti-patterns and code quality issues.
    """

    class Severity(Enum):
        ERROR = 1
        WARNING = 2
        INFO = 3

    @dataclass
    class Violation:
        rule: str
        severity: "PMDCodeAnalyser.Severity"
        file: str
        line: int
        message: str

    RULES = {
        "NoPrintStatements": (
            "Severity.WARNING",
            r"System\.debug",
            "Avoid System.debug statements in production code",
        ),
        "EmptyIfStmt": (
            "Severity.ERROR",
            r"if\s*\([^)]+\)\s*\{\s*\}",
            "Empty if statement detected",
        ),
        "UnusedVariables": (
            "Severity.WARNING",
            r"(?:Integer|String|Boolean)\s+\w+\s*;(?:\s*//.*)?$",
            "Potentially unused variable declaration",
        ),
        "SoqlInLoops": (
            "Severity.ERROR",
            r"for\s*\([^)]+\)\s*\{[^}]*\[SELECT",
            "SOQL inside loop detected — governor limit risk",
        ),
        "DmlInLoops": (
            "Severity.ERROR",
            r"for\s*\([^)]+\)\s*\{[^}]*(?:insert|update|delete)\s+",
            "DML inside loop detected — governor limit risk",
        ),
    }

    def __init__(self, fail_on_error: bool = True, fail_on_warning: bool = False):
        self.fail_on_error = fail_on_error
        self.fail_on_warning = fail_on_warning
        self._violations: List[PMDCodeAnalyser.Violation] = []

    def analyse(self, file_path: str, content: str) -> List["PMDCodeAnalyser.Violation"]:
        import re
        new_violations = []
        for rule_name, (severity_str, pattern, message) in self.RULES.items():
            for i, line in enumerate(content.splitlines(), 1):
                if re.search(pattern, line, re.IGNORECASE):
                    sev = (
                        self.Severity.ERROR if "ERROR" in severity_str
                        else self.Severity.WARNING if "WARNING" in severity_str
                        else self.Severity.INFO
                    )
                    v = self.Violation(
                        rule=rule_name, severity=sev, file=file_path, line=i, message=message
                    )
                    new_violations.append(v)
                    self._violations.append(v)
        return new_violations

    def should_block_deployment(self) -> bool:
        if self.fail_on_error and any(v.severity == self.Severity.ERROR for v in self._violations):
            return True
        if self.fail_on_warning and any(v.severity == self.Severity.WARNING for v in self._violations):
            return True
        return False

    @property
    def error_count(self) -> int:
        return sum(1 for v in self._violations if v.severity == self.Severity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for v in self._violations if v.severity == self.Severity.WARNING)

    @property
    def total_violations(self) -> int:
        return len(self._violations)

    def clear(self) -> None:
        self._violations.clear()
