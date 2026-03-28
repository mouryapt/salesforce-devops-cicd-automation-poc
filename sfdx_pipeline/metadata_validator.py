"""
Salesforce Metadata Validator
Validates Salesforce metadata packages before deployment — simulating SFDX metadata validation
and Copado pre-deployment checks.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Dict
import re


class MetadataType(Enum):
    APEX_CLASS = "ApexClass"
    APEX_TRIGGER = "ApexTrigger"
    FLOW = "Flow"
    CUSTOM_OBJECT = "CustomObject"
    CUSTOM_FIELD = "CustomField"
    VALIDATION_RULE = "ValidationRule"
    PROFILE = "Profile"
    PERMISSION_SET = "PermissionSet"
    WORKFLOW = "Workflow"
    LAYOUT = "Layout"
    LWCCOMPONENT = "LightningComponentBundle"
    AURA_COMPONENT = "AuraDefinitionBundle"


class ValidationStatus(Enum):
    PASSED = "passed"
    FAILED = "failed"
    WARNING = "warning"
    SKIPPED = "skipped"


@dataclass
class MetadataComponent:
    name: str
    metadata_type: MetadataType
    api_version: float
    content: str = ""
    last_modified_by: str = ""
    last_modified_date: str = ""

    def __post_init__(self):
        if not self.name:
            raise ValueError("Metadata component name cannot be empty")
        if self.api_version < 40.0:
            raise ValueError(f"API version {self.api_version} is below minimum supported version 40.0")


@dataclass
class ValidationResult:
    component: MetadataComponent
    status: ValidationStatus
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return self.status in (ValidationStatus.PASSED, ValidationStatus.WARNING)


@dataclass
class PackageManifest:
    api_version: float
    components: List[MetadataComponent] = field(default_factory=list)
    description: str = ""

    def add_component(self, component: MetadataComponent) -> None:
        self.components.append(component)

    def component_count_by_type(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for comp in self.components:
            key = comp.metadata_type.value
            counts[key] = counts.get(key, 0) + 1
        return counts

    def get_components_by_type(self, metadata_type: MetadataType) -> List[MetadataComponent]:
        return [c for c in self.components if c.metadata_type == metadata_type]


class MetadataValidator:
    """Validates Salesforce metadata packages before deployment."""

    MIN_API_VERSION = 40.0
    MAX_APEX_CLASS_SIZE_KB = 1024  # 1MB limit
    FORBIDDEN_PATTERNS = [
        r"System\.debug\s*\(",       # No debug statements in production code
        r"TODO:|FIXME:|HACK:",       # No unresolved comments
    ]
    REQUIRED_APEX_ANNOTATIONS = ["@isTest"]  # Test classes must have @isTest

    def __init__(self, target_org: str = "production"):
        self.target_org = target_org
        self._validation_results: List[ValidationResult] = []

    def validate_component(self, component: MetadataComponent) -> ValidationResult:
        errors: List[str] = []
        warnings: List[str] = []

        # API version check
        if component.api_version < self.MIN_API_VERSION:
            errors.append(
                f"API version {component.api_version} below minimum {self.MIN_API_VERSION}"
            )

        # Type-specific validations
        if component.metadata_type == MetadataType.APEX_CLASS:
            errors_, warnings_ = self._validate_apex_class(component)
            errors.extend(errors_)
            warnings.extend(warnings_)
        elif component.metadata_type == MetadataType.FLOW:
            errors_, warnings_ = self._validate_flow(component)
            errors.extend(errors_)
            warnings.extend(warnings_)
        elif component.metadata_type in (MetadataType.PROFILE, MetadataType.PERMISSION_SET):
            errors_, warnings_ = self._validate_access_control(component)
            errors.extend(errors_)
            warnings.extend(warnings_)

        status = ValidationStatus.FAILED if errors else (
            ValidationStatus.WARNING if warnings else ValidationStatus.PASSED
        )
        result = ValidationResult(component=component, status=status, errors=errors, warnings=warnings)
        self._validation_results.append(result)
        return result

    def _validate_apex_class(self, component: MetadataComponent) -> tuple[List[str], List[str]]:
        errors: List[str] = []
        warnings: List[str] = []

        # Check for forbidden patterns
        for pattern in self.FORBIDDEN_PATTERNS:
            if re.search(pattern, component.content, re.IGNORECASE):
                warnings.append(f"Forbidden pattern found: {pattern}")

        # Check class size
        size_kb = len(component.content.encode()) / 1024
        if size_kb > self.MAX_APEX_CLASS_SIZE_KB:
            errors.append(f"Apex class size {size_kb:.1f}KB exceeds limit {self.MAX_APEX_CLASS_SIZE_KB}KB")

        # Warn if no test methods found and class looks like it needs tests
        if "class " in component.content and "@isTest" not in component.content:
            if "public" in component.content and "class" in component.content:
                warnings.append("Non-test Apex class detected — ensure corresponding test class exists")

        return errors, warnings

    def _validate_flow(self, component: MetadataComponent) -> tuple[List[str], List[str]]:
        errors: List[str] = []
        warnings: List[str] = []

        if "Active" not in component.content and self.target_org == "production":
            warnings.append("Flow may not be active — verify status before deployment to production")

        return errors, warnings

    def _validate_access_control(self, component: MetadataComponent) -> tuple[List[str], List[str]]:
        errors: List[str] = []
        warnings: List[str] = []

        if "System Administrator" in component.name and self.target_org == "production":
            warnings.append("Modifying System Administrator profile — ensure changes are reviewed by security team")

        return errors, warnings

    def validate_package(self, manifest: PackageManifest) -> List[ValidationResult]:
        results = []
        for component in manifest.components:
            result = self.validate_component(component)
            results.append(result)
        return results

    def get_validation_summary(self) -> Dict[str, int]:
        summary = {status.value: 0 for status in ValidationStatus}
        for result in self._validation_results:
            summary[result.status.value] += 1
        return summary

    def has_blocking_errors(self) -> bool:
        return any(r.status == ValidationStatus.FAILED for r in self._validation_results)


class DestructiveChangeValidator:
    """Validates destructive changes to prevent accidental data loss."""

    HIGH_RISK_TYPES = {
        MetadataType.CUSTOM_OBJECT,
        MetadataType.CUSTOM_FIELD,
        MetadataType.PROFILE,
    }

    def __init__(self, require_approval: bool = True):
        self.require_approval = require_approval
        self._pending_destructive: List[MetadataComponent] = []

    def register_destructive_change(self, component: MetadataComponent) -> None:
        self._pending_destructive.append(component)

    def validate_destructive_changes(self) -> List[str]:
        issues: List[str] = []
        for component in self._pending_destructive:
            if component.metadata_type in self.HIGH_RISK_TYPES:
                if self.require_approval:
                    issues.append(
                        f"HIGH RISK: Destructive change to {component.metadata_type.value} "
                        f"'{component.name}' requires explicit approval"
                    )
                else:
                    issues.append(
                        f"WARNING: Destructive change to {component.metadata_type.value} "
                        f"'{component.name}' — ensure data backup completed"
                    )
        return issues

    @property
    def pending_count(self) -> int:
        return len(self._pending_destructive)

    def clear_pending(self) -> None:
        self._pending_destructive.clear()
