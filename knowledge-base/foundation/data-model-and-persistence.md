---
id: foundation-data-model-and-persistence
title: Trimble IoT Data Model and Persistence Behavior
category: foundation
domain: iot
services:
  - IoT Control Plane API
  - Bootstrap Configuration API
  - Telemetry Processor
  - Events Stream Trigger
  - Certificate Due Manager
  - Replay Event Scheduler
  - Replay Event Processor
  - Disaster Resource Manager
  - Azure Event Processor
  - Azure Outbound Processor
  - Feedback Consumer
status: foundational
last_updated: 2026-11-29
tags:
  - data-model
  - entities
  - relationships
  - dynamodb
  - cosmosdb
  - consistency
---

# Trimble IoT Data Model and Persistence Behavior

## Core Domain Entities

The Trimble IoT Platform models its resources around a small set of core domain entities linked by explicit relationship records:

| Entity | Functional Role | Cloud Scope | Key Uniqueness and Lifecycle Rules |
| --- | --- | --- | --- |
| **Device Group** | Logical container for devices that fixes the cloud provider, cloud region, delivery topology, and default policy posture. | AWS and Azure | Region determines AWS versus Azure. Must exist before adding devices, rules, routes, or firmware. |
| **Device** | IoT-activated representation of a physical or virtual device linked to an authoritative IAM (or legacy Profiles) device record. | AWS and Azure | Serial number must be unique within a Device Group. Must exist in IAM/Profiles prior to activation. Can belong to multiple groups only when Multi-Group mode is enabled. |
| **Rule** | SQL-based message routing definition forwarding AWS MQTT payloads to DynamoDB, SQS, MQTT republish, Firehose/DataOcean, or a Custom Function. | AWS only | Scoped to a Device Group. Subject to per-group rule quota (default 5). |
| **Route** | Azure IoT Hub message routing definition sending device telemetry to Event Hubs or DataOcean capture. | Azure only | Scoped to a Device Group. Subject to per-group route quota (default 5). |
| **Consumer Group** | Named stream reader configuration allowing independent consumers to read from an Azure Event Hub or AWS group consumer configuration. | AWS and Azure | Scoped to a group (AWS) or route/Event Hub (Azure). |
| **Firmware** | Metadata record referencing a digitally signed firmware artifact in DataOcean/File Service and its AWS preparation status. | AWS only | Scoped to a Device Group. Cannot be deleted while `PENDING`/`IN_PROGRESS` or referenced by an OTA job. |
| **OTA Update Job** | Deployment job distributing a prepared `SUCCESS` firmware version to target devices or a Device Group. | AWS only | Cannot be deleted while executions are `IN_PROGRESS` or `QUEUED` (with async AWS deletion caveat). |
| **Custom Function** | Customer-supplied parser Lambda invoked by an AWS IoT Rule to transform telemetry payloads. | AWS only | Provisioned asynchronously; linked to rules. |
| **Event Replay Job** | Historical event replay definition with nested execution schedules, progress bookmarks, counters, and status. | AWS only | Scoped to a Device Group. Active replay jobs (`InProgress`/`Paused`) per group are quota-limited (default 5). |
| **Bootstrap Configuration** | Pre-activation device record storing public key, hardware identifiers, connection context, group association, and rotation lock counters. | AWS and Azure | Enables automated certificate rotation without manual re-provisioning. |
| **Device Telemetry Event / Message** | Raw inbound/outbound telemetry, error, or direct-method record persisted for harvesting, replay, and metrics. | AWS and Azure | Regional storage with TTL-based expiration. |
| **Device Last-Known-State (LKS)** | Validated, merged latest key-value telemetry state per device with per-leaf timestamps and optimistic version number. | AWS | Maintained asynchronously by Telemetry Processor from `iot-telemetry-ingest`. |

## Entity Relationship Model

Relationships between IoT entities are **not** enforced by database foreign keys. Instead, they are stored as directed parent-child edges in a dedicated **Resource Relations Store** (`iot_relations` / `iotrelations`).

Primary entity relationships include:

| Child Entity | Parent Entity | Functional Purpose |
| --- | --- | --- |
| Device | Device Group | Associates a device with its owning group (or multiple groups in Multi-Group mode). |
| Rule | Device Group | Links an AWS IoT Rule to its parent group for quota checks, listing, and cleanup. |
| Route | Device Group | Links an Azure IoT Hub Route to its parent group. |
| Consumer Group | Route / Device Group | Links consumer groups to their owning Azure route or AWS group. |
| Firmware | Device Group | Associates registered firmware with its group and enables group resolution during async preparation. |
| OTA Update Job | Firmware / Device Group | Tracks firmware references (preventing premature firmware deletion) and job ownership. |
| Custom Function | Rule / Device Group | Tracks custom parser dependencies for rule execution and cleanup. |

*Note:* The relations store tracks 14 distinct relation types across modern and legacy resources.

## Logical Data Stores

The platform uses three persistence technologies across AWS and Azure:

### AWS NoSQL Stores (Amazon DynamoDB)

| Logical Store | Primary Key / Access Pattern | Stored Data | Notes and Retention |
| --- | --- | --- | --- |
| **Core Resource Store (`iotcore`)** | Single polymorphic table keyed by resource `serviceId`, discriminated by `resourceType`, with sparse secondary indexes for lookup. | Devices, Device Groups, Rules, Routes, Consumer Groups, Firmware, OTA Jobs, Custom Functions, and legacy entities with wide embedded metadata. | DynamoDB Stream drives DR replication, certificate due tracking, and relation migration. No optimistic locking on overwrites. |
| **Resource Relations Store (`iot_relations` / `iotrelations`)** | Directed adjacency list keyed by `entityId` and `parentId`, with reverse lookup index on `parentId` + `relation`. | Parent-child edges across all IoT resource types. | Written separately from `iotcore` (non-atomic). |
| **Regional Event Store (`iotevents`)** | Regional table keyed by `traceId` + `epochTime`, with secondary indexes by client and topic over time ranges. | Harvested AWS telemetry events, validation flags (`validated`, `schemaValid`), and AWS direct-messaging records. | DynamoDB Stream triggers `Events Stream Trigger` to assign TTL and update metrics (`[Requires Clarification: exact production TTL duration]`). |
| **Regional Telemetry State Store (`iot_telemetry_state_{us, ap, eu}`)** | Regional table keyed by `deviceId` (matching telemetry `clientId`). | Merged device Last-Known-State (`state`), per-leaf reading timestamps (`metadata`), `version`, and `updatedAt`. | Uses optimistic concurrency (`version` check) and per-leaf Last-Write-Wins (LWW) merging on device reading timestamp (`spt`). |
| **Metrics Store (`iotmetrics`)** | Aggregated by client, event type, and group in minute-level buckets. | Event counts and payload sizes populated by `Events Stream Trigger`. | Used for operational metering/reporting. |
| **Certificate Due Store (`iotcertificatesdue`)** | Keyed by `deviceId`. | Scheduled certificate rotation expiry reminders. | DynamoDB Stream TTL expiry/removal triggers `Certificate Due Manager` renewal notifications. |
| **Replay Store (`iotreplay`)** | Keyed by replay job `serviceId`. | Replay job definitions, nested schedules, progress bookmarks, published counters, status, and TTL. | DynamoDB Stream inserts trigger `Replay Event Scheduler`. |
| **Azure Onboarding Store (`iotonboarding_request`)** | Keyed by request `id`. | Admin Azure onboarding request state (`Pending`, `Completed`, `Failed`). | Tracks asynchronous/admin hub onboarding workflows. |
| **IAM-to-Profiles Override Store (`iot_iam_devices`)** | Keyed by `serviceId`. | Per-group or per-device fallback flags routing authorization to legacy Profiles during migration. | Cached in-memory by the Control Plane API. |
| **Bootstrap Configuration Store** | Keyed by device/configuration `id`. | Device public key, manufacturer/model/serial, connection context, group ID, and rotation lock counters/timestamps. | Used by Bootstrap Configuration API and Bootstrap Certificate API. |

### Azure Document Store (Azure Cosmos DB — MongoDB API)

| Logical Store | Stored Data | Retention and Access Notes |
| --- | --- | --- |
| **Azure Events Collection (`iot.iotevents`)** | Inbound Azure telemetry events, Azure routing/device error events, queued outbound C2D messages, direct-method records, and delivery feedback statuses. | 30-day TTL index defined in setup scripts (`[Requires Clarification: whether 30-day TTL is actively enforced in production]`). Queried by message harvesting API using offset/skip pagination and checked by `Azure Outbound DL Processor` to suppress false-positive DLQ records. |

### Object Storage (Amazon S3 and Azure Blob Storage)

| Logical Store | Functional Role |
| --- | --- |
| **Amazon S3** | Stores prepared OTA firmware streams, Firehose-archived event batches, S3 upload triggers forwarded to DataOcean by `S3 Event Trigger`, and migration checkpoints. |
| **Azure Blob Storage** | Stores Azure Event Hubs Capture Avro archives and feeds `Azure Storage Processor` (`events/{name}`) to forward files to DataOcean. |

## Telemetry Last-Known-State (LKS) Merge Rules

The **Telemetry Processor** maintains per-device LKS in `iot_telemetry_state_{us, ap, eu}` under these verified rules:

- **Schema validation:** Validates incoming telemetry payloads against the Trimble platform telemetry schema (data spans `t=0`, tracking `t=2`, and batches `t=1` containing `tele[]` telemetry entries and opaque `evts[]` events), enforcing guards against duplicate JSON keys, excessive nesting depth, and invalid replace envelopes.
- **Per-leaf Last-Write-Wins (LWW):** Each leaf value is updated only if the incoming device reading timestamp (`spt`) is newer than or equal to the previously stored timestamp for that leaf; out-of-order older messages do not overwrite newer telemetry.
- **Object merging versus array replacement:** Nested JSON objects merge member-by-member, whereas arrays are replaced atomically as a whole.
- **Scoped replacement:** Explicit `_lks` replace envelopes replace a defined subtree rather than merging leaf-by-leaf.
- **Concurrency safety:** Updates use optimistic locking on `version` so concurrent updates for the same device retry cleanly without losing leaf updates.

## Data Consistency and Persistence QA Considerations

Verified persistence behaviors create specific high-value QA test areas:

- **Non-atomic resource and relation writes (Orphan Risk):** Creating or deleting a resource writes to `iotcore` and `iot_relations` in separate operations without a cross-table database transaction. Interrupted or failed requests can leave orphaned entities or dangling relations if rollback compensation fails.
- **Eventual consistency on uniqueness checks (Race Condition Risk):** Uniqueness checks (such as duplicate device serial numbers within a group) rely on eventually consistent secondary index lookups; concurrent create requests can bypass uniqueness checks and create duplicates.
- **Quota and conflict count accuracy risk:** Relationship count checks used to enforce quotas and delete-conflict guards rely on unmaterialized query counts, which can undercount or misreport when results span multiple pages. Test quota enforcement and delete blocking at and above limit boundaries.
- **No optimistic locking on Core Resource Store updates (Lost Update Risk):** Unlike the Telemetry State Store, `iotcore` saves do not enforce version-based optimistic locking; concurrent updates to the same device or group can silently overwrite each other.
- **Schema and index drift risk:** Secondary index definitions and naming can drift between application expectations and environment provisioning scripts; validate search, filtering, and sort queries in deployed environments.
- **In-memory fallback cache staleness:** Group origin and IAM-to-Profiles fallback flags are cached in memory without a visible TTL or invalidation mechanism, meaning live migration toggles may not take effect until service instances restart.
- **Azure message pagination drift:** Offset/skip pagination on Cosmos DB can skip or duplicate records when new messages arrive concurrently during multi-page harvesting.

## Items Requiring Clarification

- `[Requires Clarification]` Exact production TTL durations configured on AWS `iotevents`, `iotreplay`, `iotmetrics`, and Azure Cosmos DB `iot.iotevents`.
- `[Requires Clarification]` Whether `iot_relations` and `iotrelations` are always aliased to the same physical table per environment or represent distinct tables during migration.
- `[Requires Clarification]` Maximum payload sizes and leaf/nesting depth limits enforced by the Telemetry Processor for LKS ingestion.
- `[Requires Clarification]` Backup, point-in-time recovery (PITR), and cross-region data retention policies for all DynamoDB and Cosmos DB stores.

## Related Knowledge Base Documents

- [IoT System Overview](./system-overview.md)
- [IoT Services and Components Catalog](./services-and-components.md)
- [IoT Events and Asynchronous Workflows](./events-and-async-workflows.md)
- [IoT Disaster Recovery and Quotas](./disaster-recovery-and-quotas.md)
