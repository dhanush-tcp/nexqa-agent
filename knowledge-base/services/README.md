---
id: services-index
title: Trimble IoT Background Service Knowledge Index
category: index
domain: iot
status: active
last_updated: 2026-12-28
tags:
  - services
  - background-services
  - index
  - roadmap
  - nexqa
---

# Trimble IoT Background Service Knowledge Index

## Purpose

This directory stores deep-dive, integration-contract-level documentation for individual IoT background processors (AWS Lambdas, Azure Functions, and long-running workers with no public HTTP surface), following the [Standard Background Service Document Template](../standards/template-and-standards.md#standard-background-service-document-template).

These documents exist alongside, not instead of, the [Feature Knowledge Index](../features/README.md). A feature document tells the end-to-end business story ("what can happen and why"); a service document tells the integration contract a QA engineer needs to test that processor directly ("what to trigger, how it can fail, what to check"). Feature documents link here for depth instead of restating trigger, retry, or dead-letter behavior inline.

Every background processor already has a one-line entry in [IoT Services and Components Catalog](../foundation/services-and-components.md). This index tracks which of those processors have been expanded into a full deep-dive document, and in what order.

## Why a Separate Document Type

Several background services are shared by more than one feature (for example, `EventsStreamTrigger` serves both F15 harvesting-adjacent retention and F29 metrics; `AzureEventProcessor` serves both F09 Azure routes and F15 harvesting). Writing full trigger/retry/dead-letter/idempotency detail inside every owning feature document would duplicate or drift. A single service document per processor (or tightly coupled processor + dead-letter pair) is the single source of truth for that integration contract; feature documents link to it.

## Deep-Dive Backlog

Priority mirrors the feature priority in the [Feature Knowledge Index](../features/README.md) and [NexQA IoT Feature Discovery and Prioritization Plan](../../plans/iot-feature-inventory-plan.md), except where a processor is being pulled forward because it backs a P0 feature end-to-end. "Up Next" is the first batch approved for writing (2026-12-28): the services directly behind the P0 synchronous-authorization, OTA, and cloud-to-device flows.

### Up Next (first batch)

| Service | Repo | Runtime | Primary Feature(s) | Status |
| --- | --- | --- | --- | --- |
| [Custom Authorizer](./service-custom-authorizer.md) | `iot-bg-services` | AWS Lambda (Python) | F03 Authorization, F04 MQTT Access | Draft |
| [Disaster Resource Manager](./service-disaster-resource-manager.md) | `iot-bg-services` | AWS Lambda | F18 DR Replication (supports F01, F02) | Draft |
| [OTA Firmware Processor](./service-ota-firmware-processor.md) | `iot-bg-services` | AWS Lambda | F06 Firmware/OTA | Draft |
| [Azure Outbound Processor + Azure Outbound DL Processor](./service-azure-outbound-processor.md) | `iot-bg-services` | AWS Lambda (pair) | F07 Cloud-to-Device Messaging | Draft |
| [Feedback Consumer](./service-feedback-consumer.md) | `iot-bg-services` | Long-running worker | F07 Cloud-to-Device Messaging | Draft |
| [Failure Message Handler](./service-failure-message-handler.md) | `iot-bg-services` | AWS Lambda | F08 AWS Message Routing Rules | Draft |
| [Bootstrap Migration (LiveSync)](./service-bootstrap-migration-livesync.md) | `iot-bg-services` | AWS Lambda | F05 Bootstrap (sync path), F30 Migration | Draft |
| [Scheduled Device Transfer Processor](./service-scheduled-device-transfer-processor.md) | `iam/devices` | AWS Lambda (SQS-triggered) | F24 Device Account Transfer | Draft |

### P1

| Service | Repo | Runtime | Primary Feature(s) | Status |
| --- | --- | --- | --- | --- |
| [Azure LifeCycle Event Processor](./service-azure-lifecycle-event-processor.md) | `iot-bg-services` | Long-running worker (Kafka-protocol Event Hub consumer; cataloged as "Console app / Azure Function" but verified as a container worker) | F02 Device Activation and Lifecycle | Draft |
| [Azure Event Processor + Azure DL Event Processor](./service-azure-event-processor.md) | `iot-bg-services` | Azure Function (pair) | F09 Azure Routes and Event Hubs | Draft |
| [Azure Error Event Processor + Azure DL Error Event Processor](./service-azure-error-event-processor.md) | `iot-bg-services` | Azure Function (pair) | F09 Azure Routes and Event Hubs | Draft |
| [System Topic Message Processor](./service-system-topic-message-processor.md) | `iot-bg-services` | AWS Lambda | F14 System Event and Error Notifications (supports F12) | Draft |
| [Error Handler](./service-error-handler.md) | `iot-bg-services` | AWS Lambda (Python) | F14 System Event and Error Notifications | Draft |
| [Telemetry Processor](./service-telemetry-processor.md) | `iot-bg-services` | AWS Lambda | F13 Telemetry Validation and LKS | Draft |
| [Certificate Due Manager](./service-certificate-due-manager.md) | `iot-bg-services` | AWS Lambda | F16 Certificate Expiry Notifications | Draft |
| [License Events Processor + License Events DL Processor](./service-license-events-processor.md) | `iot-bg-services` | Long-running worker + Lambda (pair) | F17 Platform License Event Notifications | Draft |
| [S3 Event Trigger](./service-s3-event-trigger.md) | `iot-bg-services` | AWS Lambda | F20 Telemetry Archival and File Storage Export | Draft |
| [Azure Storage Processor](./service-azure-storage-processor.md) | `iot-bg-services` | Azure Function | F20 Telemetry Archival and File Storage Export | Draft |
| [Rollback Handler](./service-rollback-handler.md) | `iot` | AWS Lambda | F19 Provisioning Orchestration and Rollback | Draft |

### P2

| Service | Repo | Runtime | Primary Feature(s) | Status |
| --- | --- | --- | --- | --- |
| [Replay Event Scheduler](./service-replay-event-scheduler.md) | `iot-bg-services` | AWS Lambda | F21 Event Replay (no published feature document yet) | Draft |
| [Replay Event Processor](./service-replay-event-processor.md) | `iot-bg-services` | Long-running container worker | F21 Event Replay (no published feature document yet) | Draft |
| [Custom Lambda Action Processor](./service-custom-lambda-action-processor.md) | `iot-bg-services` | AWS Lambda | F22 Custom Functions (no published feature document yet; see F08) | Draft |
| [Shipment Event Processor + Shipment Failure Processor](./service-shipment-event-processor.md) | `iot-bg-services` | Long-running worker + Lambda (pair) | F24 Hardware Shipment Device Registration (no published feature document yet — **numbering conflict**: distinct from the published "F24 Device Account Transfer" feature document) | Draft |
| [Events Listener](./service-events-listener.md) | `iot` | Long-running worker | F25 Legacy Profiles Deletion Cleanup (no published feature document yet) | Draft |

### P3

| Service | Repo | Runtime | Primary Feature(s) | Status |
| --- | --- | --- | --- | --- |
| [Events Stream Trigger](./service-events-stream-trigger.md) | `iot-bg-services` | AWS Lambda | F29 Event Metrics Aggregation (no published feature document yet; supports F15 retention) | Draft |
| [IoT Relation Migration (LiveSync)](./service-iot-relation-migration-livesync.md) | `iot-bg-services` | AWS Lambda | F30 Data Migration and Live Sync (no published feature document yet; supports F18) | Draft |
| [IoT Core Relations Migration (offline CLI)](./service-iot-core-relations-migration-cli.md) | `iot-bg-services` (`scripts/`) | Offline console tool | F30 Data Migration and Live Sync (no published feature document yet) | Draft |

## How to Expand This Index Incrementally

1. Pick the next service from the backlog above, starting with "Up Next."
2. Confirm its owning feature document already exists (or write the feature narrative first if the feature document itself is still missing) — a service document assumes the business context is told there, not repeated here.
3. Write the service document under `services/` following the [Standard Background Service Document Template](../standards/template-and-standards.md#standard-background-service-document-template).
4. Update this table's **Status** column to `Draft` then `Published`, and add the document link in the relevant priority section.
5. Update the owning feature document's "Impacted Services and Components" table to link to the new service document instead of restating its trigger/retry/dead-letter behavior inline.
6. Explicitly mark any undocumented, infrastructure-only, or ambiguous behavior (retry counts, batch sizes, redrive policy) with `[Requires Clarification: <short summary>]`.

## Related Knowledge Base Documents

- [Trimble IoT Knowledge Base Index](../README.md)
- [Feature Knowledge Index](../features/README.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [Document Template and Content Standards](../standards/template-and-standards.md)
- [NexQA IoT Feature Discovery and Prioritization Plan](../../plans/iot-feature-inventory-plan.md)
