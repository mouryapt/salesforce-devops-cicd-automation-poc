"""
Salesforce Deployment Manager
Manages deployment sequences across multi-org sandbox hierarchy (Dev → SIT → UAT → Production).
Simulates Copado/SFDX deployment orchestration.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Dict, Callable
import time


class OrgType(Enum):
    SCRATCH = "scratch"
    DEVELOPER = "developer"
    DEVELOPER_PRO = "developer_pro"
    PARTIAL = "partial"
    FULL = "full"
    PRODUCTION = "production"


class DeploymentStatus(Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    ROLLED_BACK = "rolled_back"


class EnvironmentStage(Enum):
    DEV = "dev"
    SIT = "sit"
    UAT = "uat"
    STAGING = "staging"
    PRODUCTION = "production"


@dataclass
class SalesforceOrg:
    alias: str
    org_type: OrgType
    stage: EnvironmentStage
    api_version: float = 59.0
    is_sandbox: bool = True
    instance_url: str = ""

    def __post_init__(self):
        if self.stage == EnvironmentStage.PRODUCTION:
            self.is_sandbox = False
            if self.org_type not in (OrgType.PRODUCTION,):
                raise ValueError("Production stage must use PRODUCTION org type")

    @property
    def is_production(self) -> bool:
        return self.stage == EnvironmentStage.PRODUCTION


@dataclass
class DeploymentJob:
    job_id: str
    source_org: SalesforceOrg
    target_org: SalesforceOrg
    package_version: str
    component_count: int = 0
    test_level: str = "RunLocalTests"
    status: DeploymentStatus = DeploymentStatus.PENDING
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    error_message: str = ""
    deployed_components: int = 0
    failed_components: int = 0

    @property
    def duration_seconds(self) -> Optional[float]:
        if self.start_time and self.end_time:
            return self.end_time - self.start_time
        return None

    @property
    def is_terminal(self) -> bool:
        return self.status in (
            DeploymentStatus.SUCCEEDED,
            DeploymentStatus.FAILED,
            DeploymentStatus.CANCELLED,
            DeploymentStatus.ROLLED_BACK,
        )


class DeploymentOrchestrator:
    """
    Orchestrates deployments across the Salesforce org hierarchy.
    Enforces sequential promotion: DEV → SIT → UAT → STAGING → PRODUCTION.
    """

    PROMOTION_PATH = [
        EnvironmentStage.DEV,
        EnvironmentStage.SIT,
        EnvironmentStage.UAT,
        EnvironmentStage.STAGING,
        EnvironmentStage.PRODUCTION,
    ]

    def __init__(self):
        self._orgs: Dict[str, SalesforceOrg] = {}
        self._deployments: Dict[str, DeploymentJob] = {}
        self._job_counter = 0
        self._pre_deploy_hooks: List[Callable[[DeploymentJob], bool]] = []
        self._post_deploy_hooks: List[Callable[[DeploymentJob], None]] = []

    def register_org(self, org: SalesforceOrg) -> None:
        self._orgs[org.alias] = org

    def get_org(self, alias: str) -> Optional[SalesforceOrg]:
        return self._orgs.get(alias)

    def register_pre_deploy_hook(self, hook: Callable[[DeploymentJob], bool]) -> None:
        self._pre_deploy_hooks.append(hook)

    def register_post_deploy_hook(self, hook: Callable[[DeploymentJob], None]) -> None:
        self._post_deploy_hooks.append(hook)

    def create_deployment(
        self,
        source_alias: str,
        target_alias: str,
        package_version: str,
        component_count: int = 0,
        test_level: str = "RunLocalTests",
    ) -> DeploymentJob:
        source = self._orgs.get(source_alias)
        target = self._orgs.get(target_alias)

        if not source:
            raise ValueError(f"Source org '{source_alias}' not registered")
        if not target:
            raise ValueError(f"Target org '{target_alias}' not registered")

        # Validate promotion path
        self._validate_promotion_path(source.stage, target.stage)

        self._job_counter += 1
        job = DeploymentJob(
            job_id=f"DEP-{self._job_counter:04d}",
            source_org=source,
            target_org=target,
            package_version=package_version,
            component_count=component_count,
            test_level=test_level,
        )
        self._deployments[job.job_id] = job
        return job

    def _validate_promotion_path(
        self, source_stage: EnvironmentStage, target_stage: EnvironmentStage
    ) -> None:
        if source_stage == target_stage:
            raise ValueError(f"Cannot deploy within same stage: {source_stage.value}")

        source_idx = self.PROMOTION_PATH.index(source_stage) if source_stage in self.PROMOTION_PATH else -1
        target_idx = self.PROMOTION_PATH.index(target_stage) if target_stage in self.PROMOTION_PATH else -1

        if source_idx == -1 or target_idx == -1:
            return  # Allow if stages not in standard path

        if target_idx != source_idx + 1:
            raise ValueError(
                f"Invalid promotion: {source_stage.value} → {target_stage.value}. "
                f"Must promote one stage at a time."
            )

    def execute_deployment(self, job_id: str) -> DeploymentJob:
        job = self._deployments.get(job_id)
        if not job:
            raise ValueError(f"Deployment job '{job_id}' not found")
        if job.is_terminal:
            raise ValueError(f"Deployment '{job_id}' is already in terminal state: {job.status.value}")

        job.status = DeploymentStatus.IN_PROGRESS
        job.start_time = time.time()

        # Run pre-deploy hooks
        for hook in self._pre_deploy_hooks:
            if not hook(job):
                job.status = DeploymentStatus.FAILED
                job.error_message = "Pre-deployment hook returned failure"
                job.end_time = time.time()
                return job

        # Simulate deployment execution
        job.deployed_components = job.component_count
        job.status = DeploymentStatus.SUCCEEDED
        job.end_time = time.time()

        # Run post-deploy hooks
        for hook in self._post_deploy_hooks:
            hook(job)

        return job

    def rollback_deployment(self, job_id: str) -> DeploymentJob:
        job = self._deployments.get(job_id)
        if not job:
            raise ValueError(f"Deployment job '{job_id}' not found")

        if job.target_org.is_production:
            raise ValueError("Cannot automatically rollback production deployments — requires manual intervention")

        job.status = DeploymentStatus.ROLLED_BACK
        return job

    def get_deployment_history(self, org_alias: str) -> List[DeploymentJob]:
        return [
            j for j in self._deployments.values()
            if j.target_org.alias == org_alias
        ]

    @property
    def registered_orgs(self) -> List[SalesforceOrg]:
        return list(self._orgs.values())

    @property
    def all_deployments(self) -> List[DeploymentJob]:
        return list(self._deployments.values())


class PackageVersionManager:
    """Manages Salesforce Unlocked Package versioning and promotion."""

    def __init__(self, namespace: str = ""):
        self.namespace = namespace
        self._packages: Dict[str, List[str]] = {}  # name -> [versions]

    def register_package(self, package_name: str) -> None:
        if package_name not in self._packages:
            self._packages[package_name] = []

    def create_version(self, package_name: str, version: str) -> str:
        if package_name not in self._packages:
            raise ValueError(f"Package '{package_name}' not registered")

        # Validate version format (major.minor.patch.build)
        parts = version.split(".")
        if len(parts) != 4:
            raise ValueError(f"Version '{version}' must follow format major.minor.patch.build")

        try:
            list(map(int, parts))
        except ValueError:
            raise ValueError(f"Version '{version}' must contain only integers")

        if version in self._packages[package_name]:
            raise ValueError(f"Version '{version}' already exists for package '{package_name}'")

        self._packages[package_name].append(version)
        return f"{self.namespace}/{package_name}@{version}" if self.namespace else f"{package_name}@{version}"

    def get_latest_version(self, package_name: str) -> Optional[str]:
        if package_name not in self._packages or not self._packages[package_name]:
            return None
        return self._packages[package_name][-1]

    def get_version_history(self, package_name: str) -> List[str]:
        return list(self._packages.get(package_name, []))

    def promote_to_released(self, package_name: str, version: str) -> str:
        if package_name not in self._packages:
            raise ValueError(f"Package '{package_name}' not registered")
        if version not in self._packages[package_name]:
            raise ValueError(f"Version '{version}' not found for package '{package_name}'")
        return f"PROMOTED: {package_name}@{version} → released"
