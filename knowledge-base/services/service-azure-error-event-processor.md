---
id: service-azure-error-event-processor
title: Trimble IoT Azure Error Event Processor and Azure DL Error Event Processor Integration Contract
category: service
domain: iot
services:
  - Azure Error Event Processor
  - Azure DL Error Event Processor
status: draft
last_updated: 2026-12-30
tags:
  - azure-error-event-processor
  - azure-dl-error-event-processor
  - azure
  - event-hub
  - error-events
  - cosmos-db
  - dead-letter
  - background-service
  - azure-function
  - iot-hub
---

# Trimble IoT Azure Error Event Processor and Azure DL Error Event Processor Integration Contract

## Azure Error Event Processor and Azure DL Error Event Processor Overview and Ownership

### Azure Error Event Processor

- **Runtime model:** An Azure Function running on the isolated worker process model. It lives in the Trimble IoT Background Services repository and shares a Cosmos DB data-access library with the other Azure Event Hub processors (the Azure Event Processor, the Azure Lifecycle Event Processor, and this document's own dead-letter companion).
- **Deployment identity:** Deployed under the function name `ErrorEventProcessorFunction`.
- **Owning feature:** [Azure Routes, Event Hubs, and Inbound Persistence (F09)](../features/feature-azure-routes-event-hubs.md). The Azure Error Event Processor is the always-on error-pipeline half of that feature (distinct from the per-route, opt-in message pipeline and from the always-on inbound telemetry/event pipeline, which is covered by a separate "Azure Event Processor" service document maintained elsewhere).
- **Purpose:** The Azure Error Event Processor consumes the platform-wide stream of Azure device and routing error diagnostics, forwards each error to the owning Device Group's dedicated error-delivery Event Hub endpoint, and — once that forward succeeds — persists the error as a record in the shared Azure Cosmos DB events collection. It is the component that turns a raw Azure diagnostic log entry into both a consumer-visible error event and a harvestable history record.

### Azure DL Error Event Processor

- **Runtime model:** A separate Azure Function, also on the isolated worker process model, built and deployed from the same repository and the same solution as the Azure Error Event Processor, and sharing the identical Cosmos DB data-access library and the identical stored document shape. Unlike the primary processor, it has no Event Hub publishing dependency of its own — its only external dependency is the shared Cosmos DB repository.
- **Deployment identity:** Deployed under the function name `ErrorEventDLProcessorFunction`.
- **Owning feature:** [Azure Routes, Event Hubs, and Inbound Persistence (F09)](../features/feature-azure-routes-event-hubs.md), as the dead-letter triage companion to the Azure Error Event Processor above.
- **Purpose:** The Azure DL Error Event Processor persists error records that the Azure Error Event Processor could not get all the way through its own pipeline (a failed forward to the group's error endpoint, or a non-duplicate failure while saving to Cosmos DB after a successful forward). It performs no classification, suppression, or healing logic of its own — every record it receives is a straightforward retry of the same Cosmos DB insert the primary processor already attempted.

## Azure Error Event Processor and Azure DL Error Event Processor Trigger Contract

### Azure Error Event Processor

- **Trigger source:** A platform-wide Azure Event Hub named `iot-error`. This Event Hub is shared across all activated Azure Device Groups in the environment — it is not a per-group or per-route Event Hub.
- **Delivery model:** The function receives a batch of Event Hub messages per invocation. The observed batching configuration caps a batch at 20 messages, with a prefetch allowance of 500 messages and a checkpoint taken after every 100 processed messages. Within one invocation, every message in the batch is processed **sequentially**, and within one message every diagnostic record it carries is also processed sequentially — there is no concurrent/parallel processing of records in this pipeline. The Azure Event Hub trigger model does not support partial-batch-failure reporting: if the invocation throws, the entire batch is considered failed by the Functions host, independent of how many individual records inside it were actually handled successfully.
- **Payload shape (functional):** Each Event Hub message body is a JSON document containing a `records` array — a single message can carry more than one diagnostic record. Only records whose level is exactly `"Error"` are processed further; any other level (for example, informational records) is silently skipped — it is neither persisted nor dead-lettered. An eligible Error-level record carries an operation name, a category, a result description, a resource identifier (whose final path segment identifies which Device Group's error pipeline produced it), and a properties block that itself is a JSON string containing the affected device identifier, the connection protocol, a status code, and an error message.

### Azure DL Error Event Processor

- **Trigger source:** A second platform-wide Azure Event Hub named `iot-error-dlh`, dedicated to this pipeline's dead-letter traffic. This hub has exactly one producer — the Azure Error Event Processor's own dead-letter publish step — and exactly one consumer, this processor.
- **Delivery model:** The function receives a batch of Event Hub messages per invocation. No batching override was found configured for this function (unlike the primary processor), so the Azure Functions platform's own default Event Hub trigger batching applies. `[Requires Clarification: the exact default max batch size, prefetch count, and checkpoint frequency in effect for the deployed Azure DL Error Event Processor, since no explicit override was found in the inspected configuration.]` Messages within a batch are processed sequentially, and a batch-level failure (an unhandled exception from processing any message) fails the whole invocation, the same all-or-nothing behavior as the primary processor.
- **Payload shape (functional):** Each dead-lettered message body is the **complete, already-built stored-event document** that the Azure Error Event Processor would otherwise have inserted into Cosmos DB directly — including its deterministic record identifier, the device/client identifier, the event type, the computed epoch time, the received timestamp, and the full error message content (raw message, translated Event Hub system properties, and any message-level application properties). This is a materially different shape from what the primary processor received from Azure IoT Hub: the DL processor is handed a ready-to-insert document, not a raw diagnostic record to re-parse.

## Azure Error Event Processor and Azure DL Error Event Processor Upstream Dependencies

- **What produces the Azure Error Event Processor's trigger:** Every activated Azure Device Group is provisioned with an always-on Error delivery route on its Azure IoT Hub (alongside its Lifecycle and Shadow/Twin routes), independent of any customer-created Route. Azure IoT Hub itself generates error diagnostics for the group — for example, a device connection failure or an operation error — and forwards them onto the shared platform-wide `iot-error` Event Hub. This production path is external Azure IoT Hub behavior and is not itself implemented by this processor; see [Azure Routes, Event Hubs, and Inbound Persistence (F09)](../features/feature-azure-routes-event-hubs.md) for the full route/endpoint provisioning model.
- **Preconditions for the trigger to arrive at all:** The Device Group must be an activated Azure group (Azure IoT Hub routing and error delivery are Azure-only capabilities; there is no AWS equivalent of this pipeline). Azure IoT Hub must actually encounter a condition it classifies as an Error-level diagnostic for that group.
- **Precondition for a record to be forwarded successfully once received:** The processor resolves the final path segment of the error record's resource identifier to a configured Device Group identifier through an in-memory group-configuration lookup. If that lookup has no entry for the resolved key, the forward step fails immediately (logged as a missing group configuration) without ever calling the Azure error-delivery Event Hub, and the record is routed to the dead-letter hub.
- **What produces the Azure DL Error Event Processor's trigger:** Only the Azure Error Event Processor's own dead-letter publish step. A record reaches the `iot-error-dlh` hub when either the forward to the group's error-delivery endpoint did not succeed (missing group configuration, a record too large for the Event Hub batch, or an unhandled Event Hub publish exception), or the forward succeeded but the subsequent Cosmos DB insert threw an exception that was not classified as a duplicate-key conflict.
- **Precondition for the DL processor's trigger to arrive at all:** The Azure Error Event Processor must have run at least one batch containing a record it could not fully complete; no other service, API, or platform event publishes to this hub.

## Azure Error Event Processor and Azure DL Error Event Processor Processing Steps

### Azure Error Event Processor

1. Receive the Event Hub batch and, for each message, decode its body and read the `records` array it contains (one message may carry several diagnostic records).
2. For each record, check its level; only records marked `"Error"` continue to the remaining steps. Any other level is skipped without further action.
3. For an eligible Error-level record: parse its properties block to recover the affected device identifier (used as the stored record's client identifier), compute the received timestamp from the Event Hub's own enqueued-time metadata, and derive a deterministic record identifier by hashing the combination of the client identifier, the received timestamp, and the full record content. This same deterministic-identifier approach is what makes a retried write of the same underlying diagnostic naturally collapse into "already persisted" rather than creating a duplicate — consistent with the inbound-persistence behavior described in [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md).
4. Translate the Event Hub system properties attached to the record (encoding dates and byte-array values into storable forms) and assemble the record's stored message content, event type (`Error`), and time-to-live fields.
5. Resolve the error record's owning Device Group from the final path segment of its resource identifier, look up that group in the processor's in-memory group configuration, and forward the original parsed error (device identifier, protocol, status code, and error message) to that group's dedicated error-delivery Event Hub endpoint.
6. If the forward fails for any reason (unresolved group configuration, oversized batch, or Event Hub exception), the record is queued for the dead-letter hub and processing moves to the next record — no Cosmos DB write is attempted for a record whose forward failed.
7. If the forward succeeds but the record carries no usable client identifier, the record is logged and dropped: it is **not** persisted to Cosmos DB and **not** sent to the dead-letter hub. This is a deliberate asymmetry versus the inbound telemetry/event pipeline (Azure Event Processor), which always dead-letters a record it cannot persist — see the cross-pipeline note in [Azure Routes, Event Hubs, and Inbound Persistence (F09)](../features/feature-azure-routes-event-hubs.md).
8. If the forward succeeds and a client identifier is present, the record is inserted into the shared Azure Cosmos DB events collection. A duplicate-key failure on that insert is treated as success (the record was already persisted by an earlier attempt); any other insert failure queues the record for the dead-letter hub.
9. After every message and every record in the batch has been processed, all records queued for the dead-letter hub (across the whole batch) are published together to the `iot-error-dlh` Event Hub. This publish step always runs, even when some records earlier in the batch raised unhandled exceptions, because it is the invocation's final cleanup step regardless of outcome.
10. If any record in the batch raised an unhandled exception during parsing or processing, the function raises a combined exception after the dead-letter publish completes, which is how the Functions host is told the invocation itself failed (as distinct from an individual record being routed to the dead-letter hub, which is a normal, successful outcome for that record).
- **Branching by cloud/region/feature flag:** None observed. The processor has a single code path; it is Azure-only by construction (it is triggered from an Azure-only Event Hub) and does not branch on which Device Group a record belongs to beyond the per-record group-configuration lookup in step 5.

### Azure DL Error Event Processor

1. Receive the batch of dead-lettered messages from `iot-error-dlh`.
2. For each message, decode the body directly into the same stored-event document shape the primary processor would have inserted — no re-parsing of the original Azure diagnostic record occurs here, because the primary processor already did that work before dead-lettering.
3. Insert the document into the shared Azure Cosmos DB events collection using the same insert path the primary processor uses.
4. A duplicate-key failure on that insert is treated as success — the record was evidently already persisted by an earlier attempt (for example, a prior partially-successful batch that was redelivered) — and processing moves to the next record in the batch without raising an error for it.
5. Any other insert failure for an individual record is recorded, and processing continues with the remaining records in the batch.
6. After the whole batch is processed, if any record produced a non-duplicate-key failure, the function raises a combined exception covering all of them, which fails the invocation as a whole (there is no per-record dead-letter beyond this hub — see Failure, Retry, and Dead-Letter Behavior below).
- **Branching by cloud/region/feature flag:** None observed; this processor has a single, unconditional code path.

## Azure Error Event Processor and Azure DL Error Event Processor Downstream Outputs and Side Effects

### Azure Error Event Processor

- **Group error-delivery Event Hub (external, consumer-facing):** Publishes the parsed error (operation, category, result description, and device/protocol/status/error details) to the owning Device Group's dedicated error-delivery endpoint. This is the same delivery endpoint surfaced to applications when a group is activated or a route is created, and it is one of the three always-on endpoint types (alongside Lifecycle and Shadow/Twin) that a Device Group exposes; see [Azure Routes, Event Hubs, and Inbound Persistence (F09)](../features/feature-azure-routes-event-hubs.md).
- **Azure Cosmos DB events collection:** Inserts the error record (event type `Error`) into the same shared collection described in [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md) (30-day TTL). This processor is the sole writer that creates this specific document; nothing later updates or overwrites it.
- **Dead-letter Event Hub (`iot-error-dlh`):** Publishes every record that could not be forwarded, or that failed a non-duplicate Cosmos DB insert after a successful forward. This hub has exactly one consumer: the Azure DL Error Event Processor.

### Azure DL Error Event Processor

- **Azure Cosmos DB events collection:** Writes to the identical collection and document shape the primary processor owns, using the identical insert path. It never calls the group's error-delivery Event Hub and never re-publishes to any dead-letter destination of its own — a record this processor cannot resolve is left to fail the invocation, with no further automated hop beyond this hub.

## Azure Error Event Processor and Azure DL Error Event Processor Failure, Retry, and Dead-Letter Behavior

This section is the core integration contract between the two services.

### Azure Error Event Processor transient failure and retry behavior

- **Group error-delivery Event Hub publish:** Wrapped in an application-level retry policy that retries only a specific subset of Event Hub failure reasons (general error, quota exceeded, service busy, service timeout, and service communication problem — notably not, for example, an authorization failure). The observed retry configuration allows exactly one retry after a fixed five-second delay. `[Requires Clarification: separate "MaxRetryAttempts" and "RetryTimespan" application settings are present in the processor's configuration but were not found wired into this retry policy in the inspected source — the policy's retry count and delay appear to be fixed in code rather than driven by those settings; this should be reconciled against the currently deployed behavior.]`
- **Cosmos DB insert:** Relies on the shared Cosmos events repository's own built-in retry layer, which retries a configurable number of times (observed default of three attempts) with an increasing delay for transient database conditions (for example, a "too many requests" or execution-timeout condition), and which never retries a duplicate-key failure.
- **Dead-letter hub publish:** Uses the same application-level retry policy and failure-reason filter as the group error-delivery publish (one retry after five seconds, for the same subset of transient Event Hub failure reasons).

### How a failed error record reaches the Azure DL Error Event Processor

- A record that cannot be forwarded to its group's error-delivery endpoint, or that fails a non-duplicate Cosmos DB insert after a successful forward, is collected in memory across the whole batch and republished — as a single batch — to the `iot-error-dlh` hub once the batch finishes processing. This dead-letter publish is the processor's own explicit action; it is not the Event Hub trigger's native redrive mechanism.
- Because the dead-letter publish runs in a cleanup step that always executes, a batch that also raised unhandled per-record exceptions still gets its already-identified failed records dead-lettered before the invocation is reported as failed to the Functions host.
- **Redelivery risk on a batch-level failure:** If the batch is only partially processed before an unhandled exception is raised, and the Functions host redelivers the whole batch as a result, any record that was already dead-lettered earlier in that batch has no guard preventing it from being dead-lettered a second time on redelivery. The duplicate-key protection in this pipeline applies only to the Cosmos DB insert path, not to the dead-letter-hub publish path. `[Requires Clarification: whether this redelivery/duplicate-dead-letter risk — confirmed for the paired inbound telemetry/event pipeline in F09 — is also independently confirmed for this error pipeline's dead-letter publish path, or only inferred by analogy from the shared code pattern.]`

### Azure DL Error Event Processor resolution behavior

- The Azure DL Error Event Processor performs no false-positive suppression, healing, or classification logic of the kind documented for the [Azure Outbound DL Processor](./service-azure-outbound-processor.md). Every record it receives is simply re-inserted into Cosmos DB using the same insert path the primary processor already attempted.
- A duplicate-key failure on that retried insert is treated as success — the record was already persisted by an earlier attempt — so the dead-letter consumer does not loop forever on an already-resolved record.
- A non-duplicate failure on the retried insert is treated as an unresolved processing failure for that record, which contributes to failing the whole invocation (see Poison-message and partial-batch behavior below). No further dead-letter hop beyond `iot-error-dlh` was found in the inspected source; a record that keeps failing here depends entirely on the hub's own platform-level redelivery/retention behavior to eventually be retried or aged out. `[Requires Clarification: the Event Hub-level redelivery count, retry/backoff behavior, and retention period actually configured for `iot-error-dlh` in production were not found in the inspected application source.]`

### Poison-message and partial-batch behavior

- Neither processor uses a partial-batch-failure reporting mechanism — the Azure Event Hub trigger model used by both functions does not expose one in the way the SQS-triggered background services do. A batch is either fully acknowledged (no unhandled exception) or fully failed (an exception is raised after any in-flight dead-letter publish completes), regardless of how many individual records within it were actually resolved.
- A message body that cannot be parsed as the expected JSON shape raises an exception for that message and contributes to failing the whole invocation; it is not itself dead-lettered by either processor (the dead-letter hub only receives records that were successfully parsed but then failed a later step).

## Azure Error Event Processor and Azure DL Error Event Processor Idempotency and Ordering

### Azure Error Event Processor

- **Cosmos DB insert:** Safe to reprocess. The stored record's identifier is derived deterministically from the client identifier, the received timestamp, and the full record content, so redelivering the same underlying diagnostic produces the same identifier and a retried insert is naturally treated as "already persisted" via duplicate-key detection rather than as a new document.
- **Group error-delivery Event Hub publish:** Not guarded for idempotency. A forward that is retried (for example, because an earlier attempt's Event Hub call timed out but may have actually been delivered) can result in the same error being delivered twice to the group's consumer-facing endpoint; downstream consumers of that endpoint must tolerate duplicates.
- **Ordering:** Within one invocation, every message and every record inside it is processed strictly sequentially — this pipeline does not process records concurrently, unlike the paired inbound telemetry/event pipeline (Azure Event Processor), which processes its batch concurrently. Ordering across different invocations, or across partitions of the `iot-error` Event Hub, is not guaranteed by this processor; any cross-partition ordering depends entirely on how Azure IoT Hub itself assigns error diagnostics to partitions upstream, which is outside this processor's control and was not verified in the inspected source.

### Azure DL Error Event Processor

- **Cosmos DB insert:** Safe to reprocess for the same reason as the primary processor's insert step — it is the identical insert path against the identical deterministic identifier.
- **Ordering:** Messages within a dead-letter batch are processed sequentially, but no ordering relationship is enforced or assumed between when a record was originally dead-lettered and when this processor eventually retries it; records from different original batches, or different partitions of `iot-error-dlh`, can be interleaved.

## Azure Error Event Processor and Azure DL Error Event Processor State Owned and Observable

- **Authoritative fields:** The Azure Error Event Processor is the component that creates each Error-type document in the shared Azure Cosmos DB events collection — it is the sole owner of that document's existence and initial content. The Azure DL Error Event Processor writes to the identical collection using the identical insert path, but only for records the primary processor could not fully resolve; it never introduces a different document shape or a status field of its own (unlike the Azure Outbound Processor pair, this pipeline's documents carry no separate delivery-status field that gets updated after creation).
- **How a QA engineer can verify success without source access:**
  - Check the owning Device Group's error-delivery Event Hub endpoint for the expected error event, published directly by the Azure Error Event Processor.
  - Check the Azure Cosmos DB events collection (or the message-harvesting API backed by it, where applicable) for a document with event type `Error` and the expected device/client identifier and received timestamp.
  - `[Requires Clarification: platform API documentation indicates that Error-type events are available only through the group's Error Event Hub endpoint and are not returned by the message-harvesting/Messages API, which would mean the Cosmos DB document described above, while it exists, may not be independently retrievable by a QA engineer through that API — this should be reconciled against the harvesting-retrieval expectation stated in F09's QA Considerations before QA scripts rely on it.]`
- **How a QA engineer can verify dead-letter routing without source access:**
  - Check the depth and contents of the `iot-error-dlh` Event Hub (for example, via a dedicated Consumer Group) for records that the primary processor could not forward or persist.
  - A record that disappears from `iot-error-dlh` after the Azure DL Error Event Processor runs, paired with that record's document now present in the Cosmos DB events collection, indicates a successful dead-letter resolution.
  - A record that a QA engineer cannot find in either the group's error-delivery endpoint history or the Cosmos DB events collection, for a device/client identifier known to have an unresolvable identifier, is consistent with the silent-drop behavior described above (a forward that succeeded for a record with no usable client identifier) rather than a processing failure — these two outcomes are not distinguishable from the dead-letter hub's contents alone.

## Azure Error Event Processor and Azure DL Error Event Processor Multi-Region, Multi-Group, and DR Behavior

- Both functions are deployed as part of the regional Azure background-services deployment for an environment. Neither function contains region-branching logic of its own; the group-to-Event-Hub-name resolution used by the primary processor is driven entirely by its own group-configuration lookup, not by any region check in code.
- **Multi-group behavior:** The primary processor's per-record routing is scoped to whichever single Device Group the error record's resource identifier resolves to; no fan-out across multiple groups or across a device's multiple group memberships was found in either processor.
- **DR behavior:** Neither function contains an explicit disaster-recovery-mode code branch. As long as the `iot-error` hub, the `iot-error-dlh` hub, each group's error-delivery endpoint, and the Cosmos DB events collection remain reachable, both functions continue operating normally. DR-mode write-blocking for provisioning/configuration APIs (described in [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)) governs the control-plane APIs that provision Device Groups and their error-delivery endpoints, not these two event-driven processors directly. `[Requires Clarification: whether the `iot-error` hub, the `iot-error-dlh` hub, and the Cosmos DB connection used by these two processors are themselves replicated or failed over during a declared DR event — this was not found in the inspected application source and is an infrastructure-level concern outside this repository.]`

## Azure Error Event Processor and Azure DL Error Event Processor Related Knowledge Base Documents

- [Azure Routes, Event Hubs, and Inbound Persistence (F09)](../features/feature-azure-routes-event-hubs.md) — owning feature; describes the full route/endpoint provisioning model, the always-on Lifecycle/Shadow/Error endpoints, and the cross-pipeline contrast with the inbound telemetry/event pipeline.
- [Azure Outbound Processor and Azure Outbound DL Processor Integration Contract](./service-azure-outbound-processor.md) — the companion primary/DL pattern used elsewhere in the Azure pipeline, useful for contrasting dead-letter suppression/healing logic (present there, absent here) with this pipeline's simpler retry-only dead-letter consumer.
- [Trimble IoT Services and Components Catalog](../foundation/services-and-components.md) — one-line catalog entries for both services documented here, and for the separate (non-error) Azure Event Processor pair.
- [Trimble IoT Platform Dependencies and Integration Boundaries](../foundation/platform-dependencies.md) — Azure IoT Hub and Azure managed service dependency context.
- [Trimble IoT Data Model and Persistence Behavior](../foundation/data-model-and-persistence.md) — the shared Azure Cosmos DB events collection schema, retention, and consistency notes referenced throughout this document.
- [Trimble IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md) — DR write-allowlist context for the upstream Device Group and route provisioning APIs that create the error-delivery endpoints this processor publishes to.
