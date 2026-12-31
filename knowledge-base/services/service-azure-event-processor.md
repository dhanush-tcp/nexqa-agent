---
id: service-azure-event-processor
title: Trimble IoT Azure Event Processor and Azure DL Event Processor Integration Contract
category: service
domain: iot
services:
  - Azure Event Processor
  - Azure DL Event Processor
status: draft
last_updated: 2026-12-30
tags:
  - azure-event-processor
  - azure-dl-event-processor
  - azure
  - event-hub
  - inbound-telemetry
  - cosmos-db
  - dead-letter
  - azure-function
  - background-service
---

# Trimble IoT Azure Event Processor and Azure DL Event Processor Integration Contract

## Azure Event Processor and Azure DL Event Processor Overview and Ownership

### Azure Event Processor

- **Runtime model:** Azure Function (.NET isolated worker model). It lives in the Trimble IoT Background Services repository's Azure Event Processor solution, alongside the paired Azure DL Event Processor and two shared library projects both depend on: a utility library providing date/time and encoding helpers plus a shared application constant, and a data-access library that registers the Cosmos DB event repository (resolving its Mongo connection string from Key Vault) and provides event-metadata and date/time-conversion helpers. The function itself and its dead-letter pair each additionally depend directly on a shared Cosmos events repository library that owns the actual MongoDB-API read/write logic, retry policy, and resilience configuration for the shared events collection.
- **Deployment identity:** Deployed as an Azure Function App with a function named for its role as the primary inbound event processor. The host configuration observed in the repository sets Event Hub batch checkpointing to occur after every batch, a maximum batch size of 100 events, and a prefetch count of 500. `[Requires Clarification: production Function App plan/tier, scale-out/concurrency settings, and whether the observed host.json batch/prefetch values are overridden per environment were not found in the inspected repository.]`
- **Owning feature:** [Azure Routes, Event Hubs, and Inbound Persistence (F09)](../features/feature-azure-routes-event-hubs.md). The Azure Event Processor is the always-on inbound telemetry/event persistence pipeline described in that feature; it is independent of any individual Route and runs for every activated Azure Device Group.
- **Purpose:** The Azure Event Processor consumes every inbound Azure device telemetry message and device/system event (lifecycle, twin/shadow, and other IoT Hub-originated event types) that Azure IoT Hub delivers to the platform-wide inbound Event Hub, and persists each one as a new document in the shared Azure Events Collection in Azure Cosmos DB so that consuming applications can later retrieve historical device messages and events. It is the sole writer that creates these inbound-origin documents.

### Azure DL Event Processor

- **Runtime model:** A separate Azure Function (.NET isolated worker model), built and deployed from the same solution as the Azure Event Processor and depending on the same shared Cosmos events repository library and the same data-access registration helper (it does not depend on the utility library the primary processor uses for system-property translation, since it never re-parses a raw Event Hub message).
- **Deployment identity:** Deployed as a separate Azure Function App function named for its role as the dead-letter processor for the inbound pipeline. No Event Hub-specific batch/prefetch override was found in its host configuration, meaning it runs under the Azure Functions Event Hub trigger extension's own default batching behavior. `[Requires Clarification: the effective default maxBatchSize/prefetchCount/checkpoint frequency applied to the Azure DL Event Processor in the absence of an explicit host.json override, and whether production configuration overrides this.]`
- **Owning feature:** [Azure Routes, Event Hubs, and Inbound Persistence (F09)](../features/feature-azure-routes-event-hubs.md), as the dead-letter companion to the Azure Event Processor above.
- **Purpose:** The Azure DL Event Processor consumes the paired dead-letter Event Hub that the Azure Event Processor republishes to whenever it cannot persist an inbound event, and re-attempts the identical Cosmos DB insert for each dead-lettered record. It has no onward dead-letter target of its own: a record it still cannot persist is only surfaced by the AggregateException it raises for that invocation, which the Event Hub trigger's own redelivery mechanics then act on.

## Azure Event Processor and Azure DL Event Processor Trigger Contract

### Azure Event Processor

- **Trigger source:** The platform-wide inbound Event Hub named `storagehub`, read via an Event Hub-triggered binding using a shared core Event Hub connection configuration. This is the same platform-wide hub referenced in [Azure Routes, Event Hubs, and Inbound Persistence (F09)](../features/feature-azure-routes-event-hubs.md) as the always-on inbound telemetry/event pipeline — distinct from any individual Route's own dedicated Event Hub.
- **Delivery model:** Receives a batch of Event Hub events per invocation (observed configuration: up to 100 events per batch, with up to 500 events prefetched ahead of processing, and checkpoint advanced after every batch). Every event in the batch is processed concurrently rather than sequentially, so there is no in-batch ordering guarantee. The Event Hub trigger extension does not support per-record partial-batch-failure reporting the way some queue triggers do: the function either completes the whole invocation (allowing the checkpoint to advance) or throws and fails the whole invocation (so the Event Hub trigger's own redelivery mechanics are what re-deliver the batch, not an application-level requeue of individual records).
- **Payload shape (functional):** Each event in the batch carries, at minimum, the originating device's client/connection identifier, an enqueued/received timestamp from Azure IoT Hub, an Event Hub-side received timestamp (used only to compute a consumer-latency metric for logging), a message-source value identifying the event type (telemetry versus a lifecycle/twin/system event), the raw message body (decoded using whatever content-encoding the message declares, defaulting to UTF-8 when none is recognized), and an optional application-level property identifying the owning Device Group (used only for logging; it is not persisted onto the stored document).

### Azure DL Event Processor

- **Trigger source:** The paired dead-letter Event Hub named `storagehub-dlh`, read via the same shared core Event Hub connection configuration. This hub has exactly one producer: the Azure Event Processor's own failure-handling logic.
- **Delivery model:** Receives a batch of Event Hub events per invocation. Unlike the primary processor, each event in the batch is processed sequentially, in the order received. There is no partial-batch-failure reporting here either; an unresolved record anywhere in the batch causes the whole invocation to fail, which is the only mechanism that causes the Event Hub trigger to redeliver that batch.
- **Payload shape (functional):** Each dead-letter event body is the same inbound-event record structure the Azure Event Processor originally built and failed to persist — the document's identifier, client identifier, event type, received timestamp, epoch time, and the full message payload/properties — serialized as-is by the Azure Event Processor rather than re-parsed from a raw Azure IoT Hub message.

## Azure Event Processor and Azure DL Event Processor Upstream Dependencies

- **What produces the Azure Event Processor's trigger:** Azure IoT Hub itself, for every activated Azure Device Group. Per [Azure Routes, Event Hubs, and Inbound Persistence (F09)](../features/feature-azure-routes-event-hubs.md), independently of any Route configuration, every inbound device message and every device/system event (lifecycle, twin/shadow, and similar) is also delivered to this platform-wide inbound Event Hub. A device message only reaches Azure IoT Hub's routing/delivery layer at all if it carries the required `$.ct=application/json` system property (and, where used, the `$.ce=utf-8` encoding property); a message missing that property is not delivered anywhere, including to this pipeline.
- **Preconditions for the trigger to arrive at all:** The owning Device Group must be an activated Azure group with a provisioned IoT Hub, and the originating device must successfully publish (or Azure IoT Hub itself must emit) a message or system event that Azure IoT Hub is able to route — device connectivity, IoT Hub health, and the `$.ct` system-property requirement are all preconditions enforced upstream of this processor, not by it.
- **What produces the Azure DL Event Processor's trigger:** Only the Azure Event Processor's own per-event failure handling. After attempting every event in a batch, any event that could not be assigned a usable identifier/client identifier, or that failed a Cosmos DB insert for a reason other than a duplicate-key conflict, is explicitly republished to the dead-letter hub. No other service or platform event publishes to this hub.
- **Precondition for the Azure DL Event Processor's trigger to arrive at all:** The Azure Event Processor must have attempted an event from `storagehub` and been unable to complete its Cosmos DB insert for a non-duplicate reason (including never attempting the insert at all when the event could not be assigned a valid identifier or client identifier).

## Azure Event Processor and Azure DL Event Processor Processing Steps

### Azure Event Processor

1. Receive the batch of events from `storagehub`.
2. For every event in the batch, concurrently: translate the event's recognized system properties (client/connection identifier, enqueued timestamp, Event Hub-received timestamp, message-source/event-type indicator, user identifier, content type/encoding, correlation identifier) into a working record, decode the message body using the declared content-encoding (or UTF-8 if none is recognized or declared), and extract the optional Device Group identifier from the message's application properties purely for logging (it is removed from the properties bag and not persisted).
3. Derive a deterministic document identifier by hashing the combination of the client identifier, the IoT Hub-enqueued timestamp, and the decoded message body; this identifier — not a randomly generated one — is what makes a retried or redelivered copy of the same underlying message collapse onto the same stored document instead of creating a duplicate.
4. Determine the event type from the message-source system property when present, falling back to an explicit operation-type application property when the message-source property is absent.
5. Compute the document's epoch time and the collection's time-to-live anchor from the received timestamp, and assemble the full stored message (raw body plus message and system properties) alongside the derived identifier, client identifier, event type, received timestamp, and epoch time.
6. If the resulting record is missing a usable document identifier or a usable client identifier (the shard key for the Cosmos collection), skip the database write entirely for that event and queue it directly for dead-letter publication — a record that can never be correctly partitioned is never attempted against Cosmos DB.
7. Otherwise, attempt to insert the record into the shared Azure Events Collection in Cosmos DB. Transient database errors are retried automatically inside the shared repository's own resilience policy before this step observes a final outcome (see Failure, Retry, and Dead-Letter Behavior).
8. If the insert fails with anything other than a duplicate-key conflict, queue the record for dead-letter publication. A duplicate-key conflict is treated as a successful outcome (the record was already persisted by an earlier attempt) and is not queued.
9. After every event in the batch has been attempted, publish all queued (failed) records as a batch to the dead-letter hub, regardless of whether any individual event's Cosmos insert ultimately succeeded, failed, or was skipped for a missing identifier.
10. If, while classifying an insert failure as duplicate-or-not, an unexpected internal error is itself raised (rather than a normal database exception), that error is accumulated separately; if any such accumulated error exists after the batch finishes, the function invocation fails, causing Azure Functions' own Event Hub redelivery behavior to redeliver the entire batch (including events that were already successfully persisted or already dead-lettered in this same invocation).
- **Branching by cloud/region/feature flag:** None observed. The processor is Azure-only; it has no AWS-specific or region-specific branch.

### Azure DL Event Processor

1. Receive the batch of events from `storagehub-dlh`.
2. For each event, in order: deserialize the event body back into the same inbound-event record structure the Azure Event Processor originally built, and attempt to insert that record into the shared Azure Events Collection in Cosmos DB using the identifier and client identifier already present on the deserialized record (the Azure DL Event Processor does not re-derive or re-validate these fields).
3. On a successful insert, move on to the next event in the batch.
4. On an insert failure classified as a duplicate-key conflict, treat it as success (the record was already persisted by an earlier attempt — for example, an earlier partially processed batch that was redelivered) and move on to the next event without raising an error for that record.
5. On any other insert failure, record it as an unresolved failure for that event and continue processing the remaining events in the batch (one record's failure does not stop the rest of the batch from being attempted).
6. After every event in the batch has been attempted, if one or more events were recorded as unresolved failures, fail the function invocation so that Azure Functions' own Event Hub redelivery behavior redelivers the entire batch, including any events in that same batch that were already successfully persisted or already recognized as duplicates.
- **Branching by cloud/region/feature flag:** None observed; this processor is Azure-only and has no region-specific branch.

## Azure Event Processor and Azure DL Event Processor Downstream Outputs and Side Effects

### Azure Event Processor

- **Azure Cosmos DB — shared Azure Events Collection:** Creates a new document for every inbound telemetry/event record it successfully persists. This is the sole functional owner of the creation path for inbound-origin documents in this collection; it only ever inserts new documents and never updates an existing one for this record type. See [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md) for the shared collection's schema, shard key, and retention behavior.
- **Dead-letter Event Hub (`storagehub-dlh`):** Publishes a JSON-serialized copy of every event it could not persist (missing identifier/client identifier, or a non-duplicate insert failure). This hub has exactly one consumer: the Azure DL Event Processor. If a single failed record's serialized size exceeds what the dead-letter batch can carry, that record is logged as unsendable and is not included in the published batch — it is not retried through any other path by this processor. `[Requires Clarification: whether an oversized record that is logged and dropped at the dead-letter publish step is surfaced anywhere else for manual recovery.]`

### Azure DL Event Processor

- **Azure Cosmos DB — shared Azure Events Collection:** Writes to the identical collection the Azure Event Processor owns, using the identifier already carried on the dead-lettered record, so a successful DL-processor insert produces the same document the primary processor would have created had its own attempt succeeded. It never creates a differently-shaped document and never updates a record that already exists under a different identifier.
- **No further dead-letter hop:** The Azure DL Event Processor does not publish anywhere else on failure. A record it cannot resolve is left entirely to the Event Hub trigger's own redelivery of `storagehub-dlh`; no second dead-letter destination for this pipeline was found in the inspected source.

## Azure Event Processor and Azure DL Event Processor Failure, Retry, and Dead-Letter Behavior

This section is the core integration contract between the two services.

### Transient database failure and retry behavior (shared by both processors)

- Both processors use the same shared Cosmos DB resilience policy for the insert operation: transient errors (Cosmos "too many requests" and request-timeout conditions, among other classified transient MongoDB driver errors) are retried automatically with an exponential backoff (plus a small randomized jitter) before the insert is considered to have finally failed. The observed default allows a small, fixed number of total attempts with a short base delay, and both the attempt count and base delay are configurable per deployment through environment-provided resilience settings; unset settings fall back to the shared library's own defaults. `[Requires Clarification: whether production deployments override the shared library's default retry attempt count and base delay via environment configuration, or rely on the defaults observed in the repository.]`
- If a retried insert eventually fails with a duplicate-key conflict after an earlier attempt actually succeeded (for example, the write succeeded but the connection dropped before the Lambda — here, Function — observed the acknowledgment), that specific retry outcome is treated as a successful insert rather than a failure, because the first attempt's write is understood to have already landed.

### How a failed inbound event reaches the Azure DL Event Processor

- The Azure Event Processor's dead-letter publish step runs unconditionally after every batch, queuing every event that was skipped for a missing identifier/client identifier or that failed its Cosmos DB insert for a non-duplicate reason. This dead-letter hub is the only path by which an individual event's persistence failure is carried forward for a retry; it is not the same mechanism as the Event Hub trigger's own batch-level redelivery.
- Because the Azure Event Processor's dead-letter publish step always runs regardless of per-event outcome, a batch that completes without the invocation itself failing still produces entries on `storagehub-dlh` for every event that individually could not be persisted — these per-event dead-letter entries are independent of whether the overall function invocation is reported as succeeded or failed.
- **Dead-letter redelivery risk:** When a batch-level failure does occur (the invocation itself throws and Azure Functions redelivers the whole batch), any event that was already published to the dead-letter hub earlier in that same batch has no guard preventing it from being published to the dead-letter hub a second time on redelivery — the duplicate-identifier protection described above applies only to the Cosmos DB insert path, not to the dead-letter publish path itself. This matches the risk already documented at the feature level in [Azure Routes, Event Hubs, and Inbound Persistence (F09)](../features/feature-azure-routes-event-hubs.md).

### Azure DL Event Processor resolution behavior

- The Azure DL Event Processor does not distinguish between categories of dead-lettered failure the way the Azure Outbound DL Processor does for outbound messages (see [Azure Outbound Processor and Azure Outbound DL Processor Integration Contract](./service-azure-outbound-processor.md) for that contrasting pattern); it simply re-attempts the identical insert for every dead-lettered record using the identifier and client identifier already present on the record.
- A duplicate-key conflict on that retried insert is treated as success (the record was already persisted, either by the original attempt or an earlier redrive of the same dead-letter record), so the Azure DL Event Processor does not loop forever reprocessing an already-resolved record.
- A non-duplicate failure on the Azure DL Event Processor's own retry is treated as an unrecovered processing failure for that batch; no further dead-letter hop beyond `storagehub-dlh` was found in the inspected repositories. A record that reaches this point depends entirely on the Event Hub trigger's own redelivery/poison-message handling at the infrastructure level to ever be retried again. `[Requires Clarification: the Event Hub trigger's configured maximum redelivery attempts or poison-message handling destination for `storagehub-dlh`, which governs how long an unresolved record is retried before it is effectively lost to further automated processing.]`

### Poison-message and partial-batch behavior

- Neither processor uses any form of partial-batch-failure reporting; the Event Hub trigger binding used by both functions only supports succeeding or failing an entire invocation. Per-event failure isolation for the Azure Event Processor is achieved entirely by the processor's own internal per-event try/catch logic (an insert failure for one event does not stop other events in the same batch from being attempted), not by any Event Hub-native mechanism.
- A batch-level invocation failure (thrown by either processor) causes the whole batch — not just the unresolved events within it — to be redelivered according to the Event Hub trigger's own checkpoint and retry behavior, which is enforced outside the processors' own application code.

## Azure Event Processor and Azure DL Event Processor Idempotency and Ordering

### Azure Event Processor

- **Insert idempotency:** Safe to reprocess. The stored document identifier is deterministically derived from the client identifier, the IoT Hub-enqueued timestamp, and the raw message body, so redelivering the same underlying Azure IoT Hub message — whether through Event Hub's own at-least-once delivery or a batch-level redelivery after an invocation failure — produces the same identifier and collapses onto the same stored document rather than creating a duplicate.
- **Dead-letter publish idempotency:** Not guarded. As noted above, an event already published to `storagehub-dlh` earlier in a batch has no protection against being published to `storagehub-dlh` again if that same batch is redelivered after a later, unrelated failure.
- **Ordering:** Every event in a received batch is processed concurrently, not sequentially, so there is no ordering guarantee even within a single batch — including for multiple events originating from the same device. This matches the ordering behavior already documented for the inbound telemetry/event path in [Azure Routes, Event Hubs, and Inbound Persistence (F09)](../features/feature-azure-routes-event-hubs.md).

### Azure DL Event Processor

- **Insert idempotency:** Safe to reprocess, for the same reason as the primary processor — the dead-lettered record already carries the same deterministic identifier the Azure Event Processor derived, so a retried or redelivered dead-letter insert collapses onto the same stored document.
- **Ordering:** Events within a received dead-letter batch are processed sequentially, in the order received, unlike the primary processor's concurrent processing. There is no ordering relationship enforced or assumed between the original `storagehub` delivery attempt and the later dead-letter redrive for the same event.

## Azure Event Processor and Azure DL Event Processor State Owned and Observable

- **Authoritative fields:** The Azure Event Processor and the Azure DL Event Processor are the only services that create inbound-origin documents in the shared Azure Events Collection; between the two of them, whichever one succeeds first owns the document's identifier, client identifier, event type, received timestamp, epoch time, time-to-live anchor, and full message content. Unlike the Azure Outbound Processor's status field (see [Azure Outbound Processor and Azure Outbound DL Processor Integration Contract](./service-azure-outbound-processor.md)), inbound-origin documents created by this pair are not later updated by any other background service — there is no post-creation status transition for this record type.
- **How a QA engineer can verify success without source access:**
  - Query the shared Azure Events Collection for the expected client identifier and time range — directly in Cosmos DB, or through the control-plane message-harvesting capability that reads the same collection — and confirm a document exists with the expected event type and received timestamp.
  - A record's presence confirms the Azure Event Processor persisted it on the first attempt, the Azure DL Event Processor healed it after a dead-letter redrive, or (functionally indistinguishable from the stored document alone) some combination of both; distinguishing which processor actually performed the successful insert requires function-level logs rather than the stored document itself.
- **How a QA engineer can verify dead-letter routing and resolution without source access:**
  - Check the depth and contents of `storagehub-dlh`. A message present there indicates the Azure Event Processor could not persist it on a given attempt; a message that disappears shortly afterward, paired with the corresponding document now present in the Azure Events Collection, indicates the Azure DL Event Processor successfully healed it.
  - A message that remains in `storagehub-dlh` (or recurs there repeatedly) past the expected automatic-resolution window indicates either a genuinely unrecoverable insert failure or a record the Azure DL Event Processor keeps failing to resolve; the absence of any further dead-letter destination beyond this hub means there is no separate manual-review queue to check for this pipeline specifically. `[Requires Clarification: whether any operational alerting or dashboard exists on top of `storagehub-dlh` depth/age for this pipeline, since the application itself provides no further escalation destination.]`
  - The complete absence of a record from both the Azure Events Collection and `storagehub-dlh` indicates the underlying Azure IoT Hub message never reached `storagehub` at all — an upstream routing or connectivity issue outside either processor's own responsibility, per the trigger preconditions described above.

## Azure Event Processor and Azure DL Event Processor Multi-Region, Multi-Group, and DR Behavior

- Both Functions are Azure-only; no AWS equivalent or branch exists in either processor. Multi-Group mode (a device belonging to more than one Device Group) has no observed effect on this pipeline — the processors act purely on the Event Hub message content and do not look up or branch on group-membership relations.
- Neither Function contains region-specific branching logic of its own. The Event Hub connection, the dead-letter hub name, and the Cosmos DB connection are all resolved once per deployment from environment configuration and Key Vault-stored secrets rather than re-derived per message.
- **DR behavior:** No disaster-recovery-mode branch was found in either processor's source. Both Functions are purely downstream consumers of `storagehub` and `storagehub-dlh`: as long as the Event Hub namespace and the shared Azure Events Collection in Cosmos DB remain reachable, both Functions continue draining their respective hubs normally. `[Requires Clarification: whether `storagehub`, `storagehub-dlh`, and the Cosmos DB connection used by these two processors are themselves replicated or failed over during a declared DR event, and whether either Function App is deployed redundantly per region or per environment only.]`

## Azure Event Processor and Azure DL Event Processor Related Knowledge Base Documents

- [Azure Routes, Event Hubs, and Inbound Persistence (F09)](../features/feature-azure-routes-event-hubs.md) — owning feature; describes the full Route/Event Hub/inbound-persistence workflow, the `$.ct` delivery precondition, and the platform-level contrast with the separate Azure Error Event Processor pair.
- [Azure Outbound Processor and Azure Outbound DL Processor Integration Contract](./service-azure-outbound-processor.md) — a contrasting Azure-side primary/dead-letter pair sharing the same Cosmos DB events collection and resilience patterns, useful for comparing dead-letter resolution strategies.
- [Trimble IoT Services and Components Catalog](../foundation/services-and-components.md) — one-line catalog entries for both services documented here.
- [Trimble IoT Platform Dependencies and Integration Boundaries](../foundation/platform-dependencies.md) — Azure IoT Hub and Azure managed service dependency context.
- [Trimble IoT Data Model and Persistence Behavior](../foundation/data-model-and-persistence.md) — the shared Azure Events Collection schema, shard key, retention, and consistency notes referenced throughout this document.
- [Trimble IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md) — broader asynchronous queue/event handling patterns across the platform.
