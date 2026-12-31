---
id: service-scheduled-device-transfer-processor
title: Trimble IAM Scheduled Device Transfer Processor
category: service
domain: provisioning
services:
  - Scheduled Device Transfer Processor
status: draft
last_updated: 2026-12-30
tags:
  - device-transfer
  - scheduled-transfer
  - sqs
  - eventbridge-scheduler
  - aws-lambda
  - iam
  - devices-blu
---

# Trimble IAM Scheduled Device Transfer Processor

## Service Overview and Ownership

The Scheduled Device Transfer Processor is an **AWS Lambda** (`device_transfer_handler.lambda_handler`, deployed as `iam-devices-scheduled-transfer-{env}-{region}`) in the `iam/devices` repository, under `src/bg_services/device_transfer_processor/`. It is the asynchronous completion half of a **scheduled** device-account transfer: it consumes the single SQS message that AWS EventBridge Scheduler delivers when a transfer's `startDate` arrives, and commits the final relation-status transition.

This service belongs to one owning feature: [Device Account Transfer](../features/feature-device-account-transfer.md). It has no independent API surface and performs no action unless a scheduled transfer was first registered through that feature's `POST /devices/{deviceId}/transfer` endpoint.

In plain terms: when someone schedules a device ownership transfer for a future date, this Lambda is the thing that actually flips the ownership records on that date, with retry and failure bookkeeping if something goes wrong at fire time.

## Trigger Contract

- **Trigger source:** `ScheduledDeviceTransferSourceQueue`, an SQS standard queue named `iam-devices-scheduled-transfer-{Environment}-{Region}`. The **only** producer of messages onto this queue is AWS EventBridge Scheduler, via a one-time schedule created by the Device Account Transfer feature at transfer-scheduling time (schedule name = the device ID; `ActionAfterCompletion: DELETE` — the schedule self-deletes once it fires).
- **Delivery model:** SQS event source mapping with `BatchSize: 1` (one message per Lambda invocation) and `FunctionResponseTypes: [ReportBatchItemFailures]` (partial-batch failure reporting is wired up at the infrastructure level, even though batch size is 1 in practice). `ScalingConfig.MaximumConcurrency: 10`; the function itself has `ReservedConcurrentExecutions: 10`.
- **Queue configuration:** `VisibilityTimeout: 120` seconds; `RedrivePolicy.maxReceiveCount: 3` to a dedicated DLQ (`ScheduledDeviceTransferDLQ`, `iam-devices-scheduled-transfer-dlq-{Environment}-{Region}`); both the source queue and DLQ have `MessageRetentionPeriod` configurable via `SqsMessageRetentionPeriod` (default 1,209,600 seconds / 14 days) and SQS-managed SSE enabled.
- **Expected payload shape:** EventBridge delivers a JSON body with `deviceId`, `sourceAccountId`, `targetAccountId`, and `startDate` (UTC ISO 8601 with second precision, `YYYY-MM-DDTHH:MM:SSZ`). All four fields are required; a malformed or incomplete body is treated as a non-retryable validation failure.

## Upstream Dependencies

- **Produced by:** the Device Account Transfer feature's scheduled-transfer path (`POST /devices/{deviceId}/transfer` with a future `startDate`), which registers the EventBridge one-time schedule **before** writing the `SCHEDULED` DynamoDB relations.
- **Precondition for the trigger to arrive:** the schedule must have been successfully registered (if EventBridge schedule creation failed, the API call itself fails and nothing is ever enqueued). The schedule fires exactly once at `startDate`, then AWS deletes it.
- **Precondition for the trigger to be processable:** both a source (`COMMITTED`) and target (`SCHEDULED`) device-account relation must still exist in DynamoDB with matching state at the time the message is processed (see Processing Steps).

## Processing Steps

1. Parse the SQS record body as JSON; verify `deviceId`, `sourceAccountId`, `targetAccountId`, and `startDate` are all present, and that `startDate` matches the UTC ISO 8601 second-precision pattern. Any failure here is raised as a non-retryable validation error.
2. Fetch the device record and reject (see Failure path below) if its `status` is `BLOCKED`.
3. Fetch the source and target device-account relations with a strongly consistent read. Both must exist, or processing fails as a non-retryable validation error.
4. Verify the source relation's status is `COMMITTED` and the target relation's status is `SCHEDULED`; otherwise fail as a non-retryable validation error (the transfer may have already been canceled or completed by a concurrent path).
5. Verify the target relation's **latest `SCHEDULED` history entry** has a `scheduledDate` matching the event's `startDate` (same instant, not just same string) — this guards against a stale/duplicate EventBridge delivery acting on a transfer that was canceled and later rescheduled.
6. Build the source-account `TRANSFERRED` transition (same shared logic the synchronous transfer API uses), including the chain-transfer deferred-history merge when the previous owner is the current target (A→B→A case).
7. Build the target-account `COMMITTED` transition with a new history entry, clearing any stale `latest=true` flag left over from a prior `TRANSFERRED` entry.
8. Execute both relation updates as a single DynamoDB transactional write (`TransactWriteItems`), guarded by the same duplicate-item check used by the synchronous transfer API.

## Downstream Outputs and Side Effects

- Writes the final **source** relation (`TRANSFERRED`, closing the prior `COMMITTED` history entry) and **target** relation (`COMMITTED`, new history entry) — the same two DynamoDB relation items the synchronous [Device Account Transfer](../features/feature-device-account-transfer.md) feature's immediate-transfer path writes.
- On an unrecoverable failure (see below), writes both relations to `FAILED` status instead, each with a `FAILED` history entry; the source relation's status is otherwise left unchanged (it does not revert to `COMMITTED` unprompted — it stays whatever it already was, since only its history gets the `FAILED` marker).
- Emits no downstream event/queue/notification of its own; completion is observable only by reading the device-account relation state.

## Failure, Retry, and Dead-Letter Behavior

- **In-handler retry:** on a `TransactionCanceledException` (DynamoDB transactional conflict) or any other unexpected exception during `process_transfer`, the handler retries up to `SCHEDULED_DEVICE_TRANSFER_MAX_ATTEMPTS` (default `3`) times in-process, sleeping `SCHEDULED_DEVICE_TRANSFER_RETRY_BACKOFF × attempt` seconds (default backoff `1`, i.e. 1s, 2s, 3s) between attempts, before giving up and surfacing the message as a batch failure.
- **Non-retryable validation failures** (`InvalidScheduledTransferEvent` — malformed payload, missing relations, wrong relation statuses, or a scheduled-date/history mismatch) are **not** retried in-handler; they go straight to the batch-failure path.
- **SQS-level retry:** a message reported as a batch item failure becomes visible again after the 120-second visibility timeout and SQS redelivers it, up to `maxReceiveCount: 3` total deliveries, before SQS moves it to the DLQ.
- **Marking the transfer `FAILED`:** the handler only writes `FAILED` to both relations when the **SQS receive count has reached `SQS_MAX_RECEIVE_COUNT`** (`3`, matching the queue's `maxReceiveCount`) — i.e. on what the processor believes is the final delivery attempt before DLQ. If building/writing that `FAILED` transition itself throws, the exception is swallowed and logged; the original processing error (not the `FAILED`-marking error) is what's reported as the batch failure, so SQS still redrives the message and a later attempt can retry marking it `FAILED`.
- **Device blocked at fire time:** this is handled as an immediate, deliberate `FAILED` outcome (not a retryable error) — the handler marks both relations `FAILED` on the first attempt rather than retrying, since blocking a device is not a transient condition.
- **Dead-letter destination:** `ScheduledDeviceTransferDLQ` (`iam-devices-scheduled-transfer-dlq-{Environment}-{Region}`). A QA engineer should expect a message here only after 3 total SQS deliveries have failed to complete processing; by that point the relation pair should normally already be `FAILED` (unless the `FAILED`-marking write itself also failed every time).
- **Poison-message / partial-batch behavior:** `BatchSize: 1` means each message is its own batch; `ReportBatchItemFailures` still applies but in practice there is no "partial" batch to speak of — a message either fully succeeds or is reported as the single failed item.

## Idempotency and Ordering

- **Reprocessing the same message is safe but not a no-op on retry of an already-failed attempt:** once the source/target relations have successfully transitioned to `TRANSFERRED`/`COMMITTED`, a redelivery of the same message fails the status-precondition check (source is no longer `COMMITTED`, target is no longer `SCHEDULED`) and is treated as a non-retryable validation failure rather than silently re-applying the transfer — this is a safe, idempotent-by-construction guard rather than a dedicated idempotency key.
- **Ordering matters only within a single device's transfer lifecycle**, not across devices. Each schedule is named after its device ID, and EventBridge/SQS delivery for a given device's single scheduled transfer is inherently a single event — there is no concurrent-event ordering concern for a single scheduled transfer, only the possibility of **stale** delivery (guarded by the scheduled-date-match check in step 5 of Processing Steps).

## State Owned and Observable

- This processor is the **sole writer** of a `SCHEDULED`→`COMMITTED`/`TRANSFERRED` transition and of the `FAILED` transition for a scheduled transfer; the synchronous transfer API never completes a `SCHEDULED` relation itself (only cancels it).
- A QA engineer can verify outcome by reading the device-account relation items directly (or via `GET /devices/{deviceId}/transfer` while still in flight, and `GET /devices/{deviceId}?include=full` for `accounts.current`/`accounts.previous` once settled): `SCHEDULED` → in flight; `COMMITTED`/`TRANSFERRED` on both legs → succeeded; `FAILED` on both legs → device was blocked or retries were exhausted; still `SCHEDULED` past its `startDate` with messages visible in the DLQ → stuck, needs investigation.
- Queue depth on `ScheduledDeviceTransferSourceQueue` and message count on `ScheduledDeviceTransferDLQ` are the infrastructure-level signals of backlog or systemic failure.

## Multi-Region, Multi-Group, and DR Behavior

Not applicable in the sense of IoT device groups or Azure/AWS multi-cloud — this is an IAM-only, AWS-only background process. `[Requires Clarification: whether this processor and its EventBridge schedule group are deployed per data region, and how a scheduled transfer behaves during Core/Message-Flow disaster recovery]`

## Related Knowledge Base Documents

- [Device Account Transfer](../features/feature-device-account-transfer.md) — owning feature; full transfer business rules, states, and API contract.
- [IAM Device Lifecycle Management](../features/feature-iam-device-lifecycle-management.md) — device block/unblock gating this processor's outcome.
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [Background Service Knowledge Index](./README.md)
