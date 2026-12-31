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
| Custom Authorizer | `iot-bg-services` | AWS Lambda (Python) | F03 Authorization, F04 MQTT Access | Planned |
| Disaster Resource Manager | `iot-bg-services` | AWS Lambda | F18 DR Replication (supports F01, F02) | Planned |
| OTA Firmware Processor | `iot-bg-services` | AWS Lambda | F06 Firmware/OTA | Planned |
| Azure Outbound Processor + Azure Outbound DL Processor | `iot-bg-services` | AWS Lambda (pair) | F07 Cloud-to-Device Messaging | Planned |
| Feedback Consumer | `iot-bg-services` | Long-running worker | F07 Cloud-to-Device Messaging | Planned |
| Failure Message Handler | `iot-bg-services` | AWS Lambda | F08 AWS Message Routing Rules | Planned |
| Bootstrap Migration (LiveSync) | `iot-bg-services` | AWS Lambda | F05 Bootstrap (sync path), F30 Migration | Planned |

### P1

| Service | Repo | Runtime | Primary Feature(s) | Status |
| --- | --- | --- | --- | --- |
| Azure LifeCycle Event Processor | `iot-bg-services` | Console app / Azure Function | F02 Device Activation and Lifecycle | Planned |
| Azure Event Processor + Azure DL Event Processor | `iot-bg-services` | Azure Function (pair) | F09 Azure Routes and Event Hubs | Planned |
| Azure Error Event Processor + Azure DL Error Event Processor | `iot-bg-services` | Azure Function (pair) | F09 Azure Routes and Event Hubs | Planned |
| System Topic Message Processor | `iot-bg-services` | AWS Lambda | F14 System Event and Error Notifications (supports F12) | Planned |
| Error Handler | `iot-bg-services` | AWS Lambda (Python) | F14 System Event and Error Notifications | Planned |
| Telemetry Processor | `iot-bg-services` | AWS Lambda | F13 Telemetry Validation and LKS | Planned |
| Certificate Due Manager | `iot-bg-services` | AWS Lambda | F16 Certificate Expiry Notifications | Planned |
| License Events Processor + License Events DL Processor | `iot-bg-services` | Long-running worker + Lambda (pair) | F17 Platform License Event Notifications | Planned |
| S3 Event Trigger | `iot-bg-services` | AWS Lambda | F20 Telemetry Archival and File Storage Export | Planned |
| Azure Storage Processor | `iot-bg-services` | Azure Function | F20 Telemetry Archival and File Storage Export | Planned |
| Rollback Handler | `iot` | AWS Lambda | F19 Provisioning Orchestration and Rollback | Planned |

### P2

| Service | Repo | Runtime | Primary Feature(s) | Status |
| --- | --- | --- | --- | --- |
| Replay Event Scheduler | `iot-bg-services` | AWS Lambda | F21 Event Replay | Planned |
| Replay Event Processor | `iot-bg-services` | Long-running container worker | F21 Event Replay | Planned |
| Custom Lambda Action Processor | `iot-bg-services` | AWS Lambda | F22 Custom Functions | Planned |
| Shipment Event Processor + Shipment Failure Processor | `iot-bg-services` | Long-running worker + Lambda (pair) | F24 Hardware Shipment Device Registration | Planned |
| Events Listener | `iot` | Long-running worker | F25 Legacy Profiles Deletion Cleanup | Planned |

### P3

| Service | Repo | Runtime | Primary Feature(s) | Status |
| --- | --- | --- | --- | --- |
| Events Stream Trigger | `iot-bg-services` | AWS Lambda | F29 Event Metrics Aggregation (supports F15 retention) | Planned |
| IoT Relation Migration (LiveSync) | `iot-bg-services` | AWS Lambda | F30 Data Migration and Live Sync (supports F18) | Planned |
| IoT Core Relations Migration (offline CLI) | `iot-bg-services` (`scripts/`) | Offline console tool | F30 Data Migration and Live Sync | Planned |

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
