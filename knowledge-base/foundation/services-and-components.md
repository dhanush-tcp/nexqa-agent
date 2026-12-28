---
id: foundation-services-and-components
title: Trimble IoT Services and Components Catalog
category: foundation
domain: iot
services:
  - IoT Control Plane API
  - Bootstrap Configuration API
  - Bootstrap Certificate API
  - Rollback Handler
  - Events Listener
  - Custom Authorizer
  - Telemetry Processor
  - System Topic Message Processor
  - Events Stream Trigger
  - Failure Message Handler
  - Error Handler
  - OTA Firmware Processor
  - Custom Lambda Action Processor
  - Certificate Due Manager
  - Replay Event Scheduler
  - Replay Event Processor
  - Disaster Resource Manager
  - S3 Event Trigger
  - Azure Storage Processor
  - Azure Event Processor
  - Azure Error Event Processor
  - Azure LifeCycle Event Processor
  - Azure Outbound Processor
  - Azure Outbound DL Processor
  - Feedback Consumer
  - License Events Processor
  - Shipment Event Processor
  - Bootstrap Migration
  - IoT Relation Migration
status: foundational
last_updated: 2026-11-29
tags:
  - services
  - components
  - control-plane
  - background-services
  - catalog
---

# Trimble IoT Services and Components Catalog

## Purpose

This catalog maps every verified control-plane deployable and background processor in the Trimble IoT Platform to its functional responsibility, trigger mechanism, and downstream outcomes. QA engineers can use this catalog to identify which services are impacted by a requirement or failure.

## Control-Plane Deployable Services

The IoT Control Plane hosts synchronous HTTP APIs plus two in-boundary asynchronous support components:

| Service | Runtime Model | Trigger | Primary Functional Responsibility |
| --- | --- | --- | --- |
| **IoT Control Plane API** | Web API service | Synchronous HTTPS REST requests (`iot/v2.1/*`, `/legacy/*`, `/admin/*`, `/internal/*`) | Orchestrates device, group, policy, state, messaging, direct method, rule/route, event/log harvesting, replay, firmware/OTA, custom function, and access credential workflows across AWS and Azure. |
| **Bootstrap Configuration API** | Web API service | Synchronous HTTPS REST requests (`/bootstrap/configurations/{id}`) | Manages device bootstrap configurations including public keys, hardware metadata, connection context, and rotation lock status. |
| **Bootstrap Certificate API** | Web API service | Synchronous HTTPS REST requests (`/v1/certificates`, `/v1/certificates/probe`) | Verifies device-signed JWT proofs against stored public keys, enforces rotation thresholds and locks, and issues rotated X.509 certificates. |
| **Rollback Handler** | AWS Lambda | SQS rollback queue | Executes queued compensating rollback actions when a multi-step control-plane provisioning workflow fails mid-execution; forwards unfinished steps to an application-level rollback dead-letter queue on repeated failure. |
| **Events Listener** | Long-running worker | Trimble Event Service WebSocket subscription | Listens for legacy Profiles deletion events and invokes IoT device deletion (current or legacy paths) to clean up orphaned IoT resources. |

## Background Services by Functional Area

IoT Background Services expose **no public HTTP endpoints**. Each processor runs independently as an AWS Lambda, container worker, or Azure Function triggered by cloud streams, queues, rules, blobs, or platform events.

### Security and MQTT Access Services

| Service | Runtime Model | Trigger | Primary Functional Responsibility |
| --- | --- | --- | --- |
| **Custom Authorizer** | AWS Lambda (Python) | AWS IoT Core custom authentication request | Validates TID bearer JWTs, distinguishes device versus application identities, enforces region binding and Authz/IAM permissions for applications, and returns least-privilege AWS IoT MQTT policies (with multi-group policy union). |

### Telemetry, Metrics, and System-Event Processing Services

| Service | Runtime Model | Trigger | Primary Functional Responsibility |
| --- | --- | --- | --- |
| **Telemetry Processor** | AWS Lambda | Regional telemetry ingest SQS queue (`iot-telemetry-ingest`) with partial-batch reporting | Validates device telemetry payloads against the Trimble platform telemetry schema, marks validation flags on raw regional event records, and computes per-device Last-Known-State (LKS) using per-leaf timestamp Last-Write-Wins merging. Routes poison messages to a telemetry dead-letter queue. |
| **System Topic Message Processor** | AWS Lambda | AWS IoT Rules on system topics (connection, subscription, shadow events) | Enriches AWS lifecycle, subscription, and shadow events and fans them out to each associated group's SQS queue or MQTT topic (supports multi-group fan-out behind a feature flag). |
| **Events Stream Trigger** | AWS Lambda | DynamoDB Stream inserts on regional event tables (`iotevents`) | Enriches event records with time-to-live (TTL) expiration metadata and writes minute-level event count and payload size aggregates to the metrics store (`iotmetrics`). |
| **Failure Message Handler** | AWS Lambda | AWS IoT Rule error SQS queues (`iot-error`, `iot-error-encoded`) | Processes failed IoT Rule action deliveries and routes diagnostic records to archival streams (Firehose), event tables, or consumer queues. |
| **Error Handler** | AWS Lambda (Python) | CloudWatch Logs subscription filter | Parses AWS IoT Core error log entries, identifies affected devices and groups, and delivers structured error notifications to per-group SQS queues or MQTT error topics. |

### Asynchronous Provisioning and Lifecycle Services

| Service | Runtime Model | Trigger | Primary Functional Responsibility |
| --- | --- | --- | --- |
| **OTA Firmware Processor** | AWS Lambda | SQS queue fed by IoT Control Plane API | Asynchronously downloads/prepares registered firmware artifacts from DataOcean/File Service, creates AWS IoT Streams and firmware resources, resolves parent groups via the relations store, and updates firmware preparation status. |
| **Custom Lambda Action Processor** | AWS Lambda | SQS queue fed by IoT Control Plane API | Asynchronously provisions and packages customer-supplied Custom Function parser Lambdas and updates the control-plane record with the provisioned function identifier and status. |
| **Certificate Due Manager** | AWS Lambda (two stream handlers) | DynamoDB Streams on the Core Resource Store and Certificate Due Store | Schedules certificate renewal reminders when devices are created or updated, and sends renewal notifications over MQTT, SQS, or Azure Event Hubs when certificate due records expire; routes failed notifications to an application dead-letter queue. |

### Event Replay and Disaster Recovery Services

| Service | Runtime Model | Trigger | Primary Functional Responsibility |
| --- | --- | --- | --- |
| **Replay Event Scheduler** | AWS Lambda | DynamoDB Stream inserts on the Replay Store (`iotreplay`) | Creates replay execution schedules and enqueues ordered replay work items to a FIFO replay queue (`iot-replay.fifo`) grouped by replay job identifier. |
| **Replay Event Processor** | Long-running container worker | Long-polling FIFO replay queue (`iot-replay.fifo`) | Reads historical events for the requested time window and filters, republishes them to the group's replay MQTT topic (`iot-replay-telemetry-{groupId}`), and updates replay status, bookmarks, and event counters. |
| **Disaster Resource Manager** | AWS Lambda | DynamoDB Stream on the Core Resource Store (`iotcore`) | Replicates device, rule, consumer group, and relation changes to the paired DR region via the IoT Control Plane API in replication mode; retries transient relation lookups and routes failures to a FIFO DR retry queue. |

### File Archival and Azure Pipeline Services

| Service | Runtime Model | Trigger | Primary Functional Responsibility |
| --- | --- | --- | --- |
| **S3 Event Trigger** | AWS Lambda | Amazon S3 object creation events | Forwards archived AWS telemetry/event objects from S3 into DataOcean. |
| **Azure Storage Processor** | Azure Function | Azure Blob Storage trigger (`events/{name}`) | Forwards captured Azure event blobs into DataOcean. |
| **Azure Event Processor** | Azure Function | Azure Event Hub (`storagehub` and dead-letter hub `storagehub-dlh`) | Persists inbound Azure device telemetry/events into Azure Cosmos DB (`iot.iotevents`). |
| **Azure Error Event Processor** | Azure Function | Azure Event Hub (`iot-error` and dead-letter hub `iot-error-dlh`) | Persists Azure device and routing error events into Azure Cosmos DB. |
| **Azure LifeCycle Event Processor** | Azure Function | Azure Event Hub (IoT Hub lifecycle feed) | Synchronizes Azure device lifecycle changes back into the IoT Core Resource Store (`iotcore`). |
| **Azure Outbound Processor** | AWS Lambda | SQS outbound queue fed by IoT Control Plane API | Delivers queued cloud-to-device messages to Azure IoT Hub and records initial delivery state in Azure Cosmos DB. |
| **Azure Outbound DL Processor** | AWS Lambda | Dead-letter queue for Azure outbound messages | Inspects failed outbound messages against Azure Cosmos DB and suppresses false-positive dead-letter entries when Cosmos DB already shows a resolved delivery status. |
| **Feedback Consumer** | Long-running container worker | Azure IoT Hub message feedback receiver | Receives device delivery feedback (completed, expired, rejected) from Azure IoT Hub, forwards feedback to Event Hubs, and updates message status in Azure Cosmos DB. |

### Platform Event Integration and Data Migration Services

| Service | Runtime Model | Trigger | Primary Functional Responsibility |
| --- | --- | --- | --- |
| **License Events Processor** (and DL Processor) | Long-running worker + DL worker | Trimble Event Service (Kafka/platform events) | Consumes platform license events and applies downstream IoT side effects; failed messages are routed for dead-letter handling (`[Requires Clarification: supported license event types and exact downstream IoT actions]`). |
| **Shipment Event Processor** (and Shipment Failure Processor) | Long-running worker + AWS Lambda (SQS partial-batch) | Trimble Event Service (`device-shipped` events) + failure SQS queue | Processes hardware shipment notifications to search, create, patch, or transfer device registrations via IAM, with dedicated partial-batch failure retry processing. |
| **Bootstrap Migration** | AWS Lambda | FIFO SQS queue (`iot-bootstrap-dlq.fifo` as DLQ) | Synchronizes migrated device bootstrap records into IAM during platform migration workflows. |
| **IoT Relation Migration** | AWS Lambda | FIFO SQS queue fed by DR stream in migration mode | Backfills and synchronizes `iotrelations` entries for resource inserts and removals (intentionally skips modify events). |

## Service-Level QA Considerations

- **No single-service testing for async capabilities:** Features such as OTA firmware registration, Custom Functions, Azure outbound messaging, Replay jobs, Certificate expiry alerts, Telemetry LKS, and DR replication require validating both the triggering API/event and the downstream background processor outcome.
- **Hidden coupling via shared stores:** Multiple services read and write the same logical stores (`iotcore`, `iotrelations`, `iotevents`, and Azure Cosmos DB). A schema or field change in one service can break downstream stream triggers or workers without failing compile-time checks.
- **DLQ visibility:** Several processors use application-level dead-letter queues or dead-letter Event Hubs (`Rollback Handler`, `Telemetry Processor`, `Certificate Due Manager`, `Disaster Resource Manager`, `Azure Event Processor`, `Azure Outbound DL Processor`, `Shipment Failure Processor`). QA investigations should check dead-letter queues whenever expected downstream state is missing.

## Items Requiring Clarification

- `[Requires Clarification]` Complete functional specification of all license event types handled by the **License Events Processor** and their exact IoT side effects.
- `[Requires Clarification]` Exact production concurrency, batch sizes, retry counts, and redrive thresholds for all SQS-triggered and DynamoDB-Stream-triggered Lambdas (configured in external infrastructure definitions).
- `[Requires Clarification]` Whether the **Bootstrap Migration** and **IoT Relation Migration** services remain active in production or are temporary migration utilities scheduled for retirement.

## Related Knowledge Base Documents

- [IoT System Overview](./system-overview.md)
- [IoT 2.1 API and AWS MQTT Architecture Diagram](./architecture-diagram.md)
- [IoT API Surface Overview](./api-surface-overview.md)
- [IoT Data Model and Persistence](./data-model-and-persistence.md)
- [IoT Events and Asynchronous Workflows](./events-and-async-workflows.md)
- [IoT Platform Dependencies](./platform-dependencies.md)
