---
id: service-bootstrap-migration-livesync
title: Trimble IoT Bootstrap Migration (LiveSync) Service Integration Contract
category: service
domain: iot
services:
  - Bootstrap Migration
status: draft
last_updated: 2026-12-28
tags:
  - aws
  - bootstrap
  - sqs
  - fifo
  - lambda
  - iam
  - migration
  - dead-letter-queue
---

# Trimble IoT Bootstrap Migration (LiveSync) Service Integration Contract

## Bootstrap Migration (LiveSync) Service Overview and Ownership

Bootstrap Migration (LiveSync) is an AWS Lambda function that lives in the `iot-bg-services` repository, under the Bootstrap Migration project's LiveSync component. It has no public HTTP surface and is triggered only by messages on a FIFO Amazon SQS queue; its own dead-letter queue is named `iot-bootstrap-dlq.fifo`.

This service belongs to one published owning feature: [Trimble IoT and IAM Bootstrap Provisioning and Certificate Rotation (F05)](../features/feature-bootstrap-certificate-rotation.md), which lists "Live-sync configurations to IAM (Asynchronous; Bootstrap Migration)" as one of the IoT Bootstrap (v1) functional capabilities. The backlog also associates this service with a broader data-migration feature referred to as "F30 Migration." **F30 has no published Knowledge Base feature document at this time**; this document links only to the published F05 feature and does not assume or invent F30 content.

In plain functional terms, Bootstrap Migration (LiveSync) keeps a device's IAM-held public key and certificate rotation state in sync with the IoT Bootstrap Configuration Store (the store behind the Bootstrap Configuration API and Bootstrap Certificate API described in F05). Whenever an eligible device's bootstrap configuration record is created or updated in that store — for example, a new configuration being submitted, a certificate rotation succeeding or failing, or a rotation lock being applied or cleared — this service asynchronously propagates the relevant public key and certificate rotation fields into the device's corresponding record in Trimble IAM, so that IAM-origin consumers of that device identity see consistent public key and rotation-state data without requiring every IoT Bootstrap write path to call IAM synchronously itself.

## Bootstrap Migration (LiveSync) Trigger Contract

- **Trigger source:** A FIFO Amazon SQS queue. Repository-visible naming evidence (the local sandbox initialization script and the project's own saved sanity test event) consistently uses the name `iot-bootstrap-queue.fifo` for this inbound queue; `[Requires Clarification: confirmed production queue name/account/region, since the only sources found are a local-sandbox queue-creation script and a sanity-harness test fixture, not a production infrastructure definition]`. The paired dead-letter queue is configured by name in this service's own settings as `iot-bootstrap-dlq.fifo`.
- **Delivery model:** The Lambda handler receives a batch of SQS records per invocation (standard Lambda SQS event-source push, not a long-polling worker) and processes every record in the batch sequentially. The handler does **not** report partial-batch-item failures back to the SQS trigger (its function signature does not return a partial-batch-failure response), so the trigger's native all-or-nothing batch redelivery applies whenever an unhandled exception escapes the per-record processing loop. Within the processing loop itself, most record-level failures are caught and instead routed explicitly to the dead-letter queue (see Failure, Retry, and Dead-Letter Behavior) rather than left to the trigger's redelivery mechanism.
- **Ordering guarantees:** The inbound queue is FIFO, and each message carries a message-group identifier and a deduplication identifier as SQS message attributes. This service reads and logs the inbound message-group identifier per message and reuses both the inbound message-group identifier and deduplication identifier when it republishes a failed message to the dead-letter queue, preserving whatever per-message grouping the upstream producer established. `[Requires Clarification: the grouping key convention the upstream producer assigns to inbound messages (for example, whether it is per-device), since the publishing logic was not found in either of the two repositories inspected for this document — see Upstream Dependencies]`
- **Batch size, visibility timeout, and maximum receive count before dead-letter routing:** `[Requires Clarification: none of these event-source-mapping settings for the inbound FIFO queue were found defined in this service's own repository; production queue configuration is managed by infrastructure-as-code outside the inspected repositories]`
- **Expected payload shape:** Each SQS message body is a single, individually serialized DynamoDB Stream change record (not a batch or list of records) describing one insert or modify event on a bootstrap configuration entry. The fields that matter functionally, once the record's "new image" is read, are: the device/configuration identifier; the device group identifier; manufacturer, model, and serial number (and the combined manufacturer-model-serial lookup key); the device's connection context; the stored public key; the device/rotation lock status (Active, SuccessRotationLock, or FailureRotationLock); and nested certificate rotation metadata — a certificate identifier, a certificate fingerprint, the last-rotated timestamp, the current rotation-window expiry timestamp, and the running success and failure rotation counts.

## Bootstrap Migration (LiveSync) Upstream Dependencies

- **What produces the trigger:** Functionally, the trigger chain begins with writes to the IoT Bootstrap Configuration Store — the same store the Bootstrap Configuration API and Bootstrap Certificate API operate on per [F05](../features/feature-bootstrap-certificate-rotation.md). Creating or re-submitting a bootstrap configuration, rotating a certificate (success or failure), and automatic or manual unlock of a rotation lock all modify a configuration record and are therefore candidate sources for the insert/modify events this service consumes. The mechanism that converts those underlying change-data-capture events into FIFO SQS messages on the inbound queue (for example, a DynamoDB-Stream-to-SQS bridge) is **not implemented in this service's own codebase**, and no producer for it was found verified in either the `iot-bg-services` or `iot` repositories inspected for this document. `[Requires Clarification: the exact service or pipeline that publishes bootstrap-configuration change events onto the inbound FIFO queue, and the conditions under which it does or does not publish]`
- **Preconditions that must hold for the trigger to arrive at all:** A bootstrap configuration record must already exist (for a modify event) or have just been created (for an insert event) in the Bootstrap Configuration Store, and the still-unverified upstream publishing mechanism described above must be operating correctly. If that upstream mechanism is down or misconfigured, bootstrap configuration changes can occur with no corresponding message ever reaching this service, and IAM would silently drift out of sync with no record of the gap visible to this service.
- **Events that are read but deliberately not acted on:** Delete/remove events are not migrated. The handler explicitly checks the inbound change-record's event type and only proceeds with migration processing for insert and modify events; any other event type (including removal of a bootstrap configuration) is logged and skipped with no IAM call and no dead-letter routing.

## Bootstrap Migration (LiveSync) Processing Steps

For each FIFO SQS record received in a batch, the service performs the following steps on a successful run:

1. Logs the message identifier and the inbound FIFO message-group identifier for traceability.
2. Deserializes the message body as a single DynamoDB Stream change record. If deserialization fails outright, the message is routed to the dead-letter queue (see Failure, Retry, and Dead-Letter Behavior) and processing moves to the next message in the batch.
3. Inspects the change record's event type. Only insert and modify events proceed to the next step; any other event type (notably removal of a bootstrap configuration) is skipped with no further action.
4. Reads the "new image" of the change record and maps it to a functional device-configuration representation (hardware identity, public key, device/rotation lock status, and certificate rotation metadata).
5. **Model eligibility check:** Compares the device's model (case-insensitive, trimmed) against a configured allow-list of models approved for migration. A device whose model is not on the allow-list is skipped — this is a normal, expected outcome, not a failure, and the message is neither retried nor dead-lettered.
6. **Public key presence check:** A device configuration with an empty or missing public key is likewise skipped as not eligible for migration, with no failure recorded.
7. For an eligible device, builds the IAM sync payload: the public key, and — only when the underlying record has a usable certificate identifier (either a stored certificate identifier, or one computed from the device identifier and a non-empty certificate fingerprint when no identifier is stored) — a certificate rotation metadata block containing that certificate identifier, the last-rotated timestamp, the rotation-window expiry timestamp, the device/rotation lock status (mapped to the corresponding IAM-facing status value, defaulting to the active status when the stored status is unrecognized), and the running success and failure rotation counts. If no usable certificate identifier can be determined, only the public key is sent and the certificate rotation metadata is omitted entirely from the payload.
8. Obtains a Trimble Identity (TID) access token to authenticate the IAM call, reusing a single cached token across all messages processed within the same Lambda invocation.
9. Calls an internal IAM device synchronization endpoint, scoped by device identifier, with the built payload, applying a configured number of in-process retries with a fixed wait between attempts for transient failures.
10. If the IAM call does not ultimately succeed after retries are exhausted, the message is added to this invocation's list of failed messages for dead-letter routing.
11. After every record in the batch has been processed, if any messages were marked as failed, publishes them together in a single batch send to the dead-letter queue, carrying forward each original message's FIFO message-group identifier and deduplication identifier.

No cloud-provider, region, or feature-flag branching logic was found in this service; it performs one internal API call per eligible device to a single configured IAM endpoint for the environment in which the Lambda is deployed, regardless of the device's own group or region.

## Bootstrap Migration (LiveSync) Downstream Outputs and Side Effects

- **System of record updated:** The device's record in Trimble IAM, via an internal IAM device synchronization endpoint. This service only **updates** fields on an existing IAM device record; nothing in its processing creates a new IAM device. Within this migration workflow, this service is the component responsible for propagating the following fields from the Bootstrap Configuration Store into IAM: the device's public key, and — when present — the certificate identifier, last-rotated timestamp, rotation-window expiry timestamp, rotation/lock status, and success and failure rotation counts.
- **No new IoT or Bootstrap Configuration Store writes:** This service does not write back to the Bootstrap Configuration Store itself (it only reads the inbound change record) and does not call the IoT Control Plane API, Bootstrap Configuration API, or Bootstrap Certificate API.
- **Messages or events emitted:** The only outbound message this service produces is a batch publish of failed records to its dead-letter queue, `iot-bootstrap-dlq.fifo`, carrying the original message content plus the original FIFO message-group and deduplication identifiers. No other downstream notification, event, or queue message is emitted.

## Bootstrap Migration (LiveSync) Failure, Retry, and Dead-Letter Behavior

- **Transient IAM call failures:** The IAM synchronization call is wrapped in an in-process retry policy (a configured maximum retry count with a fixed wait between attempts); each retry attempt is logged with the device identifier and the triggering error. If every retry attempt is exhausted without success, the failure is caught (not rethrown) and the originating message is added to the batch of messages destined for the dead-letter queue — it does **not** cause the Lambda invocation to fail.
- **Deserialization and unexpected per-message errors:** A message body that cannot be deserialized into a change record, or any other unexpected exception while processing an individual message, is caught per-message and likewise routed to the dead-letter queue rather than causing the whole invocation to fail.
- **Dead-letter queue (`iot-bootstrap-dlq.fifo`):** A QA engineer should expect to find, on this queue, the original message body for any device whose IAM synchronization ultimately failed after retries, or whose message body could not be deserialized, together with the original FIFO message-group and deduplication identifiers. A present record in this queue is a direct signal that a specific device's bootstrap configuration change did **not** get propagated into IAM.
- **If the dead-letter publish itself fails:** The batch send to the dead-letter queue is allowed to throw rather than being silently swallowed. This is an intentional fail-open design: the Lambda invocation itself then fails, which causes the inbound FIFO queue's own at-least-once redelivery to apply to the original batch of records, so that a dead-letter-queue outage does not silently drop failed-migration messages.
- **Poison-message / partial-batch behavior:** Because this service does not report partial-batch-item failures back to the SQS trigger, if an unhandled exception escapes the per-message catch blocks (for example, during the final dead-letter publish call described above), the entire inbound batch for that invocation — including any records whose IAM synchronization had already completed successfully earlier in the same invocation — is subject to the trigger's standard redelivery behavior. See Idempotency and Ordering for the safety implications of that redelivery.
- **Self-healing or suppression logic:** None was found. There is no reconciliation job and no suppression of false-positive dead-letter entries in this service.

## Bootstrap Migration (LiveSync) Idempotency and Ordering

- **Reprocessing safety:** Reprocessing the same change record is expected to be safe in the common case. The IAM synchronization call is an unconditional overwrite of the public key and (when present) the certificate rotation metadata fields for a given device identifier — it does not increment counters relative to IAM's prior stored value and does not create a new resource, so repeating the same call with the same payload is expected to converge to the same IAM state. `[Requires Clarification: whether the internal IAM synchronization endpoint itself enforces any version or timestamp check that could reject or silently ignore a reprocessed (stale) payload]`
- **Stale-data risk from out-of-order redelivery:** Because the sync call is a blind overwrite rather than a conditional update, reprocessing an **older** change record for a device after IAM has already received a **newer** change record for that same device (for example, due to redelivery following a batch-level failure elsewhere in the same invocation) could overwrite the device's current IAM-held rotation metadata with stale values, since no comparison against the device's already-applied rotation state is performed before the call. `[Requires Clarification: whether any compensating check exists, inside or outside this service, to detect and discard a stale reprocessed payload]`
- **Why message order matters:** Message order matters for correctness specifically because a device can appear in more than one change record over time (for example, a configuration create followed later by a rotation success or failure), and because this service applies each record's fields as a full overwrite rather than a merge. If a device's own records are delivered out of order, the device's IAM-held state can end up reflecting an earlier configuration state rather than the latest one.
- **What enforces (or risks) ordering:** SQS FIFO ordering guarantees apply only within a single message-group identifier. This service does not itself assign that identifier on the inbound path — it only reads and forwards the value the upstream producer already set. Because the producer that publishes to the inbound FIFO queue was not found verified in either repository inspected for this document (see Upstream Dependencies), this document cannot confirm whether that producer groups a given device's own change records under a single, consistent message-group identifier (which would preserve per-device ordering) or under some other key (which would not). `[Requires Clarification: the upstream producer's message-group identifier convention for the inbound FIFO queue]`
- **Ordering on the dead-letter path:** This service's own dead-letter publish reuses the inbound message's original message-group and deduplication identifiers, so whatever per-message grouping existed on the inbound queue is preserved for messages that are redirected to the dead-letter queue.

## Bootstrap Migration (LiveSync) State Owned and Observable

- **Fields this service is the sole in-code writer of, within this migration workflow:** On the device's IAM record, the public key and the certificate rotation metadata block (certificate identifier, last-rotated timestamp, rotation-window expiry timestamp, rotation/lock status, and success and failure rotation counts) when sourced from the Bootstrap Configuration Store via this synchronization path. This service does not write any field back onto the Bootstrap Configuration Store record itself.
- **How a QA engineer can verify success or failure without source access:**
  - For an eligible device (model on the migration allow-list, non-empty public key), compare the device's bootstrap configuration record (public key, rotation/lock status, certificate identifier, rotation counts) against the corresponding IAM device record after an insert or modify event; the two should match once migration has completed.
  - Check the depth and contents of the `iot-bootstrap-dlq.fifo` dead-letter queue when an eligible device's IAM state does not reflect an expected bootstrap configuration change; a message present there (with the original, undeserialized body) indicates the synchronization failed after retries or could not be deserialized.
  - A device whose model is not on the configured migration allow-list, or whose bootstrap configuration record has no public key, is expected to show **no** corresponding IAM synchronization activity at all — this is normal skip behavior, not a failure, and such a device will not appear in the dead-letter queue either.
  - There is no separate status or audit field written back onto the Bootstrap Configuration Store record by this service, so the only externally observable signals are the IAM device record's own state and the dead-letter queue.

## Bootstrap Migration (LiveSync) Multi-Region, Multi-Group, and DR Behavior

Not applicable in any code-level sense: no branching on device group identifier, device region, multi-group membership, or a Core/Message-Flow disaster-recovery mode was found in this service. It performs a single internal API call to one IAM endpoint configured for the Lambda's own deployment environment, independent of which device group or region a given device configuration belongs to. Any regional behavior is therefore a property of how many regional copies of this Lambda and its queues are deployed, not of in-code logic. `[Requires Clarification: whether a bootstrap configuration record's associated device group region is expected to be cross-checked against the region of the IAM endpoint this service's deployment is configured to call]`

## Related Knowledge Base Documents

- [Trimble IoT and IAM Bootstrap Provisioning and Certificate Rotation (F05)](../features/feature-bootstrap-certificate-rotation.md)
- The backlog also associates this service with a broader "F30 Migration" feature; **no F30 feature document is published in this Knowledge Base yet** (see [Feature Knowledge Index](../features/README.md) for the current list of published features), so no link to it is included here.
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [Background Service Knowledge Index](./README.md)
