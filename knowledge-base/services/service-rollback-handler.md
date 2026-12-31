---
id: service-rollback-handler
title: Trimble IoT Rollback Handler Integration Contract
category: service
domain: iot
services:
 - Rollback Handler
status: draft
last_updated: 2026-12-30
tags:
 - rollback
 - compensation
 - saga
 - dead-letter
 - sqs
 - aws-lambda
 - orchestration
---

# Trimble IoT Rollback Handler Integration Contract

## Rollback Handler Service Overview and Ownership

The Rollback Handler is an AWS Lambda function triggered by the Amazon SQS rollback queue (sample deployment configuration names it `iot-rollbackQueue`). Unlike every other background service covered in this batch, the Rollback Handler lives in the `iot` repository alongside the IoT Control Plane API itself, not in the separate `iot-bg-services` repository. Its companion application-level dead-letter destination is configured as a separate rollback dead-letter queue (sample configuration names it `iot-rollbackDLQ`).

The Rollback Handler belongs to a single owning feature: [Provisioning Orchestration and Rollback Compensation (F19)](../features/feature-provisioning-orchestration-rollback.md). That feature document is the canonical source for the business narrative — how a multi-step provisioning pipeline is built, how compensating actions are chosen per step, and how a failure triggers dispatch to the rollback queue. This document covers only the Rollback Handler's own integration contract: what triggers it, how it processes a message, and what a QA engineer should expect to observe on success, partial failure, and dead-letter routing.

In plain terms, the Rollback Handler is the compensation worker: when a multi-step cloud provisioning write fails partway through, it is the component that actually reverses (or no-ops) the steps that already completed, cleans up the originating message, and escalates anything it could not finish to a dead-letter queue for manual operator attention.

## Rollback Handler Trigger Contract

- **Trigger source:** an Amazon SQS standard (non-FIFO) queue dedicated to rollback compensation work — the rollback queue. The queue name/URL is environment configuration rather than a fixed constant.
- **Delivery model:** the Lambda's SQS event source delivers one or more queue messages per invocation (batch delivery). The handler does **not** return a partial-batch-failure response for its SQS event source mapping, so an unhandled error while processing any single record in the batch fails the entire invocation rather than reporting only the offending record as failed.
- **Ordering guarantees:** because the rollback queue is a standard (non-FIFO) queue, there is no delivery-order guarantee **between** different rollback messages (i.e., between compensation work for different originating requests). The order of compensation actions **within** a single message is fixed by the producer and is preserved and executed sequentially by the handler, in the order the message lists them.
- **Delivery delay:** a rollback message can arrive with a built-in delivery delay applied by the producer (corresponding to the longest configured wait among the compensation actions it carries). The Rollback Handler has no logic of its own to defer execution — any delay is already enforced by the queue before the message becomes visible to the handler.
- **Payload shape (functional):** each message body represents one originating provisioning request and contains a correlation identifier for that request plus an ordered list of outstanding compensation actions. Each compensation action in the list identifies which compensating action type it is and carries the entity data that action needs (for example, an identifier of the resource or record to reverse, or a previous value to restore).

## Rollback Handler Upstream Dependencies

- **Producer:** the IoT Control Plane API's generic provisioning pipeline, as described in [Provisioning Orchestration and Rollback Compensation (F19)](../features/feature-provisioning-orchestration-rollback.md). The API builds and dispatches a rollback message only when a using feature's create, update, or delete pipeline fails after at least one step has already completed.
- **Precondition for a trigger to arrive at all:** at least one pipeline step must have completed successfully before the failure. If the very first step in a pipeline fails, no rollback message is produced and the Rollback Handler is never invoked for that request.
- **Bypass condition:** while the Control Plane API is processing a replicated write originating from the paired Disaster Recovery region, compensation dispatch is skipped entirely regardless of outcome, so the Rollback Handler never receives a message for that class of request. See [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).

## Rollback Handler Processing Steps

1. The handler receives one invocation containing one or more SQS records (a batch).
2. For each record, it deserializes the message body into the originating request's correlation identifier and its ordered list of outstanding compensation actions.
3. For each compensation action in that list, in the order given (already the reverse of the order the original forward steps completed in):
   a. It resolves which compensating action implementation matches the action's declared type.
   b. It attempts to execute that compensating action against the target store or cloud resource.
4. If an attempt fails, the handler retries the same action a bounded number of times with a fixed wait between attempts before treating it as failed (see Failure, Retry, and Dead-Letter Behavior below).
5. If an action ultimately succeeds (on the first attempt or after retrying), it is marked resolved and processing continues to the next action in that record's list.
6. If an action exhausts its retry budget, processing of that record's **remaining** actions stops immediately; any actions after the failed one in that record are left unresolved and are not attempted.
7. Regardless of whether every action in a record resolved successfully, the handler deletes that record's original message from the rollback queue once it finishes processing that record.
8. After every record in the batch has been processed this way, the handler collects every record that still had unresolved actions and sends them as a single batch to the rollback dead-letter queue.
9. **Branching by compensation action type:** the set of recognized compensating action types spans AWS-side resource reversals (certificate registration/update/delete, thing registration/delete, thing-principal attach/detach, thing-group membership and lifecycle, IoT policy creation/versioning/attachment/default-setting/deletion, topic rule creation/update/deletion, Lambda invoke-permission grants, delivery stream creation/update/deletion, SQS resource creation/deletion), Azure-side resource reversals (IoT Hub create/update, Event Hub create/update/delete, device create/update/delete), and control-plane persistence reversals (saving or deleting a resource record or a relation edge). A compensation action whose declared type the handler does not recognize is executed as a no-op rather than treated as an error — this is the mechanism behind the "intentionally empty compensation" gaps documented in [Provisioning Orchestration and Rollback Compensation (F19)](../features/feature-provisioning-orchestration-rollback.md).

## Rollback Handler Downstream Outputs and Side Effects

- **Stores reversed, not owned:** the Rollback Handler does not own a dedicated data store of its own. Its persistence-reversal compensation actions write to the same resource-record and relation-edge stores that the owning using feature's forward steps wrote to, restoring them toward their pre-failure state (for example, deleting a resource record that was saved by a forward step, or re-saving a record/relation edge that a forward step had deleted).
- **Cloud resources reversed:** its AWS- and Azure-side compensation actions call the same category of cloud APIs (AWS IoT Core, Azure IoT Hub, Azure Event Hubs, and related AWS resources) that the forward steps used, to undo or re-apply the specific change the forward step made.
- **Messages emitted:** a single batch message sent to the rollback dead-letter queue, once per invocation, containing one entry per originating request that still had unresolved compensation actions after processing. No other queue, stream, or notification is emitted by this handler.

## Rollback Handler Failure, Retry, and Dead-Letter Behavior

- **Per-action transient retry:** each compensation action is retried a bounded number of times with a fixed wait interval between attempts before the handler gives up on that action. The exact retry count and wait interval are environment-specific deployment configuration; the sample configuration inspected uses a small retry count and a short fixed wait, but `[Requires Clarification: confirm the production retry-count and wait-interval values for the Rollback Handler, since these are environment-configurable and were only verified in a lower, non-production configuration]`.
- **Fail-fast within a message:** once one compensation action in a message exhausts its retries, the handler stops attempting the remaining actions in that same message. Those remaining actions are treated as unresolved, not as separately retried failures.
- **Primary queue cleanup is unconditional per processed record:** the original rollback-queue message for a record is deleted once the handler finishes processing that record, whether every action in it succeeded, some succeeded and some did not, or none did. The rollback queue is not used to hold a message for a later retry pass by this handler.
- **Dead-letter destination and content:** any record that still has unresolved compensation actions is added to a batch sent to the rollback dead-letter queue. A QA engineer should expect a dead-lettered entry to contain the originating request's correlation identifier and only the compensation actions that could not be completed, along with their declared action type and entity data — not the actions that already resolved.
- **No confirmed automated dead-letter consumer:** no automated process that drains, retries, or replays the rollback dead-letter queue was identified. Growth in dead-letter queue depth is expected to require manual operator investigation and remediation (fix the root cause, then re-drive the entry back onto the rollback queue, or archive it if it is a genuinely unfixable poison entry).
- **Poison-message / malformed-payload behavior is different from per-action failure:** if a message body cannot be deserialized at all (for example, due to a producer/consumer contract mismatch), that failure is not caught per-record — it propagates and fails the entire Lambda invocation for that batch. Because the handler does not report partial-batch failures to its SQS event source, this means the **whole batch**, including any unrelated, well-formed messages delivered in the same invocation, becomes eligible for redelivery under the rollback queue's own infrastructure-level visibility-timeout and redrive configuration, rather than only the single malformed message being isolated. `[Requires Clarification: confirm the rollback queue's infrastructure-level maximum-receive-count and redrive-policy target, since these live in external infrastructure configuration outside this repository and determine how a poison message eventually reaches an infrastructure-level dead-letter destination versus how this handler's own application-level rollback dead-letter queue is reached.]`
- **Configuration-path alignment risk:** the rollback queue and rollback dead-letter queue identifiers consumed by the API side (when dispatching) and by the Rollback Handler side (when processing) have been observed to be sourced from configuration in more than one place across the two deployables. A QA engineer investigating a case where rollback messages never reach the Rollback Handler, or where the handler cannot find its configured dead-letter destination, should check for drift between these configuration paths across environments.

## Rollback Handler Idempotency and Ordering

- **Reprocessing safety varies by compensation action type:** many compensation actions target a specific, already-identified resource or record (for example, deleting a specific certificate, thing, or record by identifier), which makes reprocessing the same action safe — deleting something already deleted, or re-saving the same values, does not change the outcome. Some compensation actions instead work by reapplying a previously captured value to a cloud resource; if that underlying resource has changed again since the value was captured, reapplying it on a retry or a redrive can conflict with the resource's current state. This risk is inherited from the producer side and is described in more detail in [Provisioning Orchestration and Rollback Compensation (F19)](../features/feature-provisioning-orchestration-rollback.md).
- **Duplicate message delivery:** because the rollback queue is a standard at-least-once queue, the same rollback message can in principle be delivered more than once. Safety under duplicate delivery follows the same per-action-type reasoning above rather than a uniform, handler-wide idempotency guarantee.
- **Ordering matters within a message, not across messages:** the sequence of compensation actions inside one message is significant — it is the reverse of the order the original forward steps completed in, and the handler executes it strictly in that order. Ordering between different messages (different originating requests) does not matter, because each message is self-contained to its own originating request and does not depend on any other request's compensation outcome.

## Rollback Handler State Owned and Observable

- The Rollback Handler does not introduce or own any new persisted entity or status field. The fields it is authoritative for are the same resource-record and relation-edge fields that the owning using feature's own document already describes — this handler is simply the component responsible for restoring them toward their pre-failure values when a compensation action resolves successfully.
- There is no "rollback status" field on a resource's own record. A QA engineer verifying Rollback Handler behavior without source access should instead check:
  - The affected resource record and relation edge directly (in the owning feature's store) to confirm whether the expected compensating change (a delete, a restore, or a re-save) actually took place.
  - The rollback queue depth, to confirm messages are draining rather than accumulating.
  - The rollback dead-letter queue, to confirm whether a given originating request's unresolved compensation actions landed there, and what those unresolved actions are.

## Rollback Handler Multi-Region, Multi-Group, and DR Behavior

- **Region behavior:** the Rollback Handler is deployed independently per AWS region as a regional Lambda function, consuming that region's own rollback queue. Observed deployment targets include multiple primary AWS regions and at least two secondary/DR AWS regions, each receiving its own independently deployed copy of the function and its own build artifact. No cross-region failover or cross-region message routing logic was identified inside the handler itself; each regional deployment only ever processes compensation work for its own region's rollback queue.
- **Multi-group behavior:** not applicable. Compensation actions operate on individual resources and records identified in the message payload; there is no group-fan-out behavior in this handler.
- **DR / Replication Mode behavior:** when the Control Plane API is processing a replicated write from the paired DR region, it bypasses compensation dispatch entirely, so the Rollback Handler receives no rollback message for that class of request at all — there is no DR-specific branch inside the handler to test, only the absence of a triggering message. See [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md) for the DR write-blocking and Replication Mode behavior itself.

## Related Knowledge Base Documents

- [Provisioning Orchestration and Rollback Compensation (F19)](../features/feature-provisioning-orchestration-rollback.md)
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Platform Dependencies and Integration Boundaries](../foundation/platform-dependencies.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
