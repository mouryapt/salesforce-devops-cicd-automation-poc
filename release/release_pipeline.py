"""
Salesforce Release Pipeline
End-to-end release orchestration across sandbox hierarchy.
Integrates metadata validation, Apex coverage gates, and deployment sequencing.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Dict
import time


class ReleaseStatus(Enum):
    DRAFT = "draft"
    VALIDATING = "validating"
    READY = "ready"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"


class ReleaseType(Enum):
    FEATURE = "feature"
    HOTFIX = "hotfix"
    MAINTENANCE = "maintenance"
    MAJOR = "major"


@dataclass
class ReleaseStage:
    name: str
    target_org: str
    test_level: str = "RunLocalTests"
    is_gate: bool = False          # Gate stages block if previous fails
    approval_required: bool = False
    status: ReleaseStatus = ReleaseStatus.DRAFT
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    notes: str = ""

    @property
    def duration(self) -> Optional[float]:
        if self.started_at and self.completed_at:
            return self.completed_at - self.started_at
        return None


@dataclass
class Release:
    version: str
    release_type: ReleaseType
    description: str
    stages: List[ReleaseStage] = field(default_factory=list)
    package_versions: List[str] = field(default_factory=list)
    status: ReleaseStatus = ReleaseStatus.DRAFT
    created_at: float = field(default_factory=time.time)
    created_by: str = ""
    jira_ticket: str = ""

    def __post_init__(self):
        if not self.version:
            raise ValueError("Release version cannot be empty")

    def add_stage(self, stage: ReleaseStage) -> None:
        self.stages.append(stage)

    def get_stage(self, name: str) -> Optional[ReleaseStage]:
        for stage in self.stages:
            if stage.name == name:
                return stage
        return None

    @property
    def completed_stages(self) -> List[ReleaseStage]:
        return [s for s in self.stages if s.status == ReleaseStatus.COMPLETED]

    @property
    def failed_stages(self) -> List[ReleaseStage]:
        return [s for s in self.stages if s.status == ReleaseStatus.FAILED]

    @property
    def progress_pct(self) -> float:
        if not self.stages:
            return 0.0
        return (len(self.completed_stages) / len(self.stages)) * 100.0


class ReleasePipeline:
    """
    Orchestrates the full Salesforce release lifecycle.
    Enforces stage gates, approval workflows, and rollback capabilities.
    """

    def __init__(self, pipeline_name: str):
        self.pipeline_name = pipeline_name
        self._releases: Dict[str, Release] = {}
        self._active_release: Optional[str] = None
        self._execution_log: List[Dict] = []

    def create_release(
        self,
        version: str,
        release_type: ReleaseType,
        description: str,
        created_by: str = "",
        jira_ticket: str = "",
    ) -> Release:
        if version in self._releases:
            raise ValueError(f"Release '{version}' already exists")

        release = Release(
            version=version,
            release_type=release_type,
            description=description,
            created_by=created_by,
            jira_ticket=jira_ticket,
        )
        self._releases[version] = release
        return release

    def add_standard_stages(self, release: Release, sandbox_hierarchy: List[str]) -> None:
        for i, org_alias in enumerate(sandbox_hierarchy):
            is_production = i == len(sandbox_hierarchy) - 1
            stage = ReleaseStage(
                name=org_alias,
                target_org=org_alias,
                test_level="RunAllTestsInOrg" if is_production else "RunLocalTests",
                is_gate=True,
                approval_required=is_production,
            )
            release.add_stage(stage)

    def promote_stage(self, release_version: str, stage_name: str) -> ReleaseStage:
        release = self._releases.get(release_version)
        if not release:
            raise ValueError(f"Release '{release_version}' not found")

        stage = release.get_stage(stage_name)
        if not stage:
            raise ValueError(f"Stage '{stage_name}' not found in release '{release_version}'")

        if stage.status != ReleaseStatus.DRAFT and stage.status != ReleaseStatus.READY:
            raise ValueError(
                f"Stage '{stage_name}' cannot be promoted — current status: {stage.status.value}"
            )

        # Check previous gate stages
        stage_idx = release.stages.index(stage)
        if stage_idx > 0:
            prev_stage = release.stages[stage_idx - 1]
            if prev_stage.is_gate and prev_stage.status != ReleaseStatus.COMPLETED:
                raise ValueError(
                    f"Gate stage '{prev_stage.name}' must complete before promoting to '{stage_name}'"
                )

        # Check approval requirements
        if stage.approval_required:
            raise ValueError(
                f"Stage '{stage_name}' requires explicit approval before promotion"
            )

        stage.status = ReleaseStatus.IN_PROGRESS
        stage.started_at = time.time()

        self._execution_log.append({
            "release": release_version,
            "stage": stage_name,
            "action": "promote",
            "timestamp": time.time(),
        })

        # Simulate execution
        stage.status = ReleaseStatus.COMPLETED
        stage.completed_at = time.time()

        # Update release status
        if all(s.status == ReleaseStatus.COMPLETED for s in release.stages):
            release.status = ReleaseStatus.COMPLETED
        elif release.status == ReleaseStatus.DRAFT:
            release.status = ReleaseStatus.IN_PROGRESS

        return stage

    def approve_and_promote(
        self, release_version: str, stage_name: str, approved_by: str
    ) -> ReleaseStage:
        release = self._releases.get(release_version)
        if not release:
            raise ValueError(f"Release '{release_version}' not found")

        stage = release.get_stage(stage_name)
        if not stage:
            raise ValueError(f"Stage '{stage_name}' not found")

        if not stage.approval_required:
            raise ValueError(f"Stage '{stage_name}' does not require approval")

        # Mark approval and execute
        stage.approval_required = False
        stage.notes = f"Approved by: {approved_by}"
        return self.promote_stage(release_version, stage_name)

    def fail_stage(self, release_version: str, stage_name: str, reason: str) -> None:
        release = self._releases.get(release_version)
        if not release:
            raise ValueError(f"Release '{release_version}' not found")

        stage = release.get_stage(stage_name)
        if not stage:
            raise ValueError(f"Stage '{stage_name}' not found")

        stage.status = ReleaseStatus.FAILED
        stage.notes = reason
        stage.completed_at = time.time()

        # Block subsequent gate stages
        stage_idx = release.stages.index(stage)
        for subsequent_stage in release.stages[stage_idx + 1:]:
            if subsequent_stage.is_gate:
                subsequent_stage.status = ReleaseStatus.BLOCKED
                subsequent_stage.notes = f"Blocked due to failure in '{stage_name}'"

        release.status = ReleaseStatus.FAILED

    def get_release_report(self, release_version: str) -> Dict:
        release = self._releases.get(release_version)
        if not release:
            raise ValueError(f"Release '{release_version}' not found")

        return {
            "version": release.version,
            "type": release.release_type.value,
            "status": release.status.value,
            "progress_pct": release.progress_pct,
            "total_stages": len(release.stages),
            "completed_stages": len(release.completed_stages),
            "failed_stages": len(release.failed_stages),
            "jira_ticket": release.jira_ticket,
        }

    @property
    def total_releases(self) -> int:
        return len(self._releases)

    def get_release(self, version: str) -> Optional[Release]:
        return self._releases.get(version)


class RollbackManager:
    """Manages automated rollback procedures for failed deployments."""

    def __init__(self):
        self._rollback_points: Dict[str, Dict] = {}  # org -> last known good state
        self._rollback_history: List[Dict] = []

    def register_rollback_point(
        self, org_alias: str, package_version: str, component_snapshot: List[str]
    ) -> None:
        self._rollback_points[org_alias] = {
            "package_version": package_version,
            "components": component_snapshot,
            "registered_at": time.time(),
        }

    def execute_rollback(self, org_alias: str, reason: str = "") -> Dict:
        if org_alias not in self._rollback_points:
            raise ValueError(f"No rollback point registered for org '{org_alias}'")

        rollback_point = self._rollback_points[org_alias]
        result = {
            "org": org_alias,
            "rolled_back_to": rollback_point["package_version"],
            "components_restored": len(rollback_point["components"]),
            "reason": reason,
            "timestamp": time.time(),
            "status": "completed",
        }
        self._rollback_history.append(result)
        return result

    def get_rollback_point(self, org_alias: str) -> Optional[Dict]:
        return self._rollback_points.get(org_alias)

    @property
    def rollback_count(self) -> int:
        return len(self._rollback_history)
