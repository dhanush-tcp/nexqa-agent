---
id: service-azure-lifecycle-event-processor
title: Trimble IoT Azure LifeCycle Event Processor Service Integration Contract
category: service
domain: iot
services:
  - Azure LifeCycle Event Processor
status: draft
last_updated: 2026-12-30
tags:
  - azure-lifecycle-event-processor
  - azure
  - iot-hub
  - event-hubs
  - kafka-protocol
  - connection-state
  - core-resource-store
  - background-service
  - long-running-worker
---

# Trimble IoT Azure LifeCycle Event Processor Service Integration Contract

## Azure LifeCycle Event Processor Service Overview and Ownership

- **Runtime model:** A **long-running console application packaged as a container**, not an Azure Function. It starts once, builds a single Event Hub consumer, and then runs an unbounded processing loop for the lifetime of the container; there is no Functions host, no per-invocation billing model, and no Functions-style trigger binding. This is a verified correction to the runtime label used elsewhere in this Knowledge Base (see [Services and Components](../foundation/services-and-components.md)), which currently lists this service's runtime model as "Azure Function." Inspection of the service's own build and deployment definition confirms it is built as a standalone container image and run with a plain process entry point, the same deployment shape as the [Feedback Consumer](./service-feedback-consumer.md) and the Replay Event Processor, not the Functions-based shape used by the Azure Event Processor or Azure Error Event Processor.
- **Deployment:** Built and published as a container image through the shared CI pipeline and pushed to the container registry. `[Requires Clarification: production container orchestration platform, replica/instance count, restart policy, and whether more than one instance runs per environment — deployment manifests are externally managed and were not found in the inspected source repository]`
- **Owning feature:** [Device Activation and Lifecycle (F02)](../features/feature-device-activation-lifecycle.md). This service is the asynchronous component behind that feature's Azure connection-state tracking capability: it is the only service that updates an Azure device's connection state and connection timestamps after activation.
- **Purpose:** The Azure LifeCycle Event Processor keeps the connection-state fields of Azure-activated devices current by consuming a continuous feed of Azure IoT Hub device-connection diagnostic log records and writing the resulting connected/disconnected state and timestamps back into the shared Core Resource Store record for that device. It has no role in device creation, deletion, certificate rotation, or any other device lifecycle action; its entire responsibility is keeping the connection-state view of an already-activated Azure device synchronized with what Azure IoT Hub actually observed.

## Azure LifeCycle Event Processor Trigger Contract

- **Trigger source:** A single Azure Event Hub, configured by name, namespace, and consumer group at startup. The service connects to this Event Hub using the Kafka-compatible protocol that Azure Event Hubs exposes (SASL/PLAIN authentication over the Event Hub's connection string), rather than the native Azure Event Hubs SDK. The configured Event Hub is populated by an Azure Monitor diagnostic log export for the IoT Hub's device-connection category; it is a platform-level log-export hub, distinct from the per-group, customer-facing "lifecycle" delivery Event Hub that device groups are given when activated (described in [Platform Dependencies](../foundation/platform-dependencies.md)). A QA engineer validating this service should not confuse the two: the group lifecycle delivery endpoint carries `deviceLifecycleEvents`/`deviceConnectionStateEvents`-style messages for application consumers, while this service's trigger hub carries raw Azure Monitor resource-log batches.
- **Delivery model:** Continuous polling/pull consumption from the Event Hub's Kafka-compatible endpoint under a single configured consumer group. Each poll can return one message, and each message is itself a batch: it contains a `records` array holding one or more individual diagnostic log entries, which the service iterates and processes one at a time. There is no partial-batch-failure reporting back to the Event Hub; offsets are committed automatically and periodically by the underlying consumer client, independent of whether the application finished processing the records in that message (see Failure, Retry, and Dead-Letter Behavior). The service subscribes to the Event Hub as a whole and lets the consumer client assign partitions; no manual partition assignment or partition-level checkpoint logic is implemented.
- **Payload shape (functional):** Each diagnostic log record carries: an operation timestamp, an operation name (for example, a device-connect or device-disconnect operation), a log category, a severity/log level, and a properties block that in turn carries the device's client identifier. Only records whose operation name identifies a device connect or device disconnect are meaningful to this service; every other operation name is read and then discarded without any further action. A device-connect record is only acted on when its severity level is Information; a device-disconnect record is acted on regardless of its severity level. The service does not process device-create or device-delete diagnostic records at all — despite being described elsewhere as syncing broader Azure "lifecycle changes," its actual scope, confirmed in the source, is limited to connection and disconnection state only.

## Azure LifeCycle Event Processor Upstream Dependencies

- **Direct producer:** Azure IoT Hub's own connection diagnostics, exported continuously to the configured Event Hub through an Azure Monitor diagnostic setting on the hub. The trigger fires whenever an Azure-activated device's MQTT (or AMQP) session connects or disconnects from the hub, independent of any Trimble IoT Control Plane API call.
- **Preconditions for the trigger to arrive:**
  - The target device must already be an Azure-activated device (see [Device Activation and Lifecycle](../features/feature-device-activation-lifecycle.md)); AWS devices never produce this trigger, because AWS connection events are routed through a completely separate system-topic path (see [System Topic Message Processor](../foundation/services-and-components.md)).
  - The Azure IoT Hub's diagnostic setting for the device-connection log category must be enabled and correctly routed to the Event Hub this service is configured to read from. `[Requires Clarification: whether diagnostic-setting provisioning for each onboarded Azure IoT Hub is automated or manual, and how a QA engineer can confirm it is enabled for a given test hub]`
  - The device's client identifier as reported in the diagnostic record's properties must match the Core Resource Store's stored client identifier for that device, because lookup is keyed on that value.
- **Within a single processing pass**, the service depends on:
  - The **Core Resource Store (`iotcore`)**, read through a secondary index keyed by client identifier, to find the existing device record to update (see [Data Model and Persistence](../foundation/data-model-and-persistence.md)).
  - **AWS credentials and region configuration**, resolved at startup, used to reach the Core Resource Store even though the triggering event originates entirely on Azure. This is the cross-cloud nature of the service: Azure connection events are synchronized into the platform's AWS-hosted resource store.

## Azure LifeCycle Event Processor Processing Steps

1. Read the next message from the subscribed Event Hub and parse it as a batch of diagnostic log records.
2. For each record in the batch, parse its severity level and deserialize its operation name, timestamp, category, and properties.
3. If the operation name is a device-connect record, continue only when its severity level is Information; otherwise skip the record. If the operation name is a device-disconnect record, continue regardless of severity level. Any other operation name is skipped without further processing.
4. Extract the device's client identifier from the record's properties and normalize the record's timestamp to a UTC instant.
5. Look up the device record in the Core Resource Store by client identifier. If no matching record is found, log the condition and skip the record — no record is created and no retry is attempted for that record.
6. If a matching device record is found, compare the record's timestamp against the device's currently stored values:
   - For a connect record, update the stored last-connected timestamp only if the record's timestamp is newer than (not equal to or older than) the currently stored last-connected timestamp, or if no last-connected timestamp is stored yet.
   - For a disconnect record, apply the same newer-than comparison to the stored last-disconnected timestamp.
   - Independently of which specific timestamp field was just evaluated, update the overall connection state (Connected or Disconnected, matching the record's operation) and its own last-updated timestamp only if the record's timestamp is newer than the currently stored connection-state-updated timestamp, or if no such timestamp is stored yet.
7. If none of the comparisons in step 6 resulted in a change, skip the write for that record entirely (treated as a stale or duplicate event).
8. If at least one comparison in step 6 resulted in a change, save the entire device record back to the Core Resource Store as a whole-record overwrite (not a partial field update).
9. Continue the loop indefinitely, record by record and message by message, with no end condition other than the process being stopped externally.

There is no cloud-provider, region, or feature-flag branching anywhere in this flow: the service is Azure-only by construction (it is never invoked for AWS devices) and its logic is identical for every configured environment.

## Azure LifeCycle Event Processor Downstream Outputs and Side Effects

- **Core Resource Store (`iotcore`):** This service is one of the writers of the Azure-specific connection-state fields on a device's record: the connection state value (Connected/Disconnected), the connection-state-updated timestamp, the last-connected timestamp, and the last-disconnected timestamp. No other background service updates these same fields for Azure devices; the IoT Control Plane API itself does not set them either, because they are observed, not caller-supplied, state (see [Device Activation and Lifecycle](../features/feature-device-activation-lifecycle.md)).
- **No messages or events emitted.** This service does not publish to any queue, topic, Event Hub, or event bus. Its only side effect is the conditional write described above; no other service or external consumer is notified directly by this service when a device's connection state changes. Applications that want to observe Azure connection-state changes do so by reading the device record through the IoT Control Plane API's device read endpoints, not through any event this service raises.
- **Whole-record overwrite risk.** Because the save step persists the entire in-memory device record rather than only the changed connection-state fields, any other field on that same record that was modified by a different process between this service's read and its write is silently overwritten back to the value this service originally read. There is no optimistic locking (no version check) on this write, consistent with the general Core Resource Store behavior documented in [Data Model and Persistence](../foundation/data-model-and-persistence.md).

## Azure LifeCycle Event Processor Failure, Retry, and Dead-Letter Behavior

- **Per-record failure handling:** An unhandled exception while processing one record (for example, a malformed record, a lookup failure, or a save failure) is caught, logged, and the loop simply continues to the next record or the next poll; a single bad record never stops the consumer.
- **Per-poll (consume) failure handling:** An exception surfaced by the underlying Event Hub/Kafka client during a poll attempt is caught and logged the same way, and the loop continues polling.
- **No retry of a failed record.** Because the underlying consumer client commits consumed offsets automatically and on its own periodic schedule — independent of whether the application successfully finished processing the records contained in that offset's message — a record that failed during processing (a lookup error, a deserialization error, or a failed save) is not redelivered once its containing message's offset has been committed. The only way such a record's effect is retried is if the consumer process restarts before that offset commits, or if the consumer group's checkpoint is manually reset.
- **No dead-letter destination.** This service has no paired dead-letter queue, table, Event Hub, or processor. A QA engineer should not expect to find a dead-letter entry anywhere for a connection or disconnection event this service failed to apply; the only observable trace of a failure is the absence of the expected connection-state change on the device record, together with an error log line.
- **No self-healing or reconciliation logic.** There is no process that later re-derives or backfills a missed connection-state update from another source; a missed event's effect on the device record is permanent until a later, newer connect/disconnect event for the same device arrives and is itself successfully processed.
- **Partial-batch / poison-message behavior.** The service does not report partial-batch failures back to the Event Hub infrastructure; each record within a polled message is processed independently and a failure on one record does not block or discard the other records in the same message.

## Azure LifeCycle Event Processor Idempotency and Ordering

- **Reprocessing is safe in general, but not purely idempotent for the overall record.** Reapplying the identical record again produces the same comparison outcome it produced the first time (the newer-than check is deterministic), so reprocessing an already-applied event is a correctly detected no-op. However, because the save is a whole-record overwrite rather than a field-level conditional update, reprocessing an old event after some unrelated field on the same device record has since changed elsewhere can still overwrite that unrelated field back to its previously read value, even though the connection-state fields themselves end up unchanged.
- **Ordering matters, and the service is specifically defensive about it.** The service does not rely on Event Hub partition ordering to guarantee that connect/disconnect events for a given device arrive in the order they occurred. Instead, every update is individually gated by a "newer than currently stored" comparison against the event's own timestamp, so an out-of-order (late-arriving older) event is detected and ignored rather than allowed to roll the stored state backward. This defensive comparison is necessary because Event Hub delivery order across partitions is not guaranteed to match the chronological order of connect/disconnect events for a single device.
- **Cross-field consistency is not strictly atomic.** The last-connected/last-disconnected timestamp comparison and the overall connection-state comparison are evaluated independently (each against its own previously stored timestamp), so it is possible for the specific timestamp field (for example, last-connected) to update while the broader connection-state field does not, or vice versa, when an event is new relative to one stored timestamp but stale relative to the other. `[Requires Clarification: whether this split-comparison behavior is an intentional design choice or an unintended consequence of comparing against two different stored timestamps, since it can leave the connection-state value and the most recent per-direction timestamp slightly inconsistent with each other]`

## Azure LifeCycle Event Processor State Owned and Observable

- **Authoritative fields:** This service is the sole writer, for Azure devices, of the device record's connection state value, its connection-state-updated timestamp, its last-connected timestamp, and its last-disconnected timestamp in the Core Resource Store. No other background service or API write path sets these same fields for an Azure device.
- **How a QA engineer can verify success without source access:**
  - Read the Azure device's record through the IoT Control Plane API's device get/internal-lookup endpoints (see [Device Activation and Lifecycle](../features/feature-device-activation-lifecycle.md)) and confirm the connection state and its timestamps reflect the most recent connect or disconnect the test performed against Azure IoT Hub.
  - Because there is no dead-letter destination or emitted event to inspect, the only way to detect a missed or failed update is the **absence** of the expected state change on the device record after a connect/disconnect was performed against the hub, combined with the service's own application logs (device lookup failures and save failures are both logged distinctly).
  - An unexpectedly stale connection state despite a real, recent connect/disconnect at the hub is the primary regression signal for this service; it indicates either a missing/misrouted diagnostic-setting export, a lookup failure (client identifier mismatch), a save failure, or an out-of-order event being correctly-but-unexpectedly ignored.

## Azure LifeCycle Event Processor Multi-Region, Multi-Group, and DR Behavior

- **Multi-region:** The service is configured with exactly one Event Hub namespace, one Event Hub name, one consumer group, and one Core Resource Store region at startup; no branching on device group, hub, or region was found in its processing logic. `[Requires Clarification: whether a separate instance of this service is deployed per Azure region/hub, or a single instance's configured Event Hub already aggregates diagnostics across every onboarded Azure IoT Hub]`
- **Multi-group:** Not applicable at the processing-logic level. The service looks up and updates a device record directly by client identifier; it has no concept of, and does not branch on, which device group (or groups, for a multi-group-capable device) the device belongs to. Azure devices are documented elsewhere as never supporting multi-group association in any case (see [Device Activation and Lifecycle](../features/feature-device-activation-lifecycle.md)).
- **Disaster recovery:** No Replication-Mode-aware or DR-specific branching was found in this service's logic; it keeps consuming and writing regardless of whether the paired region is in a DR state. `[Requires Clarification: whether this service's updates to the Core Resource Store should be suppressed or redirected during a DR failover or while the paired region's Disaster Resource Manager is replicating, since no such branching is implemented, mirroring the same open question already recorded for the Custom Authorizer]`

## Azure LifeCycle Event Processor Related Knowledge Base Documents

- [Device Activation and Lifecycle (F02)](../features/feature-device-activation-lifecycle.md) — owning feature; documents the Azure device activation workflow this service's connection-state tracking applies to, and the regression hotspots around whole-record overwrites.
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md) — describes the Core Resource Store this service reads and writes, and the platform-wide lack of optimistic locking on it.
- [IoT Platform Dependencies](../foundation/platform-dependencies.md) — describes the Azure IoT Hub and Event Hubs platform dependencies this service relies on, including the distinction between diagnostic-log export hubs and customer-facing delivery endpoints.
- [IoT Services and Components Catalog](../foundation/services-and-components.md) — one-line catalog entry for this service alongside all other IoT background services.
- [Feedback Consumer](./service-feedback-consumer.md) — another Azure-side long-running container worker with a comparable continuous-consumption runtime shape, for comparison.
- [Background Service Knowledge Index](./README.md)
