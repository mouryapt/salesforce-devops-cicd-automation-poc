"""Tests for Salesforce deployment manager and package versioning."""

import pytest
from sfdx_pipeline.deployment_manager import (
    SalesforceOrg, OrgType, EnvironmentStage, DeploymentJob, DeploymentStatus,
    DeploymentOrchestrator, PackageVersionManager,
)


class TestSalesforceOrg:
    def test_create_sandbox_org(self):
        org = SalesforceOrg(
            alias="dev1", org_type=OrgType.DEVELOPER,
            stage=EnvironmentStage.DEV, api_version=59.0
        )
        assert org.alias == "dev1"
        assert org.is_sandbox

    def test_production_org_not_sandbox(self):
        org = SalesforceOrg(
            alias="prod", org_type=OrgType.PRODUCTION,
            stage=EnvironmentStage.PRODUCTION
        )
        assert not org.is_sandbox
        assert org.is_production

    def test_production_stage_non_production_type_raises(self):
        with pytest.raises(ValueError, match="must use PRODUCTION org type"):
            SalesforceOrg(
                alias="bad", org_type=OrgType.DEVELOPER,
                stage=EnvironmentStage.PRODUCTION
            )

    def test_non_production_is_not_production(self):
        org = SalesforceOrg(alias="uat", org_type=OrgType.FULL, stage=EnvironmentStage.UAT)
        assert not org.is_production


class TestDeploymentOrchestrator:
    def setup_method(self):
        self.orchestrator = DeploymentOrchestrator()
        self.dev_org = SalesforceOrg("dev1", OrgType.DEVELOPER, EnvironmentStage.DEV)
        self.sit_org = SalesforceOrg("sit1", OrgType.DEVELOPER_PRO, EnvironmentStage.SIT)
        self.uat_org = SalesforceOrg("uat1", OrgType.PARTIAL, EnvironmentStage.UAT)
        self.staging_org = SalesforceOrg("staging1", OrgType.FULL, EnvironmentStage.STAGING)
        self.prod_org = SalesforceOrg("prod", OrgType.PRODUCTION, EnvironmentStage.PRODUCTION)

        for org in [self.dev_org, self.sit_org, self.uat_org, self.staging_org, self.prod_org]:
            self.orchestrator.register_org(org)

    def test_register_org(self):
        org = SalesforceOrg("extra", OrgType.DEVELOPER, EnvironmentStage.DEV)
        self.orchestrator.register_org(org)
        assert self.orchestrator.get_org("extra") is not None

    def test_create_valid_deployment(self):
        job = self.orchestrator.create_deployment("dev1", "sit1", "1.0.0.1", component_count=10)
        assert job.job_id == "DEP-0001"
        assert job.component_count == 10
        assert job.status == DeploymentStatus.PENDING

    def test_invalid_promotion_skips_stage_raises(self):
        with pytest.raises(ValueError, match="Invalid promotion"):
            self.orchestrator.create_deployment("dev1", "uat1", "1.0.0.1")

    def test_same_stage_deployment_raises(self):
        dev2 = SalesforceOrg("dev2", OrgType.DEVELOPER, EnvironmentStage.DEV)
        self.orchestrator.register_org(dev2)
        with pytest.raises(ValueError, match="Cannot deploy within same stage"):
            self.orchestrator.create_deployment("dev1", "dev2", "1.0.0.1")

    def test_execute_deployment_succeeds(self):
        job = self.orchestrator.create_deployment("dev1", "sit1", "1.0.0.1", component_count=5)
        result = self.orchestrator.execute_deployment(job.job_id)
        assert result.status == DeploymentStatus.SUCCEEDED
        assert result.deployed_components == 5
        assert result.duration_seconds is not None

    def test_pre_deploy_hook_blocks_deployment(self):
        def blocking_hook(job: DeploymentJob) -> bool:
            return False  # Always fail

        self.orchestrator.register_pre_deploy_hook(blocking_hook)
        job = self.orchestrator.create_deployment("dev1", "sit1", "1.0.0.1")
        result = self.orchestrator.execute_deployment(job.job_id)
        assert result.status == DeploymentStatus.FAILED
        assert "Pre-deployment hook" in result.error_message

    def test_pre_deploy_hook_passes_deployment(self):
        def passing_hook(job: DeploymentJob) -> bool:
            return True

        self.orchestrator.register_pre_deploy_hook(passing_hook)
        job = self.orchestrator.create_deployment("dev1", "sit1", "1.0.0.1", component_count=3)
        result = self.orchestrator.execute_deployment(job.job_id)
        assert result.status == DeploymentStatus.SUCCEEDED

    def test_post_deploy_hook_called(self):
        called = []

        def record_hook(job: DeploymentJob) -> None:
            called.append(job.job_id)

        self.orchestrator.register_post_deploy_hook(record_hook)
        job = self.orchestrator.create_deployment("dev1", "sit1", "1.0.0.1")
        self.orchestrator.execute_deployment(job.job_id)
        assert job.job_id in called

    def test_rollback_sandbox_allowed(self):
        job = self.orchestrator.create_deployment("dev1", "sit1", "1.0.0.1")
        self.orchestrator.execute_deployment(job.job_id)
        rolled_back = self.orchestrator.rollback_deployment(job.job_id)
        assert rolled_back.status == DeploymentStatus.ROLLED_BACK

    def test_rollback_production_raises(self):
        job = self.orchestrator.create_deployment("staging1", "prod", "1.0.0.1")
        self.orchestrator.execute_deployment(job.job_id)
        with pytest.raises(ValueError, match="production"):
            self.orchestrator.rollback_deployment(job.job_id)

    def test_execute_terminal_job_raises(self):
        job = self.orchestrator.create_deployment("dev1", "sit1", "1.0.0.1")
        self.orchestrator.execute_deployment(job.job_id)
        with pytest.raises(ValueError, match="terminal state"):
            self.orchestrator.execute_deployment(job.job_id)

    def test_unknown_source_org_raises(self):
        with pytest.raises(ValueError, match="Source org"):
            self.orchestrator.create_deployment("unknown_org", "sit1", "1.0.0.1")

    def test_unknown_target_org_raises(self):
        with pytest.raises(ValueError, match="Target org"):
            self.orchestrator.create_deployment("dev1", "unknown_org", "1.0.0.1")

    def test_get_deployment_history(self):
        self.orchestrator.create_deployment("dev1", "sit1", "1.0.0.1")
        self.orchestrator.create_deployment("dev1", "sit1", "1.0.0.2")
        history = self.orchestrator.get_deployment_history("sit1")
        assert len(history) == 2

    def test_registered_orgs_count(self):
        assert len(self.orchestrator.registered_orgs) == 5

    def test_multiple_jobs_sequential_ids(self):
        job1 = self.orchestrator.create_deployment("dev1", "sit1", "1.0.0.1")
        job2 = self.orchestrator.create_deployment("sit1", "uat1", "1.0.0.1")
        assert job1.job_id == "DEP-0001"
        assert job2.job_id == "DEP-0002"


class TestPackageVersionManager:
    def setup_method(self):
        self.manager = PackageVersionManager(namespace="myns")

    def test_register_and_create_version(self):
        self.manager.register_package("CoreLib")
        version_ref = self.manager.create_version("CoreLib", "1.0.0.1")
        assert "CoreLib@1.0.0.1" in version_ref

    def test_version_without_namespace(self):
        mgr = PackageVersionManager()
        mgr.register_package("CoreLib")
        ref = mgr.create_version("CoreLib", "1.0.0.1")
        assert "CoreLib@1.0.0.1" == ref

    def test_invalid_version_format_raises(self):
        self.manager.register_package("CoreLib")
        with pytest.raises(ValueError, match="format major.minor.patch.build"):
            self.manager.create_version("CoreLib", "1.0.0")

    def test_non_integer_version_raises(self):
        self.manager.register_package("CoreLib")
        with pytest.raises(ValueError, match="must contain only integers"):
            self.manager.create_version("CoreLib", "1.0.beta.1")

    def test_duplicate_version_raises(self):
        self.manager.register_package("CoreLib")
        self.manager.create_version("CoreLib", "1.0.0.1")
        with pytest.raises(ValueError, match="already exists"):
            self.manager.create_version("CoreLib", "1.0.0.1")

    def test_unregistered_package_raises(self):
        with pytest.raises(ValueError, match="not registered"):
            self.manager.create_version("UnknownPkg", "1.0.0.1")

    def test_get_latest_version(self):
        self.manager.register_package("CoreLib")
        self.manager.create_version("CoreLib", "1.0.0.1")
        self.manager.create_version("CoreLib", "1.0.0.2")
        assert self.manager.get_latest_version("CoreLib") == "1.0.0.2"

    def test_get_latest_version_empty_returns_none(self):
        self.manager.register_package("CoreLib")
        assert self.manager.get_latest_version("CoreLib") is None

    def test_version_history(self):
        self.manager.register_package("CoreLib")
        self.manager.create_version("CoreLib", "1.0.0.1")
        self.manager.create_version("CoreLib", "1.0.0.2")
        history = self.manager.get_version_history("CoreLib")
        assert history == ["1.0.0.1", "1.0.0.2"]

    def test_promote_to_released(self):
        self.manager.register_package("CoreLib")
        self.manager.create_version("CoreLib", "1.0.0.1")
        result = self.manager.promote_to_released("CoreLib", "1.0.0.1")
        assert "PROMOTED" in result
        assert "released" in result
