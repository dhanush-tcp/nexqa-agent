---
id: plan-iot-feature-inventory
title: NexQA IoT Feature Discovery and Prioritization Plan
category: plan
domain: iot
status: draft
last_updated: 2026-12-28
tags:
  - nexqa
  - iot
  - feature-inventory
  - prioritization
  - backlog
---

# NexQA IoT Feature Discovery and Prioritization Plan

## Purpose

This plan is the prioritized inventory of every functional IoT feature and capability to be documented in the IoT Knowledge Base for NexQA. It is a discovery and prioritization artifact, **pending review and approval**. Once approved, the backlog in [Feature Knowledge Index](../knowledge-base/features/README.md) will be updated from it, and feature-level documents will be written one at a time following the [Document Template and Content Standards](../knowledge-base/standards/template-and-standards.md).

This file sits outside `knowledge-base/` on purpose: it contains repository references and discovery notes that the KB standards do not allow inside RAG-ingested documents.

## Summary

- **32 major features** and **138 subfeatures** identified.
- 19 features are fully verified in code and platform docs.
- 8 features exist in code but are missing from the platform docs or the foundation documents.
- 2 features are only partly implemented in the inspected repos.
- 1 feature is implemented, but deployment could not be confirmed.
- 2 features appear only in documentation.
- 18 features span both repositories.

### Changes Required to the Existing Backlog

- **New features not in the foundation documents or backlog:** platform license notifications (EMS/TLS sources), device block/unblock notifications, and the migration from DataOcean to File Service. Also new: account-level authorization, the device SKU icon proxy, device logs read from S3, event metrics aggregation, and Live Sync migration.
- **Corrections to the foundation documents:**
  - Outbound messages are Azure-only; on AWS, cloud-to-device messaging is topic publish.
  - The Shipment processor lives in the `PlatformEventProcessor` project.
  - The open-policy route is `/groups/{groupId}/policy`.
  - The shadow routes are `/iot/v2.1/shadow/{clientId}`.
  - Outbound messages also support status lookup and purge, and device twins support delete. The foundation documents don't mention these.

### Discovery Status Key

| Code | Meaning |
| --- | --- |
| **V** | Verified in code and in platform docs. |
| **VC** | Verified in code, but missing from the platform docs or the foundation documents. |
| **PV** | Partially verified: only part of the flow was found in the inspected repos. |
| **DU** | Documented, but not found in either repo. |
| **ID** | Implemented in code, but deployment could not be confirmed. |

## Prioritized Feature Inventory

### P0 – Foundational or Business-Critical

| Priority | Major Feature | Subfeatures / Capabilities | Functional Scope | Related Services | Dependencies | Discovery Status |
| --- | --- | --- | --- | --- | --- | --- |
| P0 | **F01 Device Group Lifecycle and Delivery Topology** | 1. Create, read, update, delete and list groups, with the cloud chosen by region. 2. Delivery endpoint type (SQS or MQTT topics), plus per-group lifecycle, shadow and error queues or topics. 3. Group connection endpoints, including disaster recovery (DR) primary and secondary. 4. Azure IoT Hub onboarding admin requests and status polling. 5. Internal all-groups listing. 6. Delete guards and cleanup of dependent resources. | AWS and Azure. Mostly synchronous; Azure hub onboarding is asynchronous. | IoT API, Rollback Handler, Disaster Resource Manager | F03, F19; IAM/Profiles, AWS IoT, SQS, Azure IoT Hub and Event Hubs | V (onboarding and internal listing: VC) |
| P0 | **F02 Device Activation and Lifecycle** | 1. Activate a device after IAM/Profiles pre-registration (AWS thing, certificate and policy; Azure identity). 2. Get, list, and search by serial number. 3. Update certificate and active state. 4. Delete, including partial dissociation for multi-group devices. 5. Multi-group association (feature flag, max groups per device, required group context). 6. Azure device lifecycle and connectivity sync back into the core store. 7. Internal enriched device lookup. | AWS and Azure. Synchronous, plus asynchronous Azure sync. | IoT API, Azure LifeCycle Event Processor, Rollback Handler, Disaster Resource Manager | F01, F03, F04, F19; IAM/Profiles | V (internal lookup: VC) |
| P0 | **F03 Resource Authorization and IAM Migration** | 1. IAM permission checks per action and resource. 2. Legacy Profiles/Authz authorization. 3. Per-group and per-device Profiles fallback when IAM sync lags (Azure included). 4. Account-level device authorization (May 2026 release). 5. Privileged service identities: events-listener admin, device-block consumer, bootstrap origin, device self-access, onboarding admins, PCS-allowed apps. 6. List-endpoint scoping and replication-mode bypass. | Every API, plus the Custom Authorizer and Bootstrap | IoT API, Bootstrap APIs, Custom Authorizer | TID, IAM, Profiles/Authz | V (the foundation documents cover the model but not the per-endpoint permission matrix or account-level checks) |
| P0 | **F04 Device Connectivity and MQTT Access Control** | 1. Device connect over X.509 mutual TLS. 2. Custom Authorizer device-token flow. 3. Application-token flow with IAM/Authz checks and topic grants. 4. Region binding (SNI host must match device and group region). 5. Multi-group policy union. 6. Group open-policy get and update (AWS). 7. Per-device custom publish/subscribe policy (AWS). | Mostly AWS; Azure uses native IoT Hub auth | Custom Authorizer, IoT API | F01, F02, F03; TID JWKS, IAM | V |
| P0 | **F05 Bootstrap Provisioning and Certificate Rotation** | 1. Bootstrap configuration create/read/update/delete (public key, hardware metadata). 2. Certificate rotation with a device-signed JWT. 3. Issuer chosen by device origin (IAM CA or Profiles), then the IoT device is updated through the IoT API. 4. Probe rotation. 5. Rotation limits, locks and PATCH unlock. 6. Device-to-group validation when IoT activation is enabled. | AWS and Azure | Bootstrap Config API, Bootstrap Certificate API, IoT API | F02, F03, F30; IAM, Profiles, TID | V (probe semantics: PV) |
| P0 | **F06 Firmware Management and OTA Updates** | 1. Register firmware from a DataOcean or File Service URL. 2. Asynchronous firmware preparation (stream creation, status). 3. Firmware list, get and delete, with guards and the per-group quota. 4. Create OTA jobs for devices or groups, delivered over MQTT stream or HTTP. 5. Job list and get. 6. Per-device execution list, get and cancel. 7. Asynchronous job deletion (accepted known issue). | AWS only. Asynchronous across repos. | IoT API, OTA Firmware Processor | F01, F02, F20; DataOcean/File Service, AWS IoT Jobs | V |
| P0 | **F07 Cloud-to-Device Messaging** | 1. Topic publish with JSON, plain-text or raw payloads (plain text is hidden from Swagger). 2. QoS, retain and MQTT 5 properties (expiry, topic alias; feature-flagged). 3. Retained-message retrieval. 4. Azure outbound enqueue and delivery. 5. Outbound status and feedback states (Success, Expired, Rejected, Purged and others). 6. Outbound queue purge. 7. Suppression of false-positive outbound dead-letter (DLQ) entries. | Items 1–3 are AWS-primary; items 4–7 are Azure-only | IoT API, Azure Outbound Processor, Azure Outbound DL Processor, Feedback Consumer | F02, F04; Azure IoT Hub, Cosmos DB, SQS | V (purge and status: VC) |
| P0 | **F08 AWS Message Routing Rules** | 1. Rule create, read, update, delete and list. 2. Rule actions: default DynamoDB, SQS, MQTT republish, Firehose to DataOcean or File Service, custom function. 3. Validation: 5 rules per group, unique name and topic, one storage and one custom-function action, delete cooldown, restrictions for topic-delivery groups. 4. Recovery of failed rule actions (retry to SQS, Firehose, Lambda or DynamoDB). | AWS only | IoT API, Failure Message Handler, Rollback Handler, Disaster Resource Manager | F01, F19, F20, F22 | V |

### P1 – High Importance

| Priority | Major Feature | Subfeatures / Capabilities | Functional Scope | Related Services | Dependencies | Discovery Status |
| --- | --- | --- | --- | --- | --- | --- |
| P1 | **F09 Azure Routes, Event Hubs and Inbound Persistence** | 1. Route create, read, update, delete and list (needs hub provisioned; route limit; can't delete a route that has consumer groups). 2. Event Hub endpoints and storage capture. 3. Inbound telemetry persisted to Cosmos, with a dead-letter hub. 4. Error events persisted to Cosmos, with a dead-letter hub. | Azure only | IoT API, Azure Event Processor (with DL), Azure Error Event Processor (with DL) | F01, F20; Event Hubs, Cosmos DB | V |
| P1 | **F10 Application Message Consumption and Access Credentials** | 1. Access keys (AWS temporary STS/SQS credentials; Azure Event Hub keys). 2. Primary/secondary key mode for DR. 3. AWS consumer groups and shared subscriptions. 4. Azure Event Hub consumer groups (current and legacy routes). 5. Consumption through SQS, MQTT topics or Event Hub. | AWS and Azure | IoT API | F01, F09, F18 | V |
| P1 | **F11 Direct Methods** | 1. AWS direct messaging: waits for delivery confirmation, offline device returns HTTP 200 with `response.status=404`, and the event is persisted. 2. Azure direct method: waits for the device's response. 3. Timeout bounds (AWS 5–15 s, Azure 5–25 s). | AWS and Azure | IoT API | F02, F04 | V |
| P1 | **F12 Device State Management** | 1. AWS classic and named shadow get, update, delete and list. 2. Shadow group context for multi-group devices. 3. Reserved platform shadows (`platform-license-notification`, `platform-device-block`): schema validation and restricted write access. 4. Azure device twin get, update and delete. | AWS shadows; Azure twins | IoT API, System Topic Message Processor | F02, F03, F17, F23 | V (twin delete: VC) |
| P1 | **F13 Telemetry Validation and Last-Known-State (LKS)** | 1. Schema validation and flags on raw events. 2. LKS merge (per-leaf last-write-wins, `_lks` replace, optimistic locking). 3. LKS read API. 4. Poison-message dead-letter routing and partial-batch retry. | AWS | Telemetry Processor, IoT API | F08, F15 | V (released Oct 2026) |
| P1 | **F14 System Event and Error Notifications** | 1. Connect/disconnect (presence) event fan-out. 2. Shadow event fan-out. 3. Subscription event fan-out. 4. IoT error-log notifications to group error queues or topics. Each supports multi-group fan-out. | AWS | System Topic Message Processor, Error Handler | F01, F02 | V |
| P1 | **F15 Event and Message Harvesting** | 1. AWS event query by client, topic and time window, with token pagination. 2. Azure message query with offset pagination. 3. Event retention (TTL assignment). | AWS events; Azure messages | IoT API, Events Stream Trigger | F08, F09, F13 | V |
| P1 | **F16 Certificate Expiry Notifications** | 1. Due-record scheduling when devices are created or updated. 2. Expiry notification over MQTT, SQS or Event Hub, to all of a device's groups. 3. Failed-notification dead-letter queue. | AWS and Azure | Certificate Due Manager | F02, F05, F01 | V |
| P1 | **F17 Platform License Event Notifications** | 1. Intake of license assigned/revoked events from EMS and TLS, with payload source validation. 2. AWS delivery through the `platform-license-notification` shadow. 3. Azure delivery as an outbound message with a `platform-event` property. 4. Retry/dead-letter processor and invalid-holder handling. | AWS and Azure | License Events Processor (with DL), IoT API | F07, F12, F02; Trimble Event Service, EMS, TLS | V (not in foundation documents) |
| P1 | **F18 Disaster Recovery and Regional Failover** | 1. Core DR write blocking. 2. Region-scoped message-flow DR. 3. Cross-region resource replication. 4. Replication-mode API behaviour. 5. Failover endpoints, secondary credentials and post-failback draining. 6. Replication retry FIFO queue. | AWS (Azure: endpoints only) | IoT API, Disaster Resource Manager | F01, F02, F08, F10, F30 | V (the foundation documents cover modes; replication edge cases aren't covered) |
| P1 | **F19 Provisioning Orchestration and Rollback Compensation** | 1. Multi-step provisioning workflows with compensation records. 2. Asynchronous rollback execution. 3. Rollback dead-letter routing and remediation. | AWS and Azure | IoT API, Rollback Handler | Used by F01, F02, F04, F08, F09 | V (the foundation documents cover the flow) |
| P1 | **F20 Telemetry Archival and File Storage Export (DataOcean to File Service)** | 1. AWS archival: Firehose to S3, then forwarded to DataOcean or File Service. 2. Azure archival: capture to Blob, then forwarded. 3. Storage-action selection with deprecation-flag rules on rule and route create/update. 4. Firmware source on DataOcean or File Service. | AWS and Azure | IoT API, S3 Event Trigger, Azure Storage Processor, OTA Firmware Processor | F08, F09, F06; DataOcean, File Service | V (migration rules: VC) |

### P2 – Supporting Functionality

| Priority | Major Feature | Subfeatures / Capabilities | Functional Scope | Related Services | Dependencies | Discovery Status |
| --- | --- | --- | --- | --- | --- | --- |
| P2 | **F21 Event Replay** | 1. Create, with validation and a limit of 5 active jobs per group. 2. Schedule generation. 3. Execution: republish to the replay topic and track bookmarks and counters. 4. Pause, resume, cancel and delete, with status. 5. Schedule listing. | AWS | IoT API, Replay Event Scheduler, Replay Event Processor | F15, F01, F10 | V |
| P2 | **F22 Custom Functions** | 1. List supported runtimes. 2. Register a function, with asynchronous provisioning. 3. List, get and delete. 4. Link to rules and grant permissions. | AWS | IoT API, Custom Lambda Action Processor | F08, F20 | V |
| P2 | **F23 Device Block/Unblock Notification** | 1. Updates to the reserved `platform-device-block` shadow by an authorized consumer when IAM status changes. 2. Device-side retrieval and reporting of block state. | AWS only | IoT API (shadow authorization) | F12, F03; IAM events | PV: IoT-side authorization and validation found; the IAM-event producer is not in either repo |
| P2 | **F24 Hardware Shipment Device Registration** | 1. Intake of `device-shipped` events. 2. IAM search, transfer and patch. 3. Create device (non-IoT path). 4. Persistence of SKU, purchase-order and sales-order numbers (ArrowHead devices). 5. Failure retry processor. | Platform (IAM) | Shipment Event Processor, Shipment Failure Processor | IAM, Trimble Event Service | V |
| P2 | **F25 Legacy Profiles Deletion Cleanup** | 1. Intake of Profiles delete events. 2. Deletion of current or legacy IoT devices. | AWS and Azure | Events Listener, IoT API | F02, F26; Trimble Event Service | V |
| P2 | **F26 Legacy TCP/UDP Compatibility API** | 1. Legacy devices. 2. Legacy groups and endpoints. 3. Legacy rules. 4. Legacy topic publish. 5. Legacy event harvesting. 6. Legacy access keys. 7. Legacy consumer groups. | AWS / legacy | IoT API, Rollback Handler | F01, F02, F08, F15 | V (legacy contract matrix not covered by the foundation documents) |

### P3 – Lower Priority or Specialized

| Priority | Major Feature | Subfeatures / Capabilities | Functional Scope | Related Services | Dependencies | Discovery Status |
| --- | --- | --- | --- | --- | --- | --- |
| P3 | **F27 Device Logs Retrieval** | 1. Log query by client and time window (S3, hour-partitioned). 2. Bookmark pagination. | AWS | IoT API | F02, F03 | PV: the read side is verified; the S3 log producer isn't in either repo |
| P3 | **F28 Device SKU Icon Proxy** | 1. Icon lookup from the Product Catalog Service (PCS) using the user's token. | Internal / portal | IoT API | PCS, F03 | VC |
| P3 | **F29 Event Metrics Aggregation** | 1. Per-minute message count and size metrics. 2. Classification as publish versus shadow. | AWS | Events Stream Trigger | F15 | VC (no consumer found) |
| P3 | **F30 Data Migration and Live Sync** | 1. Live sync of relations. 2. Live sync of bootstrap records to IAM/IoT. 3. Offline relations-migration tool. | AWS | IoT Relation Migration, Bootstrap Migration, migration CLI | F18, F05 | V (whether this is still active is unknown) |
| P3 | **F31 Device Enrollment (OAuth Device Code)** | 1. Issue device and user codes. 2. Token exchange. 3. User verify, grant or deny. | Unknown | Enrollment OAuth API, Enrollment Verification API | TID, F01 | ID: separate solution, older runtime, no CI entry, excluded by the foundation documents |
| P3 | **F32 AEMP / Trimble Harvester Integrations** | 1. Integration create and update. 2. Feed-run status. 3. Raw feed retrieval. 4. Fleet feed data. 5. Assets. | Unknown | Not in the inspected repos | OEM feeds | DU |

## 1. Totals

| Priority | Major features | Subfeatures |
| --- | --- | --- |
| P0 | 8 | 50 |
| P1 | 12 | 47 |
| P2 | 6 | 25 |
| P3 | 6 | 16 |
| **Total** | **32** | **138** |

## 2. Feature Dependency Overview

```mermaid
flowchart LR
  F03[F03 Authorization] --> F01[F01 Groups]
  F03 --> F02[F02 Devices]
  F19[F19 Orchestration/Rollback] --> F01 & F02 & F08 & F09
  F01 --> F02
  F02 --> F04[F04 MQTT Access]
  F05[F05 Bootstrap] --> F02
  F02 --> F07[F07 C2D] & F11[F11 Direct Methods] & F12[F12 State]
  F01 --> F08[F08 AWS Rules] & F09[F09 Azure Routes] & F10[F10 Consumption]
  F08 --> F13[F13 Telemetry/LKS] & F15[F15 Harvesting] & F20[F20 Archival]
  F22[F22 Custom Functions] --> F08
  F15 --> F21[F21 Replay] & F29[F29 Metrics]
  F20 --> F06[F06 Firmware/OTA]
  F12 --> F17[F17 License Notify] & F23[F23 Block Notify]
  F07 --> F17
  F02 --> F14[F14 System Events] & F16[F16 Cert Expiry]
  F01 & F02 & F08 --> F18[F18 DR Replication]
```

The most depended-on features are F03, F01, F02 and F19; a regression in any of them reaches almost every other feature. F12 and F07 are delivery channels for platform notifications.

## 3. Features Spanning Both Repositories

| Feature | Control-plane repo (`iot`) | Background-services repo (`iot-bg-services`) |
| --- | --- | --- |
| F01 Groups | Group APIs, onboarding | Disaster Resource Manager, Certificate Due Manager routing |
| F02 Devices | Device APIs | Azure LifeCycle Event Processor, Disaster Resource Manager |
| F03 Authorization | API authorization | Custom Authorizer (IAM/Authz) |
| F04 MQTT access | Custom policies, open policy | Custom Authorizer |
| F05 Bootstrap | Bootstrap APIs | Bootstrap Migration |
| F06 OTA | Firmware and job APIs | OTA Firmware Processor |
| F07 Cloud-to-device | Outbound API | Azure Outbound Processor and DL Processor, Feedback Consumer |
| F08 Rules | Rule APIs | Failure Message Handler |
| F09 Azure routes | Route APIs | Azure Event and Error processors |
| F12 State | Shadow/twin APIs | System Topic Message Processor, License Events Processor |
| F13 LKS | LKS read API | Telemetry Processor |
| F15 Harvesting | Query APIs | Events Stream Trigger, Azure processors |
| F16 Certificate expiry | Device writes trigger due tracking | Certificate Due Manager |
| F17 License | Shadow/outbound APIs | License Events Processor |
| F18 DR | DR filter, replication mode | Disaster Resource Manager, Relation Live Sync |
| F20 Archival | Storage-action rules | S3 Event Trigger, Azure Storage Processor |
| F21 Replay | Replay APIs | Replay Scheduler and Processor |
| F22 Custom functions | Custom function APIs | Custom Lambda Action Processor |

F25 Profile cleanup is control-plane only: both the Events Listener and the delete API are in the `iot` repo.

## 4. Supporting Capabilities to Document Inside Other Features

| Supporting capability | Document within |
| --- | --- |
| Quotas and limits | Each feature's limits section (all) |
| DR allowlist behaviour | F07, F11, F12 (allowed) and F01/F02/F06/F08 (blocked) |
| Multi-group mode | F02 primarily, cross-referenced from F04, F12, F14, F16 |
| Rollback compensation | Cross-referenced from F01, F02, F08, F09 |
| Shared subscriptions | F10 |
| MQTT 5 options | F07 |
| Profiles fallback cache | F03 |
| API error contract and HTTP 429 mapping | Each API feature |
| Health checks, request logging, CORS, Swagger | Operational notes only, not separate features |
| Activation and reprovisioning ordering recommendation (from platform docs) | F02, F05 |
| Dead-letter handling | Inside the owning feature |

## 5. Coverage by Existing Foundation Documents

No feature is fully covered by the foundation documents, but these are substantially covered:

- **Partly covered:** F19 rollback flow, F18 DR modes and allowlist, F03 authorization model, F13 LKS merge rules, the F05 lock thresholds, and the AWS direct-method contract in F11.
- **Not to be repeated in feature documents:** service catalog, data stores, transports, platform dependencies and glossary.

Feature documents for these areas should reference the foundation rather than restate it.

## 6. Areas Requiring Further Investigation

1. **F23 Device Block:** which service consumes IAM block events and writes the shadow.
2. **F27 Device Logs:** what writes logs to S3, retention, and Azure support.
3. ~~**F31 Enrollment:** is it deployed anywhere, or retired?~~ **Resolved (2026-12-28):** `src/TrimbleCloud.IoT.Enrollment` in the `iot` repo has no commits since 2020-10-05, and neither `Jenkinsfile` nor `.github/` reference it. Treat F31 as dormant/likely retired rather than an open "ID" item; do not prioritize a feature document for it without confirming with the owning team.
4. **F32 AEMP/Harvester:** which repository owns it, and is it in NexQA's scope?
5. ~~**F30 Migration:** are the Live Sync and migration services still active?~~ **Resolved (2026-12-28):** Active. `TrimbleCloud.IoT.BootstrapMigration` (last commit 2026-06-09) and `TrimbleCloud.IoT.IoTRelationMigration` (last commit 2026-08-27) in `iot-bg-services` both have dedicated `*.LiveSync` build/publish/Whitesource stages in `Jenkinsfile`, confirming they are still actively built and deployed, not legacy.
6. **F05 probe:** does a failed probe count toward rotation locks?
7. **F29 Metrics:** who consumes `iotmetrics` (billing or observability)?
8. **F17:** behaviour for an unknown device region (currently silently succeeds), and Azure polling limits.
9. **F18:** which data, if any, replicates for Azure.

## 7. Code Changes Since Last Review (develop, as of 2026-12-28)

A re-inspection of both repos' `develop` branches was run against this plan's `2026-12-05` baseline.

- **`iot-bg-services`:** no commits since 2026-09-24 (predates the baseline) — **no drift** in any feature owned by this repo.
- **`iot`:** 25 commits since 2026-12-05. Three touch feature behavior already documented above; the rest are test-only, CODEOWNERS, or secret-rotation changes with no feature impact.
  - **F07 Cloud-to-Device Messaging** (`IOT-12660`): the Azure Outbound path now awaits the Cosmos insert before publishing to SQS, with compensation if the SQS publish fails afterward, plus new Cosmos/SQS transient-error detection; this replaces the earlier app-level SQS Polly retry. Update the F07 feature document's resilience/ordering notes when it is written.
  - **F05 Bootstrap Provisioning and Certificate Rotation** (`IOT-12896`): the bootstrap JWT validator (`src/bootstrap/app/common/jwt_validator.py`) now also accepts the **ES384** signing algorithm for device-signed rotation tokens, in addition to whatever algorithm(s) it already supported.
  - **Shared region-key mapping** (used by F01, F02, F04, F12, and other region-dispatched services) (`IOT-12761`): a region/zone-key mapping bug was fixed in `ConfigurationExtensions` and `DeviceStateDynamoClientFactory` (affects DynamoDB client selection, including shadows), after a fix → revert → re-fix cycle. Worth a quick regression check in F12 (and any other feature doc that discusses region/zone dispatch) once written.
  - Non-functional, no plan impact: `IOT-12582` (Rollback Handler SSM parameter changes), `IOT-12774` (prod Identity Token secret rotation), `IOT-12776`/`IOT-12720` (automation-test-only changes).
- **Stale doc note found in-repo:** `iot/docs/DOCS_VS_CODE_GAP_ANALYSIS.md` (untracked, generated 2026-11-10) flags `internal/iot/v2.1/device_skus` as "referenced but not implemented anywhere." That gap is already closed — `DeviceSkuController` implements `GET internal/iot/v2.1/device_skus/{sku}/icon` behind `DeviceSkuAuthorizationFilter` (landed 2026-09-21, `IOT-12516`), and it's already captured as F28 in this plan. No plan change needed beyond this note; flag to whoever owns that gap doc that item #5 in it is now resolved.

## 8. Information Gaps and Unresolved Feature Boundaries

- **Boundaries chosen in this plan that may need review:**
  - F07 (topic publish and outbound) versus F11 (direct methods): kept separate.
  - F10 consumer groups versus F09 routes: split by consumption versus routing.
  - F23 and F17 versus F12: notifications kept separate from shadow management.
  - F24 and F25: kept separate rather than one "platform events" feature.
- **Contract drift found in code (affects test generation):**
  - The central OpenAPI file omits LKS, the SKU icon endpoint and plain-text publish.
  - Open-policy add and delete are not implemented (only get and update work).
  - `/internal/iot/v2.1/groups` has no JWT check.
  - The custom-function runtime endpoint has no resource-level authorization.
- **Cannot be checked from the inspected repos:** production gateway, queue and stream settings, and TTLs.

## 9. References Used

- **Knowledge base (this repo):** `knowledge-base/foundation/*.md` (all 8 documents), `knowledge-base/features/README.md`, `knowledge-base/standards/template-and-standards.md`.
- **API repo (`iot`):**
  - Code: `src/TrimbleCloud.IoT/TrimbleCloud.IoT.Api` (32 controllers, filters, `appsettings.json`), `TrimbleCloud.IoT.Core.V2` (services, orchestrators, validators including the DataOcean deprecation rules), `Data.V2`, `Model.V2`, `RollbackHandler`, `TrimbleCloud.IoT.EventsListner`, `src/bootstrap/app`, `src/TrimbleCloud.IoT.Enrollment`.
  - Contracts and docs: `swagger/*.yaml`, `docs/api/openapi.yaml`, `docs/design/*`, `docs/architecture/*`, `Jenkinsfile`.
- **Background-services repo (`iot-bg-services`):** all 25 project folders, including the nested dead-letter and failure processors, the `PlatformEventProcessor` shipment processor, `scripts/TrimbleCloud.IoT.IotCoreRelationsMigration`, and `docs/` (service catalog, design, event schemas, ADRs, follow-up tasks).
- **Platform-KB MCP:**
  - `iot-1.0.1` library, all six pages: concepts, how-to guides, reference and release notes. The release notes covered here run from Dec 2025 to Oct 2026, including multi-group, LKS, File Service migration, license via TLS, PCS proxy, outbound DL processor, Live Sync, ArrowHead and account-level authorization.
  - `platform-boundaries-stage` (IoT, IAM and TID boundaries).
- **Re-review pass (2026-12-28):** `git log develop --since=2026-12-05` for both repos (commit- and file-level); `iot/docs/DOCS_VS_CODE_GAP_ANALYSIS.md` (untracked); `iot/docs/design/IOT_CONTROL_PLANE_FEATURE_ANALYSIS.md` and `iot-bg-services/docs/design/IOT_BG_SERVICES_FEATURE_ANALYSIS.md` as an independent cross-check of feature coverage; last-commit dates for `TrimbleCloud.IoT.Enrollment`, `TrimbleCloud.IoT.BootstrapMigration`, and `TrimbleCloud.IoT.IoTRelationMigration`; `Jenkinsfile` in both repos for CI/deployment-activity evidence. See [Code Changes Since Last Review](#7-code-changes-since-last-review-develop-as-of-2026-12-28) above. No new major feature was found; both repos have full 1:1 coverage against the existing F01-F32 inventory.

## 10. Background Service Deep-Dive Plan (KB Redesign, 2026-12-28)

Section 3 and the foundation's [Services and Components Catalog](../knowledge-base/foundation/services-and-components.md) only name each background service and give it one line of responsibility. That is enough to know a service is *in scope* for a feature, but not enough to test it directly: it is missing the trigger contract, retry/dead-letter behavior, idempotency/ordering guarantees, and what to observe for pass/fail.

**KB redesign:** a new `service` document category and template were added so this depth lives in one place per processor instead of being duplicated (or omitted) across every feature document that touches it. See [Document Template and Content Standards — Standard Background Service Document Template](../knowledge-base/standards/template-and-standards.md#standard-background-service-document-template) and the new [Background Service Knowledge Index](../knowledge-base/services/README.md), which carries the full prioritized backlog of all background processors in both repos.

**First batch approved for writing** (backs the P0 synchronous-authorization, OTA, and cloud-to-device flows):

| Service | Repo | Primary Feature(s) |
| --- | --- | --- |
| Custom Authorizer | `iot-bg-services` | F03, F04 |
| Disaster Resource Manager | `iot-bg-services` | F18 (supports F01, F02) |
| OTA Firmware Processor | `iot-bg-services` | F06 |
| Azure Outbound Processor + Azure Outbound DL Processor | `iot-bg-services` | F07 |
| Feedback Consumer | `iot-bg-services` | F07 |
| Failure Message Handler | `iot-bg-services` | F08 |
| Bootstrap Migration (LiveSync) | `iot-bg-services` | F05 (sync path), F30 |

Remaining services (P1–P3) are listed with the same priority ordering in the [Background Service Knowledge Index](../knowledge-base/services/README.md). As each is written, the owning feature document's "Impacted Services and Components" table should link to it instead of restating trigger/retry detail inline.

## Completeness Statement

- **Inspected:** every controller, every background-service deployable, and all Platform-KB IoT documents.
- **Not inspected in depth:** individual unit tests, the LocalSetup mocks, and the infrastructure configuration, which lives outside the inspected repos.

## Next Steps (Pending Approval)

1. Confirm or adjust priorities and the feature boundaries in section 7.
2. Decide whether F31 (Enrollment) and F32 (AEMP/Harvester) stay in scope.
3. Update the backlog in [Feature Knowledge Index](../knowledge-base/features/README.md) from the approved inventory.
4. Write feature documents one at a time, P0 first, following the KB template and standards.
5. Write the "Up Next" batch of background service deep-dive documents from section 10, then continue through the [Background Service Knowledge Index](../knowledge-base/services/README.md) backlog in priority order.