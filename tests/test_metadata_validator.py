"""Tests for Salesforce metadata validation."""

import pytest
from sfdx_pipeline.metadata_validator import (
    MetadataComponent, MetadataType, MetadataValidator, PackageManifest,
    ValidationStatus, DestructiveChangeValidator,
)


class TestMetadataComponent:
    def test_valid_component_creation(self):
        comp = MetadataComponent(
            name="AccountService", metadata_type=MetadataType.APEX_CLASS, api_version=59.0
        )
        assert comp.name == "AccountService"
        assert comp.api_version == 59.0

    def test_empty_name_raises(self):
        with pytest.raises(ValueError, match="name cannot be empty"):
            MetadataComponent(name="", metadata_type=MetadataType.APEX_CLASS, api_version=59.0)

    def test_old_api_version_raises(self):
        with pytest.raises(ValueError, match="below minimum"):
            MetadataComponent(name="Cls", metadata_type=MetadataType.APEX_CLASS, api_version=30.0)

    def test_api_version_40_boundary(self):
        comp = MetadataComponent(name="Cls", metadata_type=MetadataType.APEX_CLASS, api_version=40.0)
        assert comp.api_version == 40.0

    def test_all_metadata_types(self):
        for mt in MetadataType:
            comp = MetadataComponent(name="Test", metadata_type=mt, api_version=55.0)
            assert comp.metadata_type == mt


class TestPackageManifest:
    def setup_method(self):
        self.manifest = PackageManifest(api_version=59.0)

    def test_add_component(self):
        comp = MetadataComponent(name="Cls", metadata_type=MetadataType.APEX_CLASS, api_version=59.0)
        self.manifest.add_component(comp)
        assert len(self.manifest.components) == 1

    def test_component_count_by_type(self):
        self.manifest.add_component(MetadataComponent("Cls1", MetadataType.APEX_CLASS, 59.0))
        self.manifest.add_component(MetadataComponent("Cls2", MetadataType.APEX_CLASS, 59.0))
        self.manifest.add_component(MetadataComponent("Trg1", MetadataType.APEX_TRIGGER, 59.0))
        counts = self.manifest.component_count_by_type()
        assert counts["ApexClass"] == 2
        assert counts["ApexTrigger"] == 1

    def test_get_components_by_type(self):
        self.manifest.add_component(MetadataComponent("Cls1", MetadataType.APEX_CLASS, 59.0))
        self.manifest.add_component(MetadataComponent("Fl1", MetadataType.FLOW, 59.0))
        classes = self.manifest.get_components_by_type(MetadataType.APEX_CLASS)
        assert len(classes) == 1
        assert classes[0].name == "Cls1"

    def test_empty_manifest_counts(self):
        counts = self.manifest.component_count_by_type()
        assert sum(counts.values()) == 0


class TestMetadataValidator:
    def setup_method(self):
        self.validator = MetadataValidator(target_org="production")

    def test_valid_apex_class_passes(self):
        comp = MetadataComponent(
            name="AccountService",
            metadata_type=MetadataType.APEX_CLASS,
            api_version=59.0,
            content="public class AccountService { public void doWork() {} }",
        )
        result = self.validator.validate_component(comp)
        assert result.is_valid

    def test_debug_statement_generates_warning(self):
        comp = MetadataComponent(
            name="Cls",
            metadata_type=MetadataType.APEX_CLASS,
            api_version=59.0,
            content="public class Cls { public void run() { System.debug('test'); } }",
        )
        result = self.validator.validate_component(comp)
        assert result.status == ValidationStatus.WARNING
        assert any("Forbidden pattern" in w for w in result.warnings)

    def test_todo_comment_generates_warning(self):
        comp = MetadataComponent(
            name="Cls",
            metadata_type=MetadataType.APEX_CLASS,
            api_version=59.0,
            content="public class Cls { // TODO: implement this }",
        )
        result = self.validator.validate_component(comp)
        assert result.status == ValidationStatus.WARNING

    def test_validate_package_all_pass(self):
        manifest = PackageManifest(api_version=59.0)
        manifest.add_component(MetadataComponent("Cls1", MetadataType.APEX_CLASS, 59.0, "public class Cls1 {}"))
        manifest.add_component(MetadataComponent("Cls2", MetadataType.APEX_CLASS, 59.0, "public class Cls2 {}"))
        results = self.validator.validate_package(manifest)
        assert len(results) == 2
        assert all(r.is_valid for r in results)

    def test_flow_inactive_warning_in_production(self):
        comp = MetadataComponent(
            name="AccountFlow",
            metadata_type=MetadataType.FLOW,
            api_version=59.0,
            content="<Flow><status>Draft</status></Flow>",
        )
        result = self.validator.validate_component(comp)
        assert result.status == ValidationStatus.WARNING

    def test_system_admin_profile_warning(self):
        comp = MetadataComponent(
            name="System Administrator",
            metadata_type=MetadataType.PROFILE,
            api_version=59.0,
        )
        result = self.validator.validate_component(comp)
        assert result.status == ValidationStatus.WARNING

    def test_no_blocking_errors_on_clean_package(self):
        manifest = PackageManifest(api_version=59.0)
        manifest.add_component(MetadataComponent("Cls", MetadataType.APEX_CLASS, 59.0, "public class Cls {}"))
        self.validator.validate_package(manifest)
        assert not self.validator.has_blocking_errors()

    def test_validation_summary_tracks_statuses(self):
        comp = MetadataComponent("Cls", MetadataType.APEX_CLASS, 59.0, "clean code")
        self.validator.validate_component(comp)
        summary = self.validator.get_validation_summary()
        assert "passed" in summary
        assert "failed" in summary

    def test_validation_result_is_valid_for_warning(self):
        comp = MetadataComponent(
            name="Cls", metadata_type=MetadataType.APEX_CLASS, api_version=59.0,
            content="System.debug('x');"
        )
        result = self.validator.validate_component(comp)
        assert result.is_valid  # warnings don't block


class TestDestructiveChangeValidator:
    def setup_method(self):
        self.dcv = DestructiveChangeValidator(require_approval=True)

    def test_high_risk_type_requires_approval(self):
        comp = MetadataComponent("Account__c", MetadataType.CUSTOM_OBJECT, 59.0)
        self.dcv.register_destructive_change(comp)
        issues = self.dcv.validate_destructive_changes()
        assert len(issues) == 1
        assert "HIGH RISK" in issues[0]

    def test_apex_class_destructive_no_high_risk(self):
        comp = MetadataComponent("OldClass", MetadataType.APEX_CLASS, 59.0)
        self.dcv.register_destructive_change(comp)
        issues = self.dcv.validate_destructive_changes()
        # ApexClass is not in HIGH_RISK_TYPES
        assert len(issues) == 0

    def test_custom_field_requires_approval(self):
        comp = MetadataComponent("Account__c.Old_Field__c", MetadataType.CUSTOM_FIELD, 59.0)
        self.dcv.register_destructive_change(comp)
        issues = self.dcv.validate_destructive_changes()
        assert any("HIGH RISK" in i for i in issues)

    def test_no_approval_required_warning_mode(self):
        dcv = DestructiveChangeValidator(require_approval=False)
        comp = MetadataComponent("Account__c", MetadataType.CUSTOM_OBJECT, 59.0)
        dcv.register_destructive_change(comp)
        issues = dcv.validate_destructive_changes()
        assert len(issues) == 1
        assert "WARNING" in issues[0]

    def test_pending_count(self):
        self.dcv.register_destructive_change(
            MetadataComponent("A__c", MetadataType.CUSTOM_OBJECT, 59.0)
        )
        self.dcv.register_destructive_change(
            MetadataComponent("B__c", MetadataType.CUSTOM_FIELD, 59.0)
        )
        assert self.dcv.pending_count == 2

    def test_clear_pending(self):
        self.dcv.register_destructive_change(
            MetadataComponent("A__c", MetadataType.CUSTOM_OBJECT, 59.0)
        )
        self.dcv.clear_pending()
        assert self.dcv.pending_count == 0
