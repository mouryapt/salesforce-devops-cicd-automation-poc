# Salesforce DevOps CI/CD Automation POC

A production-grade Salesforce DevOps pipeline demonstrating end-to-end automation across a multi-org sandbox hierarchy, Apex quality gates, 2GP package versioning, and automated release orchestration.

## What This Demonstrates

| Capability | Implementation |
|---|---|
| Multi-org deployment orchestration | `sfdx_pipeline/deployment_manager.py` — DEV → SIT → UAT → STAGING → PROD promotion path with stage gate validation |
| Metadata validation & static analysis | `sfdx_pipeline/metadata_validator.py` + `quality/apex_coverage_checker.py` — PMD-equivalent rules (SoqlInLoops, DmlInLoops, NoPrintStatements) |
| Apex coverage gates | `quality/apex_coverage_checker.py` — enforces Salesforce 75% minimum and 85% enterprise standard per-org and per-class |
| Sandbox lifecycle management | `sandbox/sandbox_manager.py` — register, refresh, lock/unlock, allocate, data seeding with scenario support |
| 2GP package versioning | `sfdx_pipeline/deployment_manager.py::PackageVersionManager` — namespace-scoped major.minor.patch.build versioning with promotion to released |
| Release pipeline orchestration | `release/release_pipeline.py` — stage gates, approval workflows, failure cascading, rollback manager |
| Infrastructure as Code | `infrastructure/main.tf` — Terraform for S3 artefact store, DynamoDB deployment ledger, SSM secrets, SNS alerts, CloudWatch monitoring |
| CI/CD pipeline | `.github/workflows/salesforce_cicd.yml` — 6-job GitHub Actions pipeline: unit tests → metadata validation → DEV deploy → SIT deploy → release validation → package versioning |

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    GitHub Actions CI/CD                          │
│  unit-tests → metadata-validation → deploy-dev → deploy-sit     │
│               → release-pipeline → package-versioning            │
└─────────────────────┬───────────────────────────────────────────┘
                      │
┌─────────────────────▼───────────────────────────────────────────┐
│              Deployment Orchestrator                             │
│   DEV ──► SIT ──► UAT ──► STAGING ──► PRODUCTION               │
│   (stage gates, pre/post hooks, rollback on failure)            │
└─────────────────────┬───────────────────────────────────────────┘
                      │
        ┌─────────────┼─────────────┐
        ▼             ▼             ▼
  ┌───────────┐ ┌──────────┐ ┌──────────────┐
  │ Metadata  │ │  Apex    │ │  Sandbox     │
  │ Validator │ │ Coverage │ │  Manager     │
  │ PMD Rules │ │  Gate    │ │  Data Seeder │
  └───────────┘ └──────────┘ └──────────────┘
```

## Running Tests

```bash
pip install -r requirements.txt
pytest tests/ -v --tb=short
```

Expected: **~120 tests** across 5 test modules, all passing.

## Module Overview

### `sfdx_pipeline/`
- **`metadata_validator.py`** — `MetadataComponent`, `MetadataValidator`, `PackageManifest`, `DestructiveChangeValidator`
- **`deployment_manager.py`** — `SalesforceOrg`, `DeploymentOrchestrator`, `PackageVersionManager`

### `sandbox/`
- **`sandbox_manager.py`** — `SandboxManager`, `SandboxConfig`, `SandboxEnvironment`, `DataSeeder`

### `quality/`
- **`apex_coverage_checker.py`** — `ApexCoverageGate`, `PMDCodeAnalyser`, `CoverageReport`

### `release/`
- **`release_pipeline.py`** — `ReleasePipeline`, `Release`, `ReleaseStage`, `RollbackManager`

### `infrastructure/`
- **`main.tf`** — Terraform: S3, DynamoDB, SSM, SNS, IAM, CloudWatch

## Key Design Decisions

- **Salesforce 75% minimum enforced at gate level** — `ApexCoverageGate` raises `ValueError` on thresholds outside 0-100, blocks deployment if `can_deploy=False`
- **Production rollback requires manual process** — `DeploymentOrchestrator.rollback_deployment()` raises on production orgs; automated rollback only on sandboxes
- **Stage skipping prevented** — `PROMOTION_PATH` list enforces sequential DEV→SIT→UAT→STAGING→PRODUCTION; skipping raises `ValueError("Invalid promotion")`
- **Sandbox name limit** — Salesforce enforces 10-character org name limit; `SandboxConfig` validates at construction time
- **2GP format validation** — `PackageVersionManager` enforces `major.minor.patch.build` (4 integers) format matching Salesforce 2nd-generation packaging conventions
