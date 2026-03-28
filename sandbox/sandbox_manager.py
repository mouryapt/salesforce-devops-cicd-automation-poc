"""
Salesforce Sandbox Manager
Manages sandbox lifecycle: refresh scheduling, data seeding, and environment health checks.
Simulates the environment management automation described in the role requirements.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Dict
import time


class SandboxStatus(Enum):
    ACTIVE = "active"
    REFRESHING = "refreshing"
    LOCKED = "locked"
    INACTIVE = "inactive"
    FAILED = "failed"


class SandboxTier(Enum):
    DEVELOPER = "developer"        # 200 MB storage, source refresh
    DEVELOPER_PRO = "developer_pro"  # 1 GB storage, source refresh
    PARTIAL = "partial"             # 5 GB storage, partial data copy
    FULL = "full"                   # Full production copy


@dataclass
class SandboxConfig:
    name: str
    tier: SandboxTier
    source_sandbox: Optional[str] = None  # None = refresh from production
    auto_activate_post_deploy: bool = True
    data_seeder_script: Optional[str] = None
    description: str = ""

    def __post_init__(self):
        if not self.name:
            raise ValueError("Sandbox name cannot be empty")
        if len(self.name) > 10:
            raise ValueError(f"Sandbox name '{self.name}' exceeds 10-character limit")


@dataclass
class SandboxEnvironment:
    config: SandboxConfig
    status: SandboxStatus = SandboxStatus.ACTIVE
    last_refreshed: Optional[float] = None
    last_deployed_to: Optional[float] = None
    deployment_count: int = 0
    allocated_to: Optional[str] = None  # Team/user allocation

    @property
    def name(self) -> str:
        return self.config.name

    @property
    def is_available(self) -> bool:
        return self.status == SandboxStatus.ACTIVE

    @property
    def days_since_refresh(self) -> Optional[float]:
        if self.last_refreshed:
            return (time.time() - self.last_refreshed) / 86400
        return None


class SandboxManager:
    """
    Manages the full Salesforce sandbox lifecycle.
    Tracks org hierarchy: production → full → partial → developer_pro → developer
    """

    # Minimum days before a sandbox can be refreshed again
    MIN_REFRESH_INTERVAL_DAYS = 1

    def __init__(self):
        self._sandboxes: Dict[str, SandboxEnvironment] = {}
        self._refresh_history: List[Dict] = []
        self._allocation_log: List[Dict] = []

    def register_sandbox(self, config: SandboxConfig) -> SandboxEnvironment:
        if config.name in self._sandboxes:
            raise ValueError(f"Sandbox '{config.name}' already registered")
        env = SandboxEnvironment(config=config)
        self._sandboxes[config.name] = env
        return env

    def get_sandbox(self, name: str) -> Optional[SandboxEnvironment]:
        return self._sandboxes.get(name)

    def refresh_sandbox(self, name: str, requested_by: str = "system") -> bool:
        env = self._sandboxes.get(name)
        if not env:
            raise ValueError(f"Sandbox '{name}' not found")

        if env.status == SandboxStatus.REFRESHING:
            raise ValueError(f"Sandbox '{name}' is already refreshing")

        if env.status == SandboxStatus.LOCKED:
            raise ValueError(f"Sandbox '{name}' is locked — cannot refresh during active deployment")

        # Check minimum refresh interval
        if env.days_since_refresh is not None:
            if env.days_since_refresh < self.MIN_REFRESH_INTERVAL_DAYS:
                raise ValueError(
                    f"Sandbox '{name}' was refreshed {env.days_since_refresh:.1f}d ago — "
                    f"minimum interval is {self.MIN_REFRESH_INTERVAL_DAYS}d"
                )

        env.status = SandboxStatus.REFRESHING
        env.last_refreshed = time.time()

        self._refresh_history.append({
            "sandbox": name,
            "requested_by": requested_by,
            "timestamp": time.time(),
        })

        # Simulate refresh completion
        env.status = SandboxStatus.ACTIVE
        return True

    def lock_sandbox(self, name: str, reason: str = "") -> None:
        env = self._sandboxes.get(name)
        if not env:
            raise ValueError(f"Sandbox '{name}' not found")
        if env.status == SandboxStatus.REFRESHING:
            raise ValueError(f"Cannot lock sandbox '{name}' while refreshing")
        env.status = SandboxStatus.LOCKED

    def unlock_sandbox(self, name: str) -> None:
        env = self._sandboxes.get(name)
        if not env:
            raise ValueError(f"Sandbox '{name}' not found")
        if env.status == SandboxStatus.LOCKED:
            env.status = SandboxStatus.ACTIVE

    def allocate_sandbox(self, name: str, allocated_to: str) -> None:
        env = self._sandboxes.get(name)
        if not env:
            raise ValueError(f"Sandbox '{name}' not found")
        if not env.is_available:
            raise ValueError(f"Sandbox '{name}' is not available (status: {env.status.value})")

        env.allocated_to = allocated_to
        self._allocation_log.append({
            "sandbox": name,
            "allocated_to": allocated_to,
            "timestamp": time.time(),
        })

    def deallocate_sandbox(self, name: str) -> None:
        env = self._sandboxes.get(name)
        if not env:
            raise ValueError(f"Sandbox '{name}' not found")
        env.allocated_to = None

    def get_available_sandboxes(self, tier: Optional[SandboxTier] = None) -> List[SandboxEnvironment]:
        available = [env for env in self._sandboxes.values() if env.is_available and env.allocated_to is None]
        if tier:
            available = [env for env in available if env.config.tier == tier]
        return available

    def get_health_report(self) -> Dict:
        statuses = {status.value: 0 for status in SandboxStatus}
        for env in self._sandboxes.values():
            statuses[env.status.value] += 1
        return {
            "total_sandboxes": len(self._sandboxes),
            "status_counts": statuses,
            "available": len(self.get_available_sandboxes()),
            "refresh_count_today": sum(
                1 for r in self._refresh_history
                if (time.time() - r["timestamp"]) < 86400
            ),
        }

    @property
    def all_sandboxes(self) -> List[SandboxEnvironment]:
        return list(self._sandboxes.values())


class DataSeeder:
    """
    Manages test data seeding for sandbox environments.
    Seeds reference data, test accounts, and scenario-specific datasets.
    """

    def __init__(self, target_org: str):
        self.target_org = target_org
        self._seeded_datasets: Dict[str, bool] = {}
        self._seed_operations: List[Dict] = []

    def seed_reference_data(self, dataset_name: str, record_count: int) -> Dict:
        if record_count <= 0:
            raise ValueError(f"Record count must be positive, got {record_count}")
        if dataset_name in self._seeded_datasets:
            raise ValueError(f"Dataset '{dataset_name}' already seeded — use replace_data() to overwrite")

        self._seeded_datasets[dataset_name] = True
        operation = {
            "dataset": dataset_name,
            "record_count": record_count,
            "org": self.target_org,
            "status": "completed",
            "timestamp": time.time(),
        }
        self._seed_operations.append(operation)
        return operation

    def replace_data(self, dataset_name: str, record_count: int) -> Dict:
        self._seeded_datasets.pop(dataset_name, None)
        return self.seed_reference_data(dataset_name, record_count)

    def seed_scenario(self, scenario_name: str, datasets: List[Dict]) -> List[Dict]:
        results = []
        for dataset_spec in datasets:
            result = self.seed_reference_data(
                dataset_spec["name"],
                dataset_spec["count"],
            )
            results.append(result)
        return results

    def get_seeded_datasets(self) -> List[str]:
        return [name for name, seeded in self._seeded_datasets.items() if seeded]

    def clear_dataset(self, dataset_name: str) -> bool:
        if dataset_name in self._seeded_datasets:
            del self._seeded_datasets[dataset_name]
            return True
        return False

    @property
    def total_operations(self) -> int:
        return len(self._seed_operations)

    @property
    def is_seeded(self) -> bool:
        return bool(self._seeded_datasets)
