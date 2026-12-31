---
id: service-feedback-consumer
title: Trimble IoT Feedback Consumer Service Integration Contract
category: service
domain: iot
services:
  - Feedback Consumer
status: draft
last_updated: 2026-12-28
tags:
  - feedback-consumer
  - azure
  - cloud-to-device
  - c2d
  - iot-hub
  - event-hubs
  - cosmos-db
  - background-service
  - long-running-worker
---

# Trimble IoT Feedback Consumer Service Integration Contract

## Feedback Consumer Service Overview and Ownership

- **Runtime model:** Long-running container worker (not an AWS Lambda or Azure Function). It hosts an internal background worker process that stays alive for the lifetime of the container and keeps one continuous feedback-receive loop running per configured Azure IoT Hub.
- **Deployment:** Built and published as a container image through the shared CI pipeline and pushed to the container registry. It is deployed as one of the Azure-side containerized background workers alongside the Azure Outbound Processor pairing described below. `[Requires Clarification: production container orchestration platform, replica/instance count, and restart policy — deployment manifests are externally managed and were not found in the inspected source repository]`
- **Owning feature:** [F07 Cloud-to-Device Messaging (AWS Topic Publish and Azure Outbound Messages)](../features/feature-cloud-to-device-messaging.md). The Feedback Consumer is the Azure-only terminal-feedback stage of that feature; it has no role in AWS topic publish.
- **Purpose:** The Feedback Consumer continuously listens for Azure IoT Hub message feedback — the delivery outcome of a previously sent cloud-to-device outbound message. For every feedback batch it receives, it republishes a lightweight status event to an Event Hub dedicated to the owning device group's lifecycle notifications, then records the final delivery status for each affected message in the shared Azure event/outbound document store. Only after both of those steps succeed does it acknowledge the feedback batch back to Azure IoT Hub.

## Feedback Consumer Trigger Contract

The Feedback Consumer is not invoked per discrete event by a platform dispatcher. Instead it runs a **continuous subscription/listener model**:

- **Subscription source:** On startup, the service reads a configured list of Azure IoT Hub names, each paired with the device group ID whose outbound messages that hub serves. For each configured hub, it opens a long-lived feedback-receiver session against that Azure IoT Hub instance and starts an independent, indefinitely running receive loop for it. All configured hub loops run concurrently inside the same worker process.
- **Delivery model:** Each loop performs blocking receive calls against its hub's feedback receiver with a configurable maximum wait interval per attempt (configuration default observed as 15 seconds). When a feedback batch becomes available within that interval, the loop processes it; when the wait interval elapses with no feedback, the loop simply attempts to receive again. This is a batch-pull model, not a push dispatch, and there is no partial-batch-failure reporting contract to an external orchestrator — the service manages batch acknowledgment itself (see Failure, Retry, and Dead-Letter Behavior).
- **Payload shape:** Each feedback batch contains one or more feedback records. Each record carries, at minimum: the original outbound message ID, the device ID the message was addressed to, a terminal status code (for example delivery success, expiry, or rejection), and the time the record was enqueued for feedback. The service reads these fields only; it does not interpret or validate the original outbound message payload.
- **Process lifetime coupling:** If any one hub's receive loop exits (whether from a fatal error or normal completion), the worker treats that as a signal to stop the entire application host, not just that one hub's loop. A crash or unhandled fault isolated to a single configured hub can therefore terminate feedback processing for every other hub handled by the same worker instance until the container restarts. `[Requires Clarification: whether the container orchestrator automatically restarts the worker process, and the expected feedback-processing gap during that restart]`

## Feedback Consumer Upstream Dependencies

- **Direct producer:** Azure IoT Hub's cloud-to-device message feedback mechanism is the sole upstream source. Azure IoT Hub generates a feedback record only after a previously queued cloud-to-device message reaches a terminal outcome at the device or in the hub's per-device queue (delivered/acknowledged, expired, rejected, or — per Azure platform behavior — abandoned/delivery-count-exceeded for SDK-based devices).
- **Precondition chain:** A feedback record can only exist if the [Azure Outbound Processor](./service-azure-outbound-processor.md) (or an equivalent sender) first placed a message on the device's cloud-to-device queue in Azure IoT Hub with delivery acknowledgment requested. If no outbound message was ever successfully sent to the hub, no feedback is ever generated for it, and the Feedback Consumer has nothing to process for that message.
- **Non-firing conditions:** The trigger does not fire for AWS devices (Azure IoT Hub feedback is an Azure-only mechanism) and does not fire for outbound messages that fail before reaching Azure IoT Hub (for example, messages marked Failed or DeviceMaximumQueueDepthExceeded by the Azure Outbound Processor before send). Those non-terminal failures are recorded directly by the Azure Outbound Processor and never produce IoT Hub feedback.
- **Group-to-hub precondition:** The Feedback Consumer only observes feedback for hubs and device groups present in its own startup configuration. A device group whose hub mapping was not provisioned in that configuration produces feedback that this instance of the service cannot see. `[Requires Clarification: process for keeping the Feedback Consumer's hub/group configuration synchronized with newly onboarded Azure device groups]`

## Feedback Consumer Processing Steps

For each feedback batch successfully received from a configured Azure IoT Hub, the service performs the following steps in order:

1. Receive the feedback batch from the hub's feedback receiver session, within the configured maximum wait interval.
2. If no batch is available in that interval, loop back to receiving again without further action.
3. If a batch is received, build one lightweight status event per feedback record (containing the original message ID, the device ID, and the terminal status) and publish all of them as a single batch to the Event Hub associated with the owning device group's lifecycle notifications.
4. If the Event Hub publish fails or a record cannot fit in the outgoing batch, stop processing this batch: do not update delivery status and do not acknowledge the batch back to Azure IoT Hub (see Failure, Retry, and Dead-Letter Behavior).
5. If the Event Hub publish succeeds, update the stored delivery status for every message ID in the batch in the shared Azure event/outbound document store, applying the terminal status unconditionally regardless of the status currently stored for that message.
6. If every record in the batch was matched against an existing stored document and the status write for each of them was acknowledged, mark the batch as fully processed and acknowledge (complete) the batch back to Azure IoT Hub's feedback receiver, removing it from the hub's feedback queue.
7. If one or more records in the batch had no matching stored document, treat the batch as not fully processed and do not acknowledge it, leaving it to be redelivered by Azure IoT Hub on a future receive.

There is no cloud-provider or region branching within this processing flow: the entire flow is Azure-specific by construction, and each hub loop processes only the device group it is configured for.

## Feedback Consumer Downstream Outputs and Side Effects

- **Azure event/outbound document store (Azure Cosmos DB, MongoDB API):** The Feedback Consumer is one of the services that writes the delivery-status field on outbound message documents in this store. It is the **only** service that writes the final terminal statuses that originate from Azure IoT Hub feedback (delivery success, expired, rejected, and any SDK-reported abandoned/delivery-count-exceeded outcomes). It writes unconditionally: once a hub feedback record lands, it overwrites whatever delivery-status value is currently stored for that message ID, without checking the prior value first.
- **Device group lifecycle Event Hub:** For every feedback record it processes, the Feedback Consumer publishes a corresponding status event (message ID, device ID, and status) to the Event Hub tied to the owning device group's lifecycle delivery notifications. This is the same lifecycle delivery channel that the Azure Outbound Processor also publishes to for its own pre-feedback terminal outcomes (Failed, DeviceMaximumQueueDepthExceeded), so consumers of that Event Hub receive both processors' terminal events on one channel. Applications polling the control-plane outbound message status API, and applications consuming the group lifecycle delivery endpoint directly, both ultimately observe the status this service writes.
- **Azure IoT Hub feedback queue:** Successfully processed batches are acknowledged (completed) back to the hub, which removes them from the hub's feedback queue so they are not redelivered. Unacknowledged batches remain in the hub's feedback queue for redelivery.

## Feedback Consumer Failure, Retry, and Dead-Letter Behavior

- **Ordering of side effects matters for failure handling.** The service always attempts the Event Hub publish before the document-store status update, and only attempts the document-store update if the Event Hub publish succeeded. It only acknowledges the batch to Azure IoT Hub if the document-store update also succeeded for every record in the batch.
- **Event Hub publish failure:** If the batch (or any record in it) cannot be published to the Event Hub — including a record being too large to fit in the outgoing batch, or any exception during the publish call — the entire batch is left unacknowledged. The document-store update is skipped entirely for that batch. Azure IoT Hub redelivers the same feedback batch on a later receive, which causes the Feedback Consumer to retry both the Event Hub publish and the document-store update for it.
- **Document-store write retry:** The underlying document-store write path uses an application-level retry policy (observed default of three attempts, with exponential backoff starting at roughly half a second plus jitter) for transient data-store errors such as request throttling or request timeouts. This retry is internal to the single processing attempt for a batch; it is separate from the IoT Hub-level batch redelivery described above.
- **Partial-batch (poison-record) behavior:** If the document-store update for a batch does not find a stored document for every message ID in the batch (for example, because the corresponding outbound message document has not yet been created, or was deleted), the service treats the whole batch as not fully processed. It does not acknowledge the batch, which causes Azure IoT Hub to redeliver it. Because the Event Hub publish for that batch already succeeded on the prior attempt(s), a redelivered batch is published to the lifecycle Event Hub again, producing **duplicate** lifecycle-event-hub events for the same message and status. There is no dedicated dead-letter queue, hub, or table that this service routes feedback into; unmatched feedback remains in the Azure IoT Hub feedback queue and is retried indefinitely through normal hub redelivery rather than routed to a separate dead-letter destination.
- **No self-healing or suppression logic:** Unlike the paired Azure Outbound DL Processor, the Feedback Consumer does not reconcile stuck feedback against current document-store state or suppress repeated redelivery; every redelivered batch is reprocessed the same way.
- **Worker-level failure:** An unhandled exception inside a single hub's receive loop is caught and logged by that loop, but an exception that escapes the loop (or any hub loop simply returning) causes the worker to stop the whole application host, which in turn stops feedback processing for every hub configured in that instance until the process restarts. `[Requires Clarification: container restart policy and expected recovery time in production]`

## Feedback Consumer Idempotency and Ordering

- **Reprocessing safety for the document-store update:** Reprocessing the same feedback record is safe for the document-store write because it is an unconditional overwrite of the delivery-status field keyed by message ID; applying the same terminal status twice produces the same stored result.
- **Reprocessing safety for the Event Hub publish:** Reprocessing is **not** safe for the Event Hub side effect. Because acknowledgment to Azure IoT Hub only happens after the document-store update is confirmed to have matched every record, a batch that fails the document-store step after a successful Event Hub publish is retried, and the Event Hub publish step repeats on the retry. Downstream consumers of the lifecycle Event Hub must tolerate duplicate terminal status events for the same message ID and status.
- **Ordering:** There is no ordering guarantee across feedback batches or across the hub loops running for different device groups; each hub loop processes its own stream of batches independently and concurrently with the others. Azure IoT Hub feedback delivery itself is at-least-once, not ordered, so a QA engineer should not assume feedback for messages sent earlier arrives, or is processed, before feedback for messages sent later. `[Requires Clarification: whether per-device feedback ordering is ever required by any consuming workflow]`

## Feedback Consumer State Owned and Observable

- **Authoritative field:** The Feedback Consumer is the sole writer of the terminal, hub-derived delivery-status values (delivery success, expired, rejected, and any SDK-specific abandoned/delivery-count-exceeded values) on outbound message documents in the Azure event/outbound document store. The Azure Outbound Processor writes earlier-stage statuses (queued/pending, sent, or its own pre-hub failure outcomes) to the same field, but only the Feedback Consumer writes the hub-feedback-derived terminal values, and it always wins once a hub feedback record exists for that message.
- **How a QA engineer can verify success:** Look up the outbound message document for the message ID being tested in the Azure event/outbound document store (or through the control-plane message status read path that surfaces the same field) and confirm the delivery-status field has moved to the expected terminal value (delivery success, expired, rejected, or a purge-related status) within the expected feedback latency window.
- **How a QA engineer can verify the lifecycle side effect:** Consume the device group's lifecycle delivery Event Hub (or the control-plane group lifecycle delivery endpoint fed by it) and confirm an event for the message ID with the expected device ID and status appears; tolerate possible duplicate events for the same message ID and status as described above.
- **How a QA engineer can detect a stuck or failing case:** If a message's delivery-status field remains in a pre-terminal state (sent, or queued/pending) well past the expected feedback window, and no corresponding lifecycle event ever appears, this indicates the hub feedback either never arrived, was never acknowledged due to a repeated document-store mismatch, or the worker instance for that device group's hub stopped processing. There is no dedicated dead-letter store for a QA engineer to inspect for this service; the diagnostic signal is the unmoved delivery-status field combined with worker logs/metrics. `[Requires Clarification: operational metric or alert, if any, that surfaces a stalled hub feedback loop in production]`

## Feedback Consumer Multi-Region, Multi-Group, and DR Behavior

- **Multi-group:** The worker is explicitly multi-group by design: its startup configuration maps multiple Azure IoT Hub names to their respective device groups, and it runs one independent receive loop per configured hub/group pair concurrently within a single process.
- **Multi-region:** Each Azure IoT Hub (and therefore each device group) is bound to a single Azure region by the group's own region assignment; the Feedback Consumer does not itself choose or switch regions — it simply connects to whichever hub hostname its configuration lists. `[Requires Clarification: whether separate Feedback Consumer instances are deployed per region, or a single instance spans all configured hubs across regions]`
- **Disaster recovery:** No DR-mode-specific branching logic was found in the inspected source; the service's behavior does not change based on a DR/replication mode flag. Cloud-to-device outbound operations and topic publish are documented elsewhere as remaining available during Core and Message-Flow DR for the owning feature; whether Azure IoT Hub feedback delivery itself continues uninterrupted during a DR event is an external platform behavior outside this service's own code. `[Requires Clarification: Feedback Consumer behavior and expected feedback latency during an Azure-side DR or regional failover event]`

## Feedback Consumer Related Knowledge Base Documents

- [F07 Cloud-to-Device Messaging (AWS Topic Publish and Azure Outbound Messages)](../features/feature-cloud-to-device-messaging.md) — owning feature; documents the full Pending → Sent → terminal status lifecycle this service participates in.
- [Azure Outbound Processor](./service-azure-outbound-processor.md) — the paired upstream service that sends queued outbound messages to Azure IoT Hub and records pre-feedback delivery status; the Feedback Consumer only has feedback to process because this service (or an equivalent sender) first queued a message with acknowledgment requested. Both services write to the same lifecycle Event Hub and the same outbound message delivery-status field, with the Feedback Consumer's hub-derived terminal statuses always taking precedence once feedback exists.
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md) — describes the Azure event/outbound document store this service updates and known Cosmos DB consistency caveats.
- [IoT Platform Dependencies](../foundation/platform-dependencies.md) — describes the Azure IoT Hub and Event Hubs platform dependencies this service relies on.
- [IoT Services and Components Catalog](../foundation/services-and-components.md) — one-line catalog entry for this service alongside all other IoT background services.
