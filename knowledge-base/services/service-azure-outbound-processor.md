---
id: service-azure-outbound-processor
title: Trimble IoT Azure Outbound Processor and Azure Outbound DL Processor Integration Contract
category: service
domain: iot
services:
  - Azure Outbound Processor
  - Azure Outbound DL Processor
status: draft
last_updated: 2026-12-28
tags:
  - azure-outbound-processor
  - azure-outbound-dl-processor
  - azure
  - cloud-to-device
  - c2d
  - iot-hub
  - cosmos-db
  - dead-letter
  - sqs
  - background-service
  - aws-lambda
---

# Trimble IoT Azure Outbound Processor and Azure Outbound DL Processor Integration Contract

## Azure Outbound Processor and Azure Outbound DL Processor Overview and Ownership

### Azure Outbound Processor

- **Runtime model:** AWS Lambda (.NET). It lives in the Trimble IoT Background Services repository alongside two supporting library projects it depends on directly: a core library providing the Azure IoT Hub Service Client wrapper, the Azure Event Hub publisher, and the task pipeline, and a data-access library providing the adapter over the shared Cosmos DB events repository.
- **Deployment identity:** Deployed under a function name identifying it as the outbound processor. Observed configuration uses a short function timeout (order of seconds) and a modest memory allocation, consistent with a lightweight per-batch send/update worker rather than a long-running process. `[Requires Clarification: production memory size, timeout, reserved concurrency, and SQS event-source-mapping batch size — only example/dev deployment values were found in the inspected repository]`
- **Owning feature:** [F07 Cloud-to-Device Messaging (AWS Topic Publish and Azure Outbound Messages)](../features/feature-cloud-to-device-messaging.md). The Azure Outbound Processor is the Azure-only delivery stage of that feature; it has no role in AWS topic publish.
- **Purpose:** The Azure Outbound Processor drains the queue of outbound (cloud-to-device) messages created by the IoT Control Plane API, delivers each message to the owning device's Azure IoT Hub queue, records the initial delivery outcome against the shared Azure Cosmos DB events collection, and publishes terminal failure outcomes to the owning device group's lifecycle delivery channel. It is the component that turns a `Pending` outbound message into `Sent`, `Failed`, or `DeviceMaximumQueueDepthExceeded`.

### Azure Outbound DL Processor

- **Runtime model:** A separate AWS Lambda (.NET), built and deployed from the same repository as the Azure Outbound Processor and sharing its Cosmos DB data-access library.
- **Deployment identity:** Deployed under a function name identifying it as the Azure outbound dead-letter-queue processor. Observed configuration uses a longer function timeout than the primary processor and a smaller memory allocation. `[Requires Clarification: production memory size, timeout, reserved concurrency, and the intermediate queue's SQS event-source-mapping batch size/redrive policy]`
- **Owning feature:** [F07 Cloud-to-Device Messaging (AWS Topic Publish and Azure Outbound Messages)](../features/feature-cloud-to-device-messaging.md), as the dead-letter triage companion to the Azure Outbound Processor above.
- **Purpose:** The Azure Outbound DL Processor inspects messages that the Azure Outbound Processor could not fully process. For the subset of failures where only the Cosmos DB status write did not complete, it checks the current stored status: if the record already shows a resolved (non-`Pending`) status, the dead-letter entry is a false positive and is suppressed; if the record is still `Pending` but the Azure IoT Hub send had already completed, it retries (heals) the status write. All other failures, and any record it cannot resolve, are left in place so the queue's own retry/redrive behavior can eventually route them to a destination intended for manual review.

## Azure Outbound Processor and Azure Outbound DL Processor Trigger Contract

### Azure Outbound Processor

- **Trigger source:** An SQS outbound queue populated exclusively by the IoT Control Plane API's send-outbound-message capability.
- **Delivery model:** The Lambda receives a batch of SQS records in a single invocation (standard, non-FIFO queue; no ordering guarantee across messages). Each record is deserialized independently and processed together through a shared multi-stage pipeline (see Processing Steps). The function does not use SQS's native partial-batch-failure reporting; instead it always completes the invocation without re-throwing, and any message with unfinished work is explicitly re-published by the function itself to a separate intermediate dead-letter queue (see Failure, Retry, and Dead-Letter Behavior).
- **Payload shape (functional):** Each record represents one outbound message and carries, at minimum: a message ID, the owning device and device-group identifiers, the Cosmos DB shard key (client ID) for that device, the Azure IoT Hub broker endpoint to send to, the message payload and delivery format (JSON, plain text, or raw bytes), optional property-bag entries, an optional expiry (in seconds from the original publish time), the lifecycle Event Hub name and namespace endpoint for the owning group, a status value, an approximate SQS receive count, and a list of the specific tasks still outstanding for this message. On a first-time delivery this task list is empty when the record arrives and the processor populates it with all three tasks (send, save status, publish feedback); on a dead-letter redrive, the task list instead carries only whichever tasks were still unfinished the last time this message was processed.

### Azure Outbound DL Processor

- **Trigger source:** The intermediate dead-letter queue that the Azure Outbound Processor publishes unfinished-task messages to. This queue is not written to by anything else.
- **Delivery model:** The Lambda receives a batch of SQS records per invocation from a standard (non-FIFO) queue. Unlike the primary processor, this Lambda's event-source mapping is expected to have SQS partial-batch-failure reporting enabled; the function evaluates every record in the batch and returns the subset of message IDs that are still unresolved, so SQS deletes the resolved ones and retains only the unresolved ones for its own native retry/redrive handling.
- **Payload shape (functional):** Each record body is the same reduced-size outbound message structure the Azure Outbound Processor published to the intermediate queue — at minimum a message ID, the remaining task list, a status value, and (when the remaining task is the Cosmos save) the Cosmos DB shard key (client ID) needed to look the record up.

## Azure Outbound Processor and Azure Outbound DL Processor Upstream Dependencies

- **What produces the Azure Outbound Processor's trigger:** The IoT Control Plane API's send-outbound-message endpoint. On a send request, the API validates the request, confirms the device exists, belongs to a group, and is on Azure (Azure-only capability), and rejects a duplicate message ID for the device. It then resolves the owning device group (for the group's Azure IoT Hub broker endpoint and lifecycle Event Hub configuration), builds a `Pending` event record, and — as verified in the current control-plane source — **saves that `Pending` record to Cosmos DB first**, and only afterward publishes the outbound SQS message that the Azure Outbound Processor consumes. If the Cosmos DB save fails, the API returns an error to the caller and no SQS message is ever published. If the subsequent SQS publish fails, the API attempts to compensate by deleting the `Pending` record it just created; if that compensating delete also fails, the record can be left stuck in `Pending` with no further automated cleanup, and a later retry with the same message ID is rejected as a duplicate until it is cleaned up. `[Requires Clarification: this verified create-then-publish ordering appears to differ from the "the message is queued before the Pending record is saved" ordering described in the F07 Cloud-to-Device Messaging feature document; the two descriptions should be reconciled against the currently deployed control-plane behavior.]`
- **Preconditions for the trigger to arrive at all:** The device must be IoT-activated, on Azure, and belong to a device group; the group must exist and carry Azure IoT Hub broker/namespace/lifecycle Event Hub metadata; the Cosmos DB `Pending` record must have been written successfully before the SQS publish is attempted.
- **What produces the Azure Outbound DL Processor's trigger:** Only the Azure Outbound Processor's own failure-handling logic. After each pipeline run, any message that still has at least one unfinished task is explicitly re-published (with unneeded fields stripped) to the intermediate dead-letter queue. No other service, API, or platform event publishes to this queue.
- **Precondition for the DL processor's trigger to arrive at all:** The Azure Outbound Processor must have attempted the message and failed to fully complete at least one of its three tasks (send, publish feedback, or save status) within that invocation.

## Azure Outbound Processor and Azure Outbound DL Processor Processing Steps

### Azure Outbound Processor

1. Receive the SQS batch and deserialize each record into an outbound message request, recording its approximate receive count for logging.
2. For a message arriving with no task list (first-time processing), assign all three tasks: send to Azure IoT Hub, save status to Cosmos DB, and publish terminal feedback. For a message arriving with an existing task list (a dead-letter redrive), only the tasks still listed are run.
3. Run the batch through a three-stage pipeline:
   - **Send stage:** For every message still carrying the send task, build an Azure IoT Hub cloud-to-device message using the message ID, delivery format (JSON, text, or raw bytes), full delivery acknowledgment, any property-bag entries, and an absolute expiry computed as the original publish time plus the configured expiry. If that absolute expiry has already passed, the message is marked `Failed` without ever calling Azure IoT Hub. Otherwise the processor calls IoT Hub's device-bound send; a device-queue-full response from IoT Hub is mapped to `DeviceMaximumQueueDepthExceeded`, a successful call yields `Sent`, and any other exception yields `Failed`. The send task is removed from the task list after this single attempt regardless of outcome — it is never revisited on a later redrive. If the outcome is `Sent`, the feedback-publish task is also dropped for that message (there is no terminal outcome yet to report); for any other outcome, the feedback-publish task remains.
   - **Feedback-publish stage:** For every message still carrying the publish task whose current status is a terminal, non-`Sent` value (that is, `Failed` or `DeviceMaximumQueueDepthExceeded` at this point in the pipeline), messages are grouped by their lifecycle Event Hub namespace endpoint and published as a batch per endpoint. On success the publish task is removed; on failure it remains for the next redrive attempt.
   - **Cosmos save stage:** For every message still carrying the save task whose current status is not `Pending`, the processor batch-updates the stored event document's status in Cosmos DB, guarded so the write only takes effect while the stored status is still `Pending` (an already-terminal stored status is never overwritten). On success the save task is removed.
4. After the pipeline completes, any message whose task list still has at least one entry is treated as a per-message failure. Before republishing, fields that are only needed by already-completed tasks are stripped from the message to shrink the dead-letter record (for example, payload and broker fields are dropped once the send task is done; Event Hub fields are dropped once the publish task is done; the Cosmos shard key is kept only if the save task is still outstanding).
5. All trimmed failed messages from the batch are grouped into chunks and sent to the intermediate dead-letter queue via a batch SQS send. The Lambda invocation itself always completes normally — exceptions encountered anywhere in this flow are logged, not re-thrown — so the originating SQS batch is always treated as fully consumed by Lambda regardless of whether any individual message's tasks actually finished.
- **Branching by cloud/region/feature flag:** None observed. The processor is Azure-only; it has no AWS-specific branch. The Azure IoT Hub broker endpoint to use for a given message is supplied on the message itself (resolved upstream from the owning device group), not re-derived by the processor from its own deployment region.

### Azure Outbound DL Processor

1. Receive the SQS batch from the intermediate dead-letter queue and deserialize each record body back into the same outbound message structure. A record that fails to deserialize is always retained (never suppressed) for manual review.
2. Filter to records whose remaining task list is exactly the single Cosmos-save task — a "save-only failure." Any record whose remaining tasks include the Azure IoT Hub send or the lifecycle feedback publish is **not** eligible for resolution by this processor and is retained unresolved on every invocation.
3. Among save-only failures, a record missing its Cosmos DB shard key (client ID) cannot be looked up safely and is retained for manual review.
4. Eligible records are grouped by client ID, and the processor queries Cosmos DB for the current stored status of each message ID in that group.
5. Each record is then classified (see Failure, Retry, and Dead-Letter Behavior for the full decision logic) as a false positive to suppress, a healable record to retry, or a genuinely unresolved record to retain.
6. For healable records, the processor retries the same Pending-guarded Cosmos status update used by the Azure Outbound Processor's save stage, then re-reads the status to confirm whether the heal succeeded.
7. The processor returns, per SQS record, whether it is resolved (omitted from the failure list, so SQS deletes it) or unresolved (reported as a batch item failure, so SQS retains it for its own redrive handling).
- **Branching by cloud/region/feature flag:** None observed; this processor is Azure-only and has no region-specific branch. Its one behavioral toggle (whether to report partial-batch failures back to SQS, versus failing the whole invocation) is driven by a configuration flag mirroring the deployed event-source mapping's own setting.

## Azure Outbound Processor and Azure Outbound DL Processor Downstream Outputs and Side Effects

### Azure Outbound Processor

- **Azure IoT Hub:** Places the outbound message on the target device's cloud-to-device message queue (an external platform side effect, not a Trimble-owned store).
- **Azure Cosmos DB events collection:** The sole functional owner of the transition that moves an outbound message's stored status away from `Pending` to `Sent`, `Failed`, or `DeviceMaximumQueueDepthExceeded`. It only ever updates this one field on a document already created by the IoT Control Plane API; it never creates the document itself and never overwrites a status that is already terminal.
- **Lifecycle delivery Event Hub:** Publishes terminal failure outcomes (`Failed`, `DeviceMaximumQueueDepthExceeded`) to the owning device group's lifecycle delivery channel — the same channel the Feedback Consumer service uses for Azure-IoT-Hub-originated terminal feedback (`Success`, `Expired`, `Rejected`, `Purged`, and SDK-specific statuses). See [Azure Outbound DL Processor downstream outputs below] and the [Feedback Consumer Service Integration Contract](./service-feedback-consumer.md) for the companion stage that owns the remaining terminal statuses.
- **Intermediate dead-letter queue:** Publishes a trimmed copy of any message with at least one unfinished task. This queue has exactly one consumer: the Azure Outbound DL Processor.

### Azure Outbound DL Processor

- **Azure Cosmos DB events collection:** Writes to the same field the Azure Outbound Processor owns, using the identical Pending-guarded update, but only on its heal path (a save-only failure whose Hub send had actually completed). It never calls Azure IoT Hub and never publishes to the lifecycle Event Hub, even when an unresolved record's underlying cause might ultimately involve those steps — those cases are simply left unresolved for the queue's own redrive handling rather than retried by this processor.
- **Intermediate dead-letter queue:** Its only outputs are implicit — acknowledging (removing) resolved records, and leaving unresolved records in place for the queue's native redrive policy.

## Azure Outbound Processor and Azure Outbound DL Processor Failure, Retry, and Dead-Letter Behavior

This section is the core integration contract between the two services.

### Azure Outbound Processor transient failure and retry behavior

- **Azure IoT Hub send step:** Only a timeout/cancellation outcome is retried, using a configurable wait-and-retry policy; observed example configuration retries once after a fixed delay on the order of seconds. Any other exception from the send call is not retried by this step and immediately produces a `Failed` outcome for that message. `[Requires Clarification: whether production retry count/delay for the send step differs from the example configuration found in the repository]`
- **Lifecycle feedback publish step:** Wraps the Event Hub publish call in a similarly shaped configurable retry policy that retries on any exception (broader than the send step's timeout-only retry), with an observed example configuration of one retry after a fixed delay. `[Requires Clarification: whether production retry count/delay for the feedback publish step differs from the example configuration found in the repository]`
- **Cosmos save step:** Relies on a separate, shared Cosmos DB resilience layer that retries transient database errors (for example, a Cosmos "too many requests" condition or a request-timeout condition) a configurable number of times with a base delay before giving up; an observed example configuration allows a small number of attempts. If a batch write does not fully account for every requested document (for example, a targeted document cannot be found), the save step raises an error rather than silently reporting success.

### How a failed outbound message reaches the Azure Outbound DL Processor

- After a full pipeline pass, a message whose task list still has at least one unfinished task (because its retries were exhausted or a non-retryable error occurred) is **not** retried through the primary outbound queue's own native redrive mechanics. Instead, the Azure Outbound Processor itself builds a trimmed copy of the message and republishes it to a separate intermediate dead-letter queue via its own explicit SQS batch-send call.
- Because the Lambda invocation always completes without throwing (all exceptions are caught and logged, never re-thrown to the SQS trigger), the original batch is always deleted from the primary outbound queue regardless of per-message outcome. The intermediate dead-letter queue — populated only by this manual republish — is therefore the only path by which an unfinished task is carried forward, and it is the sole trigger source for the Azure Outbound DL Processor.
- Because the send task is always removed from a message's task list after one attempt (win or lose), a message can only ever arrive at the intermediate queue with the save task, the feedback-publish task, or both still outstanding — never with the send task still pending. This is why the DL processor's resolution logic specifically targets "save-only" failures.

### Azure Outbound DL Processor suppression and healing logic (Cosmos DB false-positive detection)

The DL processor only attempts to resolve a record whose remaining task list is exactly the single Cosmos-save task. For each such save-only record, it reads the message's current stored status from Cosmos DB (by message ID and client ID) and classifies it as follows:

| Cosmos DB stored status at evaluation time | Status the failed request itself was carrying | Outcome |
| --- | --- | --- |
| Found, and not `Pending` (already terminal) | Any | **False positive — suppressed.** Some other write (a later redrive, a Feedback Consumer update, or a previously partially-successful batch) already resolved the record by the time the DL processor looked, so the original save failure signal was stale. The record is acknowledged and removed from the intermediate queue without any further write. |
| Found, and still `Pending` | Terminal (not `Pending`) — meaning the Azure IoT Hub send had actually completed | **Healable.** The Azure IoT Hub send succeeded or terminally failed, but the Cosmos DB status write for it never landed (for example, a transient Cosmos error). The DL processor retries the same Pending-guarded status update once and re-reads the status; if it moved off `Pending`, the record is suppressed (healed); if the status is still `Pending` after the retry, the record is retained for the next redrive. |
| Not found at all, or found and still `Pending` with the failed request's own carried status also `Pending`/missing | — | **Genuinely unresolved — retained.** The record stays in the intermediate queue; the queue's own SQS redrive policy (configured in infrastructure outside the inspected application source) governs how many additional delivery attempts occur before the record is moved to a final destination intended for manual review. `[Requires Clarification: the receive-count threshold and the name/location of that final manual-review destination were not found in the inspected source repositories.]` |

- A record whose remaining task list includes the Azure IoT Hub send or the lifecycle feedback publish (alone or together with the save task) is never evaluated by this decision table at all — it is always reported unresolved on every DL processor invocation, and is left entirely to the intermediate queue's own native redrive behavior to eventually reach the final manual-review destination.
- Any unexpected exception while evaluating a client ID's group of records (for example, a Cosmos DB outage affecting the DL processor's own status lookup) causes every record in that group to be conservatively retained; the DL processor never force-suppresses a record it failed to evaluate.
- A record whose body cannot be deserialized at all is always retained for manual review.

### Poison-message and partial-batch behavior

- The Azure Outbound Processor does not use SQS partial-batch-failure reporting; all per-message failure handling is done internally and funneled through the manual intermediate-queue republish described above.
- The Azure Outbound DL Processor is designed around SQS partial-batch-failure reporting (a configuration flag mirrors the deployed event-source mapping's own setting): only unresolved message IDs are reported back as failures, so SQS retains exactly those records and deletes the rest. If the DL processor finds unresolved records but its configuration indicates partial-batch-failure reporting is not enabled for the environment, it instead fails the entire invocation so SQS retains the whole batch rather than silently losing unresolved records — this is a safety fallback, not the expected production path.

## Azure Outbound Processor and Azure Outbound DL Processor Idempotency and Ordering

### Azure Outbound Processor

- **Send task:** Is attempted at most once per message instance and is always removed from the task list after that attempt regardless of outcome, so the Azure Outbound Processor itself never resends the same message to Azure IoT Hub through its own dead-letter redrive path. `[Requires Clarification: whether Azure IoT Hub or the device-side SDK provides any hub-level deduplication for a message ID, in case some other path — such as a client re-POSTing with the same message ID after a prior failure — results in two independent send attempts.]`
- **Cosmos save task:** Safe to reprocess. The underlying write is Pending-guarded, so replaying the same status update any number of times (including via SQS's own at-least-once redelivery of a batch before the Lambda invocation completes) can only ever move the stored status away from `Pending` once; it can never overwrite an already-terminal status or regress a status back to `Pending`.
- **Lifecycle feedback publish task:** Not guarded for idempotency by this processor. A publish that is redriven (for example, because an earlier attempt's Event Hub publish timed out but may have actually been delivered) can produce a duplicate terminal lifecycle event for the same message. This is consistent with the Cloud-to-Device Messaging feature document's note that lifecycle feedback delivery is at-least-once and downstream consumers must tolerate duplicates.
- **Ordering:** Both the primary outbound queue and the intermediate dead-letter queue are standard (non-FIFO) SQS queues, so there is no ordering guarantee across different messages, including multiple messages destined for the same device. Within a single batch, the three pipeline stages run sequentially, but messages within a stage are processed concurrently, so there is no guaranteed per-device or per-message completion order even within one invocation.

### Azure Outbound DL Processor

- **Heal retries:** Safe to repeat for the same reason as the primary processor's save task — the heal path reuses the identical Pending-guarded Cosmos DB write.
- **Suppression decisions:** Naturally idempotent — re-evaluating the same record against the same Cosmos DB state produces the same suppress-or-retain outcome each time, aside from the brief window during an in-flight heal attempt.
- **Ordering:** No ordering guarantee across records in the same DLQ batch, and no ordering relationship is enforced or assumed between the original Azure IoT Hub send and the eventual lifecycle feedback publish for the same message.

## Azure Outbound Processor and Azure Outbound DL Processor State Owned and Observable

- **Authoritative fields:** The Azure Outbound Processor is the only service that writes the `Sent`, `Failed`, and `DeviceMaximumQueueDepthExceeded` values of an outbound message's stored status in the shared Azure Cosmos DB events collection. All other terminal status values (`Success`, `Expired`, `Rejected`, `Purged`, and the Azure-IoT-SDK-specific `Abandoned`/`DeliveryCountExceeded` values) are owned by the separate Feedback Consumer service; see the [Feedback Consumer Service Integration Contract](./service-feedback-consumer.md). The Azure Outbound DL Processor writes the same field, but only via its heal path, and only ever moves it off `Pending` using the same guarded write — it never introduces a new status value of its own.
- **How a QA engineer can verify success without source access:**
  - Check the outbound message's status through the control-plane status-read endpoint, or directly in the Cosmos DB events collection (keyed by message ID and client ID), for `Sent`, `Failed`, or `DeviceMaximumQueueDepthExceeded`.
  - Check the owning device group's lifecycle delivery endpoint for `Failed` or `DeviceMaximumQueueDepthExceeded` events, which the Azure Outbound Processor publishes directly (not through the Feedback Consumer).
  - Check Azure IoT Hub's own device queue depth/metrics to confirm the message was actually accepted onto the device's queue, independent of whether the Cosmos DB status write succeeded.
- **How a QA engineer can verify dead-letter routing and resolution without source access:**
  - Check the depth and contents of the intermediate dead-letter queue. Since the Azure Outbound Processor never lets its own Lambda invocation fail, this queue — not the primary outbound queue's redrive metrics — is the indicator that per-message task failures occurred.
  - A record that disappears from the intermediate queue, paired with a now-terminal Cosmos DB status for that message ID, indicates the DL processor suppressed a false positive or successfully healed the record.
  - A record still present in the intermediate queue (or that has reached whatever final manual-review destination the environment's redrive policy points to) after the expected automatic-resolution window indicates either a send/feedback-publish failure the DL processor does not attempt to resolve, or a save-only failure the DL processor could not confirm as resolved. `[Requires Clarification: the final manual-review destination's name/location, so QA can check it directly.]`
  - The approximate SQS receive count carried on each message (used internally for logging) can help correlate how many times a given message has cycled through a queue, though it is not surfaced on any public API.

## Azure Outbound Processor and Azure Outbound DL Processor Multi-Region, Multi-Group, and DR Behavior

- Both Lambdas are deployed per AWS region as part of the regional IoT Control Plane deployment for that environment; observed example configurations target different AWS regions for the primary processor and the DL processor's deployment pipeline stage, but this reflects environment-specific deployment configuration rather than a documented per-device-group regional topology. `[Requires Clarification: whether a single Azure Outbound Processor / Azure Outbound DL Processor pair serves all Azure device groups across all regions for an environment, or whether there is one pair per supported region.]`
- Neither Lambda contains region-branching logic of its own. The Azure IoT Hub broker endpoint used for a given send is supplied on the message itself (resolved upstream, from the owning device group's own metadata), so the same regional deployment of the Azure Outbound Processor can send to Azure IoT Hubs provisioned in different Azure regions depending on which group owns the message.
- No Multi-Group-mode-specific branching was found in either processor; outbound messaging is addressed to a single device and does not fan out across a device's multiple group memberships.
- **DR behavior:** Per the Cloud-to-Device Messaging feature document, outbound-message send, status, and purge operations remain on the Core and Message-Flow disaster-recovery write allowlist at the IoT Control Plane API layer. Both processors documented here are purely downstream consumers of that allowlisted API path: as long as the outbound queue, the intermediate dead-letter queue, Azure IoT Hub, and the Cosmos DB events collection remain reachable, both Lambdas continue draining their respective queues normally. Neither Lambda contains an explicit DR-mode code branch of its own; DR behavior for this integration is enforced upstream at the control-plane API layer and by infrastructure-level failover of the queues, Azure IoT Hub, and Cosmos DB, which is outside the source inspected for this document. `[Requires Clarification: whether the outbound queue, the intermediate dead-letter queue, and the Cosmos DB connection used by these two processors are themselves replicated or failed over during a declared DR event.]`

## Azure Outbound Processor and Azure Outbound DL Processor Related Knowledge Base Documents

- [F07 Cloud-to-Device Messaging (AWS Topic Publish and Azure Outbound Messages)](../features/feature-cloud-to-device-messaging.md) — owning feature; describes the full AWS/Azure messaging contrast, the Azure outbound status lifecycle, and the API-level behavior that produces this document's trigger.
- [Feedback Consumer Service Integration Contract](./service-feedback-consumer.md) — the companion Azure-side background service that owns the remaining terminal outbound-message statuses and shares the same lifecycle delivery Event Hub and Cosmos DB events collection.
- [Trimble IoT Services and Components Catalog](../foundation/services-and-components.md) — one-line catalog entries for both services documented here.
- [Trimble IoT Platform Dependencies and Integration Boundaries](../foundation/platform-dependencies.md) — Azure IoT Hub and Azure managed service dependency context.
- [Trimble IoT Data Model and Persistence Behavior](../foundation/data-model-and-persistence.md) — the shared Azure Cosmos DB events collection schema, retention, and consistency notes referenced throughout this document.
- [Trimble IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md) — broader asynchronous queue/event handling patterns across the platform.
- [Trimble IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md) — DR write-allowlist context for the upstream outbound-message API.
