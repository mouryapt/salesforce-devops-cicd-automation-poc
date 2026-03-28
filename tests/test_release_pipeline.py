"""Tests for Salesforce release pipeline and rollback manager."""

import pytest
from release.release_pipeline import (
    Release, ReleaseStage, ReleaseStatus, ReleaseType,
    ReleasePipeline, RollbackManager,
)


class TestRelease:
    def test_valid_release_creation(self):
        rel = Release(version="1.0.0", release_type=ReleaseType.FEATURE, description="Test")
        assert rel.version == "1.0.0"
        assert rel.status == ReleaseStatus.DRAFT

    def test_empty_version_raises(self):
        with pytest.raises(ValueError, match="cannot be empty"):
            Release(version="", release_type=ReleaseType.FEATURE, description="Test")

    def test_add_and_get_stage(self):
        rel = Release(version="1.0.0", release_type=ReleaseType.FEATURE, description="Test")
        stage = ReleaseStage(name="dev", target_org="dev1")
        rel.add_stage(stage)
        assert rel.get_stage("dev") is stage

    def test_get_stage_not_found_returns_none(self):
        rel = Release(version="1.0.0", release_type=ReleaseType.FEATURE, description="Test")
        assert rel.get_stage("nonexistent") is None

    def test_completed_stages_property(self):
        rel = Release(version="1.0.0", release_type=ReleaseType.FEATURE, description="Test")
        s1 = ReleaseStage(name="dev", target_org="dev1", status=ReleaseStatus.COMPLETED)
        s2 = ReleaseStage(name="sit", target_org="sit1", status=ReleaseStatus.DRAFT)
        rel.add_stage(s1)
        rel.add_stage(s2)
        assert len(rel.completed_stages) == 1
        assert rel.completed_stages[0].name == "dev"

    def test_failed_stages_property(self):
        rel = Release(version="1.0.0", release_type=ReleaseType.FEATURE, description="Test")
        s1 = ReleaseStage(name="dev", target_org="dev1", status=ReleaseStatus.FAILED)
        rel.add_stage(s1)
        assert len(rel.failed_stages) == 1

    def test_progress_pct_no_stages(self):
        rel = Release(version="1.0.0", release_type=ReleaseType.FEATURE, description="Test")
        assert rel.progress_pct == 0.0

    def test_progress_pct_partial(self):
        rel = Release(version="1.0.0", release_type=ReleaseType.FEATURE, description="Test")
        rel.add_stage(ReleaseStage(name="s1", target_org="o1", status=ReleaseStatus.COMPLETED))
        rel.add_stage(ReleaseStage(name="s2", target_org="o2", status=ReleaseStatus.DRAFT))
        assert rel.progress_pct == 50.0

    def test_progress_pct_all_complete(self):
        rel = Release(version="1.0.0", release_type=ReleaseType.FEATURE, description="Test")
        rel.add_stage(ReleaseStage(name="s1", target_org="o1", status=ReleaseStatus.COMPLETED))
        assert rel.progress_pct == 100.0


class TestReleaseStage:
    def test_duration_with_timestamps(self):
        stage = ReleaseStage(name="dev", target_org="dev1")
        stage.started_at = 1000.0
        stage.completed_at = 1010.0
        assert stage.duration == 10.0

    def test_duration_without_timestamps(self):
        stage = ReleaseStage(name="dev", target_org="dev1")
        assert stage.duration is None


class TestReleasePipeline:
    def setup_method(self):
        self.pipeline = ReleasePipeline(pipeline_name="salesforce-cicd")

    def _make_release_with_stages(self, version="1.0.0"):
        rel = self.pipeline.create_release(
            version=version,
            release_type=ReleaseType.FEATURE,
            description="Feature release",
        )
        self.pipeline.add_standard_stages(rel, ["dev1", "sit1", "uat1", "prod"])
        return rel

    def test_create_release(self):
        rel = self.pipeline.create_release("1.0.0", ReleaseType.FEATURE, "Test")
        assert rel.version == "1.0.0"
        assert self.pipeline.total_releases == 1

    def test_duplicate_release_raises(self):
        self.pipeline.create_release("1.0.0", ReleaseType.FEATURE, "Test")
        with pytest.raises(ValueError, match="already exists"):
            self.pipeline.create_release("1.0.0", ReleaseType.FEATURE, "Duplicate")

    def test_add_standard_stages(self):
        rel = self._make_release_with_stages()
        assert len(rel.stages) == 4
        # Last stage (prod) should require approval
        assert rel.stages[-1].approval_required is True
        assert rel.stages[-1].test_level == "RunAllTestsInOrg"
        # Non-production stages
        assert rel.stages[0].test_level == "RunLocalTests"

    def test_promote_first_stage(self):
        rel = self._make_release_with_stages()
        stage = self.pipeline.promote_stage("1.0.0", "dev1")
        assert stage.status == ReleaseStatus.COMPLETED
        assert stage.started_at is not None
        assert stage.completed_at is not None

    def test_promote_requires_previous_gate_completed(self):
        rel = self._make_release_with_stages()
        # Try to promote sit1 without completing dev1 first
        with pytest.raises(ValueError, match="Gate stage 'dev1' must complete"):
            self.pipeline.promote_stage("1.0.0", "sit1")

    def test_promote_approval_required_raises(self):
        rel = self._make_release_with_stages()
        # Complete dev1, sit1, uat1
        self.pipeline.promote_stage("1.0.0", "dev1")
        self.pipeline.promote_stage("1.0.0", "sit1")
        self.pipeline.promote_stage("1.0.0", "uat1")
        # prod requires approval
        with pytest.raises(ValueError, match="requires explicit approval"):
            self.pipeline.promote_stage("1.0.0", "prod")

    def test_approve_and_promote_production(self):
        rel = self._make_release_with_stages()
        self.pipeline.promote_stage("1.0.0", "dev1")
        self.pipeline.promote_stage("1.0.0", "sit1")
        self.pipeline.promote_stage("1.0.0", "uat1")
        stage = self.pipeline.approve_and_promote("1.0.0", "prod", approved_by="release_manager")
        assert stage.status == ReleaseStatus.COMPLETED
        assert "release_manager" in stage.notes

    def test_approve_non_approval_stage_raises(self):
        rel = self._make_release_with_stages()
        with pytest.raises(ValueError, match="does not require approval"):
            self.pipeline.approve_and_promote("1.0.0", "dev1", approved_by="someone")

    def test_full_release_completion(self):
        rel = self._make_release_with_stages()
        self.pipeline.promote_stage("1.0.0", "dev1")
        self.pipeline.promote_stage("1.0.0", "sit1")
        self.pipeline.promote_stage("1.0.0", "uat1")
        self.pipeline.approve_and_promote("1.0.0", "prod", approved_by="mgr")
        rel = self.pipeline.get_release("1.0.0")
        assert rel.status == ReleaseStatus.COMPLETED
        assert rel.progress_pct == 100.0

    def test_fail_stage_blocks_subsequent_gates(self):
        rel = self._make_release_with_stages()
        self.pipeline.fail_stage("1.0.0", "dev1", reason="Test failure")
        sit_stage = rel.get_stage("sit1")
        assert sit_stage.status == ReleaseStatus.BLOCKED
        assert rel.status == ReleaseStatus.FAILED

    def test_fail_stage_notes_reason(self):
        rel = self._make_release_with_stages()
        self.pipeline.fail_stage("1.0.0", "dev1", reason="Coverage below 75%")
        dev_stage = rel.get_stage("dev1")
        assert "Coverage below 75%" in dev_stage.notes

    def test_promote_completed_stage_raises(self):
        rel = self._make_release_with_stages()
        self.pipeline.promote_stage("1.0.0", "dev1")
        with pytest.raises(ValueError, match="cannot be promoted"):
            self.pipeline.promote_stage("1.0.0", "dev1")

    def test_get_release_report(self):
        self._make_release_with_stages()
        self.pipeline.promote_stage("1.0.0", "dev1")
        report = self.pipeline.get_release_report("1.0.0")
        assert report["version"] == "1.0.0"
        assert report["completed_stages"] == 1
        assert report["total_stages"] == 4
        assert report["type"] == ReleaseType.FEATURE.value

    def test_get_release_report_unknown_raises(self):
        with pytest.raises(ValueError, match="not found"):
            self.pipeline.get_release_report("9.9.9")

    def test_unknown_release_promote_raises(self):
        with pytest.raises(ValueError, match="not found"):
            self.pipeline.promote_stage("9.9.9", "dev1")

    def test_unknown_stage_promote_raises(self):
        self.pipeline.create_release("1.0.0", ReleaseType.FEATURE, "Test")
        with pytest.raises(ValueError, match="Stage 'unknown' not found"):
            self.pipeline.promote_stage("1.0.0", "unknown")

    def test_release_in_progress_status(self):
        rel = self._make_release_with_stages()
        self.pipeline.promote_stage("1.0.0", "dev1")
        rel = self.pipeline.get_release("1.0.0")
        # After one stage, should be in progress
        assert rel.status == ReleaseStatus.IN_PROGRESS

    def test_hotfix_release_type(self):
        rel = self.pipeline.create_release("1.0.1", ReleaseType.HOTFIX, "Hotfix")
        assert rel.release_type == ReleaseType.HOTFIX

    def test_jira_ticket_preserved(self):
        rel = self.pipeline.create_release(
            "2.0.0", ReleaseType.MAJOR, "Major", jira_ticket="JIRA-1234"
        )
        report = self.pipeline.get_release_report("2.0.0")
        assert report["jira_ticket"] == "JIRA-1234"


class TestRollbackManager:
    def setup_method(self):
        self.rm = RollbackManager()

    def test_register_and_get_rollback_point(self):
        self.rm.register_rollback_point("dev1", "1.0.0.1", ["AccountService", "ContactService"])
        point = self.rm.get_rollback_point("dev1")
        assert point is not None
        assert point["package_version"] == "1.0.0.1"
        assert len(point["components"]) == 2

    def test_execute_rollback(self):
        self.rm.register_rollback_point("dev1", "1.0.0.1", ["Cls1", "Cls2", "Cls3"])
        result = self.rm.execute_rollback("dev1", reason="deployment failed")
        assert result["status"] == "completed"
        assert result["rolled_back_to"] == "1.0.0.1"
        assert result["components_restored"] == 3
        assert result["reason"] == "deployment failed"

    def test_execute_rollback_without_point_raises(self):
        with pytest.raises(ValueError, match="No rollback point"):
            self.rm.execute_rollback("unknown_org")

    def test_rollback_count_increments(self):
        self.rm.register_rollback_point("dev1", "1.0.0.1", [])
        self.rm.execute_rollback("dev1")
        self.rm.execute_rollback("dev1")
        assert self.rm.rollback_count == 2

    def test_get_rollback_point_missing_returns_none(self):
        assert self.rm.get_rollback_point("nonexistent") is None

    def test_overwrite_rollback_point(self):
        self.rm.register_rollback_point("dev1", "1.0.0.1", ["Cls1"])
        self.rm.register_rollback_point("dev1", "1.0.0.2", ["Cls1", "Cls2"])
        point = self.rm.get_rollback_point("dev1")
        assert point["package_version"] == "1.0.0.2"
        assert len(point["components"]) == 2

    def test_multiple_orgs_independent(self):
        self.rm.register_rollback_point("dev1", "1.0.0.1", ["A"])
        self.rm.register_rollback_point("sit1", "2.0.0.1", ["B", "C"])
        result = self.rm.execute_rollback("sit1")
        assert result["rolled_back_to"] == "2.0.0.1"
        assert result["components_restored"] == 2
