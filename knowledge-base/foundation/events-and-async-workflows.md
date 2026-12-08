---
id: foundation-events-and-async-workflows
title: Trimble IoT Events and Asynchronous Workflows
category: foundation
domain: iot
services:
  - IoT Control Plane API
  - Rollback Handler
  - Events Listener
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
status: foundational
last_updated: 2026-11-29
tags:
  - events
  - async
  - workflows
  - sqs
  - dynamodb-streams
  - event-hubs
  - rollback
  - dlq
---

# Trimble IoT Events and Asynchronous Workflows

## Event Transport Architecture

The Trimble IoT Platform coordinates asynchronous work across services without using SNS or EventBridge in application code. Instead, all asynchronous messaging flows through six transport mechanisms:

| Transport | Primary Usage in Trimble IoT | Ordering and Delivery Characteristics |
| --- | --- | --- |
| **Amazon SQS (Standard)** | Async control-plane handoffs (rollback compensation, OTA firmware preparation, Custom Function provisioning, Azure outbound C2D delivery, AWS IoT Rule error queues, telemetry ingest, per-group consumer delivery). | At-least-once delivery; best-effort ordering. Selected processors (`Telemetry Processor`, `Shipment Failure Processor`) use partial-batch failure reporting. |
| **Amazon SQS (FIFO)** | Ordered workflows: Event Replay (`iot-replay.fifo`, grouped by replay job ID), DR failure retries (grouped by request ID), Bootstrap Migration (`iot-bootstrap-dlq.fifo`), and IoT Relation Migration (constant group `relation-migration`). | Strictly ordered within each message group; at-least-once / deduplicated delivery depending on infrastructure queue settings. |
| **DynamoDB Streams** | Change-data-capture triggers on `iotcore` (DR replication, certificate due tracking), `iotcertificatesdue` (expiry notification delivery), `iotevents` (TTL enrichment and metrics aggregation), and `iotreplay` (replay scheduling). | Ordered per partition key; delivered in batches to Lambda consumers. |
| **AWS IoT Rules and MQTT Topics** | Device telemetry ingestion, AWS system topics (connection, subscription, shadow), per-group MQTT lifecycle/shadow/error delivery, replay output (`iot-replay-telemetry-{groupId}`), and Firehose archival. | Real-time broker routing; failed rule actions forward to error SQS queues (`iot-error`, `iot-error-encoded`). |
| **Azure Event Hubs and Blob Triggers** | Azure inbound telemetry (`storagehub`), Azure errors (`iot-error`), Azure IoT Hub lifecycle and feedback streams, and Blob capture forwarding (`events/{name}`). | Partitioned stream consumption (Event Hubs) or blob creation trigger (Blob Storage); dedicated dead-letter hubs (`storagehub-dlh`, `iot-error-dlh`). |
| **Trimble Event Service** | Platform-wide CloudEvents consumption for legacy Profiles deletions (`Events Listener` via WebSocket), license events (`License Events Processor`), and hardware shipment events (`Shipment Event Processor`). | 30-day retention; supports WebSocket, HTTP pull, and Kafka consumers; ACK wait 5s–1h, max 500 unacknowledged messages. |

## Core End-to-End Asynchronous Workflows

### 1. Multi-Step Control-Plane Provisioning and Rollback Compensation
1. A control-plane write API (such as creating a Device, Device Group, Rule, or Route) orchestrates sequential writes across AWS/Azure cloud APIs, `iotcore`, and `iot_relations`.
2. As each step succeeds, a compensating rollback action is recorded.
3. If a later step fails, the API publishes the accumulated rollback actions to the SQS rollback queue and returns an error to the caller.
4. The **Rollback Handler** consumes the message and executes compensating steps in reverse order.
5. If a rollback step fails, execution halts for that message, the primary queue message is deleted, and the remaining unfinished rollback steps are sent to an application-level rollback dead-letter queue for inspection/remediation.
6. *Exception:* Rollback compensation is intentionally bypassed when the API operates in **Replication Mode**.

### 2. AWS Device Telemetry Validation, Metrics, and Last-Known-State (LKS)
1. A field device publishes telemetry over MQTT to AWS IoT Core.
2. Configured AWS IoT Rules write raw event records to regional `iotevents`, route to consumer SQS/MQTT/Firehose endpoints, and enqueue telemetry messages to `iot-telemetry-ingest`.
3. **Events Stream Trigger** reacts to `iotevents` inserts, sets event TTL metadata, and aggregates minute-level counts and payload sizes into `iotmetrics`. *(Note: `Events Stream Trigger` is triggered by IoT Rule writes and AWS direct-messaging writes to `iotevents`, not by control-plane writes to `iotcore`.)*
4. **Telemetry Processor** consumes `iot-telemetry-ingest` in partial batches, validates payloads against the platform telemetry schema, updates `validated` and `schemaValid` flags on raw `iotevents` records, and merges valid leaf readings into regional `iot_telemetry_state_{us, ap, eu}` using per-leaf Last-Write-Wins (LWW) and optimistic `version` locking.
5. Invalid or unprocessable poison messages are routed to `iot-telemetry-dlq`.
6. Applications retrieve the latest merged state via `GET /iot/v2.1/devices/{deviceId}/last_known_state`.

### 3. AWS System Events and Error Routing
1. Device connect/disconnect, subscription, and shadow update events fire AWS IoT Core system topics.
2. **System Topic Message Processor** enriches each event and fans it out to the associated group's SQS queue (`iot-{groupId}-lifecycle`, `iot-{groupId}-shadow`) or MQTT topic (`iot-lifecycle-{groupId}`, `iot-shadow-{groupId}`). In Multi-Group mode, events fan out to all associated groups.
3. CloudWatch IoT error logs trigger **Error Handler**, which resolves affected devices/groups and delivers structured error notifications to per-group error SQS queues or MQTT topics.
4. Failed AWS IoT Rule actions route to `iot-error` or `iot-error-encoded`, where **Failure Message Handler** archives or delivers diagnostic records.

### 4. OTA Firmware Preparation and Update Lifecycle (AWS)
1. An application uploads a digitally signed firmware binary to DataOcean/File Service and registers it via `POST /iot/v2.1/jobs/ota_firmware`.
2. The IoT Control Plane API persists the firmware record in initial pending state and enqueues a preparation message to SQS.
3. **OTA Firmware Processor** resolves the parent Device Group via `iotrelations`, prepares the firmware artifact and AWS IoT Stream, and updates the firmware status to `SUCCESS` (or failure state).
4. Once firmware reaches `SUCCESS`, the application creates an OTA Update Job via `POST /iot/v2.1/jobs/ota` targeting devices or a group.
5. Devices receive job notifications over MQTT and report execution progress (`QUEUED`, `IN_PROGRESS`, terminal states).
6. Deleting an OTA job (`DELETE /iot/v2.1/jobs/ota/{id}`) initiates AWS asynchronous deletion (`DELETION_IN_PROGRESS`) and removes the control-plane record immediately.

### 5. Event Replay Scheduling and Execution (AWS)
1. An application creates a replay job via `POST /iot/v2.1/jobs/replay`, inserting a record into `iotreplay`.
2. DynamoDB Stream on `iotreplay` triggers **Replay Event Scheduler**, which creates schedules and sends ordered replay work items to FIFO queue `iot-replay.fifo` grouped by replay job ID.
3. **Replay Event Processor** long-polls `iot-replay.fifo`, queries stored historical events matching the requested time window and filters, republishes them to MQTT topic `iot-replay-telemetry-{groupId}`, and updates replay bookmarks, counters, and status in `iotreplay`.

### 6. Certificate Renewal Notification Flow
1. Creating or updating a device in `iotcore` triggers **Certificate Due Manager** via DynamoDB Stream, which writes a scheduled reminder record to `iotcertificatesdue`.
2. When the reminder record expires/is removed via TTL on `iotcertificatesdue`, the second stream handler in **Certificate Due Manager** sends renewal notifications to the device's associated group(s) over MQTT, SQS, or Azure Event Hubs.
3. Delivery failures are sent to an application dead-letter queue.

### 7. Azure Inbound, Outbound C2D, Feedback, and Archival Flows
1. **Inbound events & errors:** Azure IoT Hub routes device telemetry to Event Hub `storagehub` (**Azure Event Processor**) and errors to `iot-error` (**Azure Error Event Processor**), persisting both into Azure Cosmos DB (`iot.iotevents`). Unprocessable messages route to dead-letter Event Hubs (`storagehub-dlh`, `iot-error-dlh`).
2. **Lifecycle sync:** Azure IoT Hub lifecycle notifications flow via Event Hub to **Azure LifeCycle Event Processor**, which updates device lifecycle state in `iotcore`.
3. **Outbound C2D & feedback:** `POST /iot/v2.1/devices/{deviceId}/outbound_messages` queues a message in SQS; **Azure Outbound Processor** delivers it to Azure IoT Hub and records status in Cosmos DB. **Feedback Consumer** reads IoT Hub feedback, forwards it to Event Hubs, and updates final delivery status in Cosmos DB. **Azure Outbound DL Processor** filters false-positive DLQ messages whose Cosmos DB status is already resolved.
4. **DataOcean archival:** Azure Event Hubs Capture writes Avro blobs to Azure Blob Storage (`events/{name}`), triggering **Azure Storage Processor** to forward files into DataOcean. (On AWS, Firehose writes batches to S3 and **S3 Event Trigger** forwards files to DataOcean.)

### 8. Platform Event Integrations (Profiles, Licenses, Shipments)
1. **Legacy Profile Deletion:** **Events Listener** receives Profiles deletion notifications (`com.trimble.tcp.profiles`, version `v1.0`) over WebSocket from Trimble Event Service and calls the IoT Control Plane API to delete corresponding modern or legacy IoT devices.
2. **Hardware Shipments:** **Shipment Event Processor** consumes `device-shipped` events from Trimble Event Service and searches, creates, patches, or transfers devices in IAM. Failed events route to SQS for **Shipment Failure Processor** (partial-batch retry).
3. **Licenses:** **License Events Processor** consumes license events from Trimble Event Service and applies downstream IoT side effects, routing failures to its dead-letter processor.

### 9. Cross-Region Disaster Recovery Replication
1. Resource changes in `iotcore` trigger **Disaster Resource Manager** via DynamoDB Stream.
2. **Disaster Resource Manager** fetches associated relations (retrying transient relation lookup misses) and invokes the paired DR region's IoT Control Plane API in **Replication Mode** to replicate devices, rules, consumer groups, and relations.
3. Failed replications are sent to a FIFO DR retry queue grouped by request ID. In migration mode, stream records also feed **IoT Relation Migration** (`relation-migration` group) to sync inserts and removals (skipping modifies).

## Delivery Semantics and Failure Handling Risks

- **No uniform idempotency standard:** Most queues and streams guarantee at-least-once delivery, meaning duplicate delivery can occur during retries or failovers. Idempotency varies by processor (for example, `Telemetry Processor` uses LWW + optimistic version locking, while other processors may repeat side effects).
- **Silent per-record exception swallowing:** **Replay Event Scheduler** swallows per-record exceptions during stream batch processing, which can leave a newly created replay job permanently unscheduled without surfacing a stream failure alarm.
- **Non-atomic stream-to-relation timing:** When `iotcore` triggers **Disaster Resource Manager** or **OTA Firmware Processor**, the corresponding `iot_relations` edge may not yet be committed or visible, making relation lookup retries critical.
- **External redrive and batch configuration:** Actual SQS visibility timeouts, max receive counts, DLQ redrive targets, and DynamoDB Stream bisect/retry policies live in external infrastructure configuration (`[Requires Clarification: exact production queue retry, timeout, and DLQ redrive settings]`).

## QA Considerations for Asynchronous Workflows

- **Verify eventual state convergence:** Always assert final database, cloud-resource, and consumer-queue states after async delays rather than relying solely on initial HTTP `200`/`201`/`202` responses.
- **Duplicate message injection:** Test duplicate event delivery on key processors (telemetry LKS, Azure outbound delivery, shipment events, rollback handler, DR replication) to confirm safe idempotent behavior or document duplicate side effects.
- **Poison message and DLQ routing:** Send malformed payloads (such as invalid telemetry JSON, duplicate JSON keys, missing firmware files, or broken external dependencies) and verify messages land in the expected DLQ without blocking healthy messages in the same batch.
- **Out-of-order delivery:** Specifically test older-timestamp telemetry arriving after newer telemetry to verify per-leaf LWW preserves newer values while still updating untouched leaves.
- **Partial-failure rollback testing:** Simulate downstream cloud failures mid-provisioning to confirm `Rollback Handler` cleans up earlier steps and leaves no orphaned records in `iotcore` or `iot_relations`.

## Items Requiring Clarification

- `[Requires Clarification]` Production SQS visibility timeouts, max retry counts, DLQ retention windows, and alarm thresholds across all queues.
- `[Requires Clarification]` Replay Event Scheduler operational recovery procedure when a stream record fails silently.
- `[Requires Clarification]` Exact idempotency and deduplication guarantees for `Events Listener`, `License Events Processor`, and `Rollback Handler`.
- `[Requires Clarification]` Maximum acceptable end-to-end latency SLOs for telemetry LKS visibility, OTA firmware preparation, Azure outbound delivery, and DR replication lag.

## Related Knowledge Base Documents

- [IoT Services and Components Catalog](./services-and-components.md)
- [IoT Data Model and Persistence](./data-model-and-persistence.md)
- [IoT Disaster Recovery and Quotas](./disaster-recovery-and-quotas.md)
- [IoT Platform Dependencies](./platform-dependencies.md)
