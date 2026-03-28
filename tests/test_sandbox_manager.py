"""Tests for Salesforce sandbox manager and data seeder."""

import pytest
from sandbox.sandbox_manager import (
    SandboxConfig, SandboxEnvironment, SandboxManager, SandboxStatus,
    SandboxTier, DataSeeder,
)


class TestSandboxConfig:
    def test_valid_config(self):
        cfg = SandboxConfig(name="dev1", tier=SandboxTier.DEVELOPER)
        assert cfg.name == "dev1"
        assert cfg.tier == SandboxTier.DEVELOPER

    def test_empty_name_raises(self):
        with pytest.raises(ValueError, match="cannot be empty"):
            SandboxConfig(name="", tier=SandboxTier.DEVELOPER)

    def test_name_too_long_raises(self):
        with pytest.raises(ValueError, match="exceeds 10-character limit"):
            SandboxConfig(name="toolongname123", tier=SandboxTier.DEVELOPER)

    def test_10_char_name_allowed(self):
        cfg = SandboxConfig(name="abcde12345", tier=SandboxTier.DEVELOPER)
        assert cfg.name == "abcde12345"


class TestSandboxManager:
    def setup_method(self):
        self.manager = SandboxManager()

    def _make_env(self, name: str, tier=SandboxTier.DEVELOPER) -> SandboxEnvironment:
        cfg = SandboxConfig(name=name, tier=tier)
        return self.manager.register_sandbox(cfg)

    def test_register_sandbox(self):
        env = self._make_env("dev1")
        assert env.name == "dev1"
        assert env.status == SandboxStatus.ACTIVE

    def test_duplicate_registration_raises(self):
        self._make_env("dev1")
        with pytest.raises(ValueError, match="already registered"):
            self._make_env("dev1")

    def test_get_sandbox(self):
        self._make_env("dev1")
        env = self.manager.get_sandbox("dev1")
        assert env is not None
        assert env.name == "dev1"

    def test_get_unknown_sandbox_returns_none(self):
        assert self.manager.get_sandbox("unknown") is None

    def test_refresh_sandbox(self):
        self._make_env("dev1")
        result = self.manager.refresh_sandbox("dev1", requested_by="ci_pipeline")
        assert result is True
        env = self.manager.get_sandbox("dev1")
        assert env.status == SandboxStatus.ACTIVE
        assert env.last_refreshed is not None

    def test_refresh_unknown_sandbox_raises(self):
        with pytest.raises(ValueError, match="not found"):
            self.manager.refresh_sandbox("unknown")

    def test_refresh_refreshing_sandbox_raises(self):
        env = self._make_env("dev1")
        env.status = SandboxStatus.REFRESHING
        with pytest.raises(ValueError, match="already refreshing"):
            self.manager.refresh_sandbox("dev1")

    def test_refresh_locked_sandbox_raises(self):
        self._make_env("dev1")
        self.manager.lock_sandbox("dev1")
        with pytest.raises(ValueError, match="locked"):
            self.manager.refresh_sandbox("dev1")

    def test_lock_and_unlock_sandbox(self):
        self._make_env("dev1")
        self.manager.lock_sandbox("dev1")
        env = self.manager.get_sandbox("dev1")
        assert env.status == SandboxStatus.LOCKED
        self.manager.unlock_sandbox("dev1")
        assert env.status == SandboxStatus.ACTIVE

    def test_allocate_sandbox(self):
        self._make_env("dev1")
        self.manager.allocate_sandbox("dev1", "team-A")
        env = self.manager.get_sandbox("dev1")
        assert env.allocated_to == "team-A"

    def test_allocate_unavailable_raises(self):
        self._make_env("dev1")
        self.manager.lock_sandbox("dev1")
        with pytest.raises(ValueError, match="not available"):
            self.manager.allocate_sandbox("dev1", "team-A")

    def test_deallocate_sandbox(self):
        self._make_env("dev1")
        self.manager.allocate_sandbox("dev1", "team-A")
        self.manager.deallocate_sandbox("dev1")
        env = self.manager.get_sandbox("dev1")
        assert env.allocated_to is None

    def test_get_available_sandboxes(self):
        self._make_env("dev1", SandboxTier.DEVELOPER)
        self._make_env("dev2", SandboxTier.DEVELOPER)
        self._make_env("full1", SandboxTier.FULL)
        available = self.manager.get_available_sandboxes()
        assert len(available) == 3

    def test_get_available_by_tier(self):
        self._make_env("dev1", SandboxTier.DEVELOPER)
        self._make_env("full1", SandboxTier.FULL)
        dev_available = self.manager.get_available_sandboxes(tier=SandboxTier.DEVELOPER)
        assert len(dev_available) == 1
        assert dev_available[0].name == "dev1"

    def test_allocated_sandbox_not_available(self):
        self._make_env("dev1")
        self.manager.allocate_sandbox("dev1", "team-A")
        available = self.manager.get_available_sandboxes()
        assert all(e.name != "dev1" for e in available)

    def test_health_report(self):
        self._make_env("dev1")
        self._make_env("dev2")
        self.manager.lock_sandbox("dev2")
        report = self.manager.get_health_report()
        assert report["total_sandboxes"] == 2
        assert report["status_counts"]["active"] == 1
        assert report["status_counts"]["locked"] == 1

    def test_all_sandboxes(self):
        self._make_env("dev1")
        self._make_env("dev2")
        assert len(self.manager.all_sandboxes) == 2

    def test_sandbox_is_available(self):
        env = self._make_env("dev1")
        assert env.is_available is True
        env.status = SandboxStatus.LOCKED
        assert env.is_available is False


class TestDataSeeder:
    def setup_method(self):
        self.seeder = DataSeeder(target_org="sit1")

    def test_seed_reference_data(self):
        result = self.seeder.seed_reference_data("accounts", 100)
        assert result["status"] == "completed"
        assert result["record_count"] == 100

    def test_zero_record_count_raises(self):
        with pytest.raises(ValueError, match="positive"):
            self.seeder.seed_reference_data("accounts", 0)

    def test_negative_record_count_raises(self):
        with pytest.raises(ValueError, match="positive"):
            self.seeder.seed_reference_data("accounts", -10)

    def test_duplicate_dataset_raises(self):
        self.seeder.seed_reference_data("accounts", 100)
        with pytest.raises(ValueError, match="already seeded"):
            self.seeder.seed_reference_data("accounts", 200)

    def test_replace_data(self):
        self.seeder.seed_reference_data("accounts", 100)
        result = self.seeder.replace_data("accounts", 200)
        assert result["record_count"] == 200

    def test_seed_scenario(self):
        datasets = [
            {"name": "accounts", "count": 50},
            {"name": "contacts", "count": 200},
            {"name": "opportunities", "count": 100},
        ]
        results = self.seeder.seed_scenario("smoke_test", datasets)
        assert len(results) == 3
        assert self.seeder.total_operations == 3

    def test_get_seeded_datasets(self):
        self.seeder.seed_reference_data("accounts", 100)
        self.seeder.seed_reference_data("contacts", 200)
        datasets = self.seeder.get_seeded_datasets()
        assert "accounts" in datasets
        assert "contacts" in datasets

    def test_clear_dataset(self):
        self.seeder.seed_reference_data("accounts", 100)
        cleared = self.seeder.clear_dataset("accounts")
        assert cleared is True
        assert "accounts" not in self.seeder.get_seeded_datasets()

    def test_clear_nonexistent_dataset_returns_false(self):
        assert self.seeder.clear_dataset("nonexistent") is False

    def test_is_seeded_when_data_present(self):
        self.seeder.seed_reference_data("accounts", 100)
        assert self.seeder.is_seeded is True

    def test_is_not_seeded_initially(self):
        assert self.seeder.is_seeded is False
