---
id: service-license-events-processor
title: Trimble IoT License Events Processor and License Events DL Processor Integration Contract
category: service
domain: iot
services:
  - License Events Processor
  - License Events DL Processor
status: draft
last_updated: 2026-12-30
tags:
  - license-events
  - dead-letter-queue
  - trimble-event-service
  - named-shadow
  - outbound-messages
  - aws
  - azure
  - background-service
---

# Trimble IoT License Events Processor and License Events DL Processor Integration Contract

## License Events Processor and DL Processor Service Overview and Ownership

**License Events Processor** is a long-running containerized worker (no public HTTP surface) that connects to the Trimble Event Service over a WebSocket connection and continuously consumes platform license-assigned and license-revoked events, resolving each event's license holder to an IoT device and delivering a notification on the device's cloud channel. Its deployed container image is published under the name `nexgen-license`. It runs in the same repository family as other IoT background workers; the exact container orchestration platform (Kubernetes, ECS, or another runtime) hosting the deployed image is `[Requires Clarification: container orchestration platform and namespace/deployment name for the License Events Processor worker]`.

**License Events DL Processor** is a paired AWS Lambda function that is triggered by the SQS dead-letter queue the License Events Processor writes to when it cannot complete delivery for a given license event. It reprocesses the specific failed step (device lookup, AWS shadow write, Azure outbound message send, or Azure outbound message status check) rather than restarting the whole event from scratch. Per the Knowledge Base pairing convention, this document covers both components together because the DL processor exists solely to retry failures produced by the primary worker and shares its business logic for device lookup and message routing.

Both services belong to a single owning feature:

- [F17 Platform License Event Notifications](../features/feature-platform-license-event-notifications.md) — the only feature that drives these two services; there is no other owning feature.

**Plain-language purpose:** EMS (Enterprise Management System) and, optionally, TLS (Trimble License Server) raise license-assigned and license-revoked events on the Trimble Event Service. The License Events Processor is the sole consumer of those events on the IoT side; it validates each event, looks up the device that is the license holder, and pushes the event to that device over whichever cloud channel the device uses (an AWS named device shadow or an Azure outbound message). The License Events DL Processor exists purely to give delivery or lookup failures a second, narrower-scoped attempt before they are left for manual investigation.

## License Events Processor and DL Processor Trigger Contract

### License Events Processor Trigger

- **Trigger source:** a WebSocket subscription to the Trimble Event Service, established and polled through the shared Trimble Events client library. This is a platform event subscription, not a raw message queue or stream table.
- **Delivery model:** long-polling, push-style delivery over a persistent WebSocket connection. The worker issues a poll request and the Trimble Event Service holds the connection until events are available or a timeout elapses; delivered events arrive in a batch, and the worker loops to poll again after a configurable delay between each poll cycle (observed default: 1 second). There is no FIFO/strict-ordering guarantee advertised on this subscription path, and the worker does not use the Trimble Event Service's optional entity-ordering feature.
- **Two independent subscriptions run in parallel inside the same worker process:**
  - An EMS-sourced subscription (consumer name `EMSEventConsumer`), always active.
  - A TLS-sourced subscription (consumer name `TLSEventConsumer`), started only when its namespace is configured; if not configured, only the EMS subscription runs and this is treated as expected, intentional configuration — not a failure.
- **Subscription identity (functional values observed in configuration, not business logic):** the EMS subscription listens on a namespace/event/version combination associated with Trimble's entitlement event domain; the TLS subscription listens on a separate namespace/event/version combination associated with Trimble's license-server event domain. Each subscription authenticates to the Trimble Event Service using OAuth client-credentials style configuration (an application identity, a client secret, and a token scope) and reconnects automatically up to a configured number of connection retries (observed default: 5) if the WebSocket connection drops.
- **Acknowledgment model:** the worker does not call the Trimble Event Service's explicit-acknowledgment method on inbound events. With explicit acknowledgment not enabled, the client library's own automatic acknowledgment applies once an event is delivered to the worker's callback — meaning the Trimble Event Service considers the event delivered and will not itself redeliver it due to a downstream processing failure. Recovery from a processing failure after that point depends entirely on this feature's own dead-letter queue, not on Trimble Event Service redelivery.
- **Expected payload shape (functional terms):** each delivered message carries a license event envelope with an identifier, a type/subject indicating license-assigned or license-revoked, a declared source (identifying whether it came from the EMS or TLS domain), and a nested data payload containing an entitlement identifier, a license identifier, a license holder identifier, and SKU information. The holder identifier is expected to be the UUID of an IoT device.

### License Events DL Processor Trigger

- **Trigger source:** an AWS SQS dead-letter queue populated only by the License Events Processor (observed functional name pattern: `iot-licensenotify-dlq`). This is a standard Lambda-to-SQS event source mapping, not a stream or platform event subscription.
- **Delivery model:** batch SQS delivery; the function iterates every message in the batch and processes each independently. The function does **not** report partial-batch failures back to SQS — see [Failure, Retry, and Dead-Letter Behavior](#license-events-processor-and-dl-processor-failure-retry-and-dead-letter-behavior) below for what this means for message removal.
- **Expected payload shape (functional terms):** each dead-letter message carries a failure record containing a failure type (a database-lookup retry or an API-call retry), a failure reason identifying which specific step failed, the original license event envelope, the previously resolved device record (when one was already found), an Azure outbound-message response identifier (only populated when an Azure send had already succeeded before a later step failed), and exception detail text for diagnostics.

## License Events Processor and DL Processor Upstream Dependencies

- **What produces the trigger for the License Events Processor:** EMS always, and TLS when the platform has it enabled for a given environment, raise license-assigned or license-revoked events on the Trimble Event Service whenever a license is assigned to or revoked from a holder. The IoT platform does not control when these events fire; it only subscribes to them. See [Platform Dependencies](../foundation/platform-dependencies.md) for the Trimble Event Service's general delivery characteristics (up to a multi-day unacknowledged-message retention window, acknowledgment timeout behavior, and best-effort ordering).
- **Precondition for the trigger to arrive at all:** the Trimble Event Service connection must be established and the relevant namespace/event/version subscription must be active. If the WebSocket connection cannot be established or stays down beyond the configured connection-retry attempts, no license events reach the worker until connectivity is restored; events already published during the outage are expected to be retained and redelivered per the Trimble Event Service's own retention window once the subscription reconnects, consistent with [Platform Dependencies](../foundation/platform-dependencies.md).
- **What produces the trigger for the License Events DL Processor:** only the License Events Processor writes to its dead-letter queue, and only when the specific failure conditions described in [Failure, Retry, and Dead-Letter Behavior](#license-events-processor-and-dl-processor-failure-retry-and-dead-letter-behavior) occur. No other service or external caller writes to this queue.
- **Preconditions that must hold for a device to actually receive a notification once an event arrives:** the license holder identifier on the event must match an already-activated device record in the IoT platform's device store (see [F02 Device Activation and Lifecycle](../features/feature-device-activation-lifecycle.md)), and that device record must carry a resolvable region value so the processor can decide between the AWS and Azure delivery channels.

## License Events Processor and DL Processor Processing Steps

### License Events Processor — Successful Run

1. On each poll cycle, the active subscription(s) receive zero or more license event messages from the Trimble Event Service. Multiple messages received in the same batch are processed in parallel by the worker, with no ordering enforced across them.
2. For each message, the worker deserializes the outer event envelope and confirms its data and subject fields are present; if not, the event is dropped (logged only, no dead-letter entry).
3. The worker deserializes the nested data payload (entitlement, license, holder, SKU information); if this fails, the event is dropped (logged only).
4. The worker validates the event: the declared source must match the subscription it arrived on (when a subscription has an expected source configured), the type/subject must be a recognized license event type, and the holder identifier must be present and a syntactically valid UUID. Any validation failure drops the event with a log entry only — none of these specific failures route to the dead-letter queue, including the malformed-UUID case, which is a deliberate exclusion so one bad identifier cannot block other events in the same batch.
5. The worker looks up the holder identifier as a device identifier in the device store. If no matching device exists, the event is dropped silently (informational/warning log only, no dead-letter entry, no error). If the lookup itself throws an error (a data-access failure, not a "not found" result), the event is routed to the dead-letter queue with a database-retry failure type.
6. If a device is found, the worker inspects the device's recorded region and branches:
   - **AWS-pattern region:** writes the license event as the desired state of the device's reserved `platform-license-notification` named shadow, through the IoT Control Plane API.
   - **Recognized Azure region:** sends the license event as an Azure outbound message carrying the platform-event property, through the IoT Control Plane API, then polls the same API for that message's delivery status until it reaches a terminal state or a bounded number of status-check retries is exhausted.
   - **Any other region value:** no delivery attempt is made; the event is logged as a warning and treated as fully processed — no dead-letter entry is created for this case. See [Error Handling and Edge Cases](../features/feature-platform-license-event-notifications.md#platform-license-event-notifications-error-handling-and-edge-cases) in the owning feature document for the full implication of this behavior.
7. If the delivery attempt itself throws an error (an AWS shadow write failure, an Azure send failure, or an Azure status-check failure after exhausting their respective HTTP-level retries), the event is routed to the dead-letter queue with an API-retry failure type and a failure reason identifying which specific step failed.
8. If the device record exists but its region value is empty or missing entirely (distinct from an unrecognized region value), the event is also routed to the dead-letter queue with an API-retry failure type, but with a failure reason that does not match any of the three recognized API failure reasons used elsewhere in this contract — see the regression note under [Failure, Retry, and Dead-Letter Behavior](#license-events-processor-and-dl-processor-failure-retry-and-dead-letter-behavior).

There is no cloud-provider or region branching in how events are received from the Trimble Event Service itself; the AWS-versus-Azure branching happens only at the delivery-decision step above, driven by the resolved device's region.

### License Events DL Processor — Successful Run

1. For each dead-letter message in the triggering batch, the function deserializes the failure record.
2. If the failure type is a database-retry failure (the original device lookup threw an error rather than finding no device), the function re-resolves the holder identifier against the device store from scratch and, if a device is now found, retries the full delivery decision (AWS shadow write or Azure outbound send, including status polling) exactly as the primary worker would.
3. If the failure type is an API-retry failure, the function branches on the recorded failure reason and retries only that specific step, reusing the device record and license event already carried on the dead-letter message (no repeated device lookup):
   - AWS shadow-write failure reason: retries the shadow write only.
   - Azure outbound-send failure reason: retries the outbound send and, if it succeeds and reports a pending state, resumes status polling.
   - Azure outbound status-check failure reason: retries only the status check against the already-sent message's response identifier, without sending a duplicate outbound message.
   - Any other failure reason value (including the region-missing case described above): logged as an unrecognized failure reason and left unprocessed — no retry is attempted for this case.
4. The function logs the outcome of each message's retry attempt and moves to the next message in the batch; it does not stop processing the remaining batch if one message's retry throws an exception.

## License Events Processor and DL Processor Downstream Outputs and Side Effects

- **AWS devices:** a successful AWS-path run from either component results in the license event becoming the desired state of the device's reserved `platform-license-notification` named shadow, a store owned by [F12 Device State Management](../features/feature-device-state-management.md). Neither component owns this store directly; they are the only producers authorized to write this specific reserved shadow name.
- **Azure devices:** a successful Azure-path run results in a new outbound-message record (carrying the platform-event property) in the store owned by [F07 Cloud-to-Device Messaging](../features/feature-cloud-to-device-messaging.md). From that point forward, the message's actual device delivery and delivery-feedback recording follow F07's existing outbound-message pipeline unchanged; neither License Events component tracks that downstream delivery beyond the terminal-status poll described above.
- **Dead-letter queue writes:** the License Events Processor is the only producer that writes to its dead-letter queue. Each entry carries enough of the original event, the failure type/reason, and (when already resolved) the device record to let the DL processor resume from the failed step without a redundant device lookup for API-retry failures.
- **No direct writes to the shared device/resource store:** neither component writes to the IoT platform's core device store (`iotcore`, see [Data Model and Persistence](../foundation/data-model-and-persistence.md)); both only read device records from it.
- **No consumers other than the device itself and F07's pipeline:** no other IoT background service subscribes to or consumes the outputs of either License Events component directly.

## License Events Processor and DL Processor Failure, Retry, and Dead-Letter Behavior

### Transient Failure and Retry Behavior

- HTTP calls the License Events Processor makes to the IoT Control Plane API (the AWS shadow write, the Azure outbound-message send, and the Azure outbound-message status check) are wrapped in a fixed-interval retry policy: a configured number of retry attempts (observed default: 3) with a fixed wait between each attempt (observed default: 5 seconds), retrying on any non-success HTTP response. The Azure outbound-message status check has an additional, outer-level retry loop around the whole "is the message sent" determination, using the same attempt count and wait interval, so a transient Azure status-check failure can be retried twice over (once at the HTTP level, once at the status-determination level) before it is treated as a true failure.
- The License Events DL Processor reuses the identical HTTP-level retry configuration for its own AWS/Azure retry calls, since it shares the same underlying API client logic as the primary worker.
- The Trimble Event Service WebSocket connection itself reconnects automatically up to a configured number of attempts (observed default: 5) if it drops; behavior after those reconnect attempts are exhausted is `[Requires Clarification: confirmed behavior of the worker once WebSocket connection-retry attempts are exhausted — whether the process exits, keeps retrying indefinitely at the Trimble Event Service client level, or requires an external restart]`.

### Dead-Letter Destination and What a QA Engineer Should Expect to Find There

- **Destination:** a dedicated SQS queue used only by this feature (observed functional name pattern: `iot-licensenotify-dlq`). This is an application-level dead-letter queue, not the Trimble Event Service's own redelivery mechanism.
- **What routes there:** only a device-lookup data-access error, or a delivery-step failure (AWS shadow write, Azure outbound send, or Azure outbound status check) that exhausts its retries. Validation failures (bad envelope, wrong source, wrong type, missing or malformed holder identifier) and the "device not found" and "unrecognized region" outcomes are explicitly excluded from the dead-letter queue by design — see [Error Handling and Edge Cases](../features/feature-platform-license-event-notifications.md#platform-license-event-notifications-error-handling-and-edge-cases) in the owning feature document for the full list and rationale.
- **What a QA engineer should expect in a dead-letter entry:** a record identifying whether the failure was a database-retry or API-retry type, the specific failure reason for API-retry entries (AWS shadow write, Azure send, or Azure status check), the original license event, the resolved device record if one was already known, and exception details.

### Self-Healing, Suppression, and Partial-Batch Behavior

- The License Events DL Processor does **not** report partial-batch failures back to SQS: any exception encountered while retrying an individual dead-letter message is caught and logged inside the per-message processing step rather than being rethrown out of the batch handler. The practical consequence is that the Lambda runtime treats the whole batch as successfully processed and the dead-letter message is removed from the queue after one retry attempt, **even if that retry attempt failed**. There is no further redrive to a second-level dead-letter queue. This matches the owning feature document's statement that the dead-letter processor does not re-queue a failed retry attempt, and it is a significant QA regression hotspot: a failed retry is not retried again automatically and does not remain visibly on the queue for a second attempt.
- **Unrecognized failure-reason gap:** a dead-letter entry produced because the resolved device record has an empty or missing region value carries a failure reason that does not match any of the three recognized API failure reasons (AWS shadow write, Azure send, Azure status check). The DL processor's failure-reason branching treats this as an unrecognized reason, logs a warning, and leaves the message unprocessed — meaning this specific failure category is, in practice, never retried by the DL processor even though it was routed to the dead-letter queue as an API-retry failure. QA should treat this as a known gap worth confirming rather than an intentional suppression mechanism: `[Requires Clarification: whether the empty/missing-region dead-letter case is an intentionally unhandled condition or an unaddressed gap in the DL processor's failure-reason branching]`.
- No other false-positive suppression logic (comparable to the Azure Outbound DL Processor's Cosmos DB cross-check, see [Services and Components Catalog](../foundation/services-and-components.md)) exists in either License Events component.

## License Events Processor and DL Processor Idempotency and Ordering

- **AWS shadow write:** idempotent. Retrying the same license event's shadow write (by either component) simply overwrites the same reserved shadow's desired state with the same values; no duplicate side effect results from reprocessing.
- **Azure outbound-message send:** **not** idempotent. Each successful send call creates a new outbound-message record. If a send has already succeeded but the processor failed before or during recording that success (for example, a crash between the send and the subsequent status check), a later retry of the same event by the DL processor using an API-retry failure reason of "Azure send" would send a second, duplicate outbound message rather than resuming the status check on the first one. The dead-letter record's dedicated response-identifier field exists specifically to let a status-check-only failure resume against the already-sent message instead of re-sending, but this protection only applies when the failure reason recorded is specifically the status-check reason, not the send reason.
- **Device lookup (DB retry path):** idempotent; re-resolving the holder identifier from the device store is a read-only operation and is safe to repeat any number of times.
- **Message ordering:** no ordering guarantee is enforced by either component. The Trimble Event Service makes a best effort to preserve publish order but the worker does not use its optional entity-ordering feature, and messages delivered in the same poll batch are processed in parallel rather than sequentially. Rapid successive events for the same license holder (for example, an assign immediately followed by a revoke) can be delivered to the device out of order; no explicit ordering guarantee should be assumed for this path.

## License Events Processor and DL Processor State Owned and Observable

- Neither component is authoritative for any field on the device record itself; they only read the device's identifier and region from the device store owned by [F02 Device Activation and Lifecycle](../features/feature-device-activation-lifecycle.md) and [F12 Device State Management](../features/feature-device-state-management.md).
- **How a QA engineer can verify a successful AWS-path run without source access:** read the device's reserved `platform-license-notification` named shadow's desired state and confirm it reflects the expected license event fields.
- **How a QA engineer can verify a successful Azure-path run without source access:** query the device's outbound messages through the IoT Control Plane API (owned by F07) and confirm a new message with the platform-event property and the expected license event fields exists, along with its delivery status progression.
- **How a QA engineer can verify a failure:** check the dead-letter queue depth and inspect message bodies for the failure type, failure reason, and exception details described above. An empty dead-letter queue does not by itself confirm successful delivery — the "unresolved holder" and "unrecognized region" cases are silent no-ops that never reach the queue, so shadow/outbound state must also be checked directly for those scenarios (see the owning feature document's regression hotspots).
- Neither component exposes a status field, counter, or health endpoint of its own beyond standard application logs; there is no dedicated status store for in-flight or completed license notifications outside of the two destination stores above and the transient dead-letter queue.

## License Events Processor and DL Processor Multi-Region, Multi-Group, and DR Behavior

Not applicable. Neither component implements region-specific branching, multi-group fan-out, or disaster-recovery-mode behavior of its own. The only region-sensitive decision either component makes is the AWS-versus-Azure delivery-channel choice described in [Processing Steps](#license-events-processor-and-dl-processor-processing-steps) above, which is a routing decision based on the target device's already-recorded region, not a DR or multi-region failover mechanism. General platform-level DR behavior for the Trimble Event Service connection itself is covered by [Platform Dependencies](../foundation/platform-dependencies.md) and is not specific to these two components.

## License Events Processor and DL Processor Related Knowledge Base Documents

- [F17 Platform License Event Notifications](../features/feature-platform-license-event-notifications.md) — owning feature; contains the full business narrative, validation rules, and QA scenario list this document does not repeat.
- [F07 Cloud-to-Device Messaging](../features/feature-cloud-to-device-messaging.md) — owns the Azure outbound-message store and delivery/feedback pipeline that the Azure delivery path hands off to.
- [F12 Device State Management](../features/feature-device-state-management.md) — owns the reserved-shadow mechanism and write restriction used by the AWS delivery path.
- [F02 Device Activation and Lifecycle](../features/feature-device-activation-lifecycle.md) — supplies the device record (including region) both components look up by holder identifier.
- [Services and Components Catalog](../foundation/services-and-components.md) — one-line catalog entry for both components among all IoT background services.
- [Platform Dependencies](../foundation/platform-dependencies.md) — Trimble Event Service dependency details shared by this and other event-driven services.
- [Data Model and Persistence](../foundation/data-model-and-persistence.md) — details of the shared device/core-resource store both components read from.
