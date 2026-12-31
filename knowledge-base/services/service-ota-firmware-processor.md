---
id: service-ota-firmware-processor
title: Trimble IoT OTA Firmware Processor Service Integration Contract
category: service
domain: iot
services:
  - OTA Firmware Processor
status: draft
last_updated: 2026-12-28
tags:
  - aws
  - ota
  - firmware
  - sqs
  - lambda
  - dataocean
  - file-service
  - mqtt-stream
---

# Trimble IoT OTA Firmware Processor Service Integration Contract

## OTA Firmware Processor Service Overview and Ownership

The OTA Firmware Processor is an AWS Lambda function that runs in the `iot-bg-services` repository. It has no public HTTP surface and is triggered only by an Amazon SQS firmware-preparation queue fed by the IoT Control Plane API. `[Requires Clarification: production queue name; repository-visible names are a configuration key (a "firmware queue" setting resolved at deploy time) and an unrelated local-development-only queue name used purely for local sandbox testing]`

This service belongs to one owning feature: [Trimble IoT Firmware Management and OTA Updates (F06)](../features/feature-firmware-ota-updates.md). It is not currently shared by any other feature.

In plain functional terms, the OTA Firmware Processor is the asynchronous worker that turns a newly registered firmware record from `PENDING` into a usable (`SUCCESS`) or failed (`FAILED`) state. It downloads the signed firmware image the consuming application uploaded externally, stores a platform-owned copy in Amazon S3, optionally prepares an AWS IoT Stream for MQTT-based delivery to devices, copies the image into platform-managed long-lived storage (File Service or DataOcean), and writes the final outcome back to the firmware record that the IoT Control Plane API exposes to applications.

## OTA Firmware Processor Trigger Contract

- **Trigger source:** A single Amazon SQS queue. The queue is populated exclusively by the IoT Control Plane API's firmware registration workflow; nothing else is known to publish to it.
- **Delivery model:** The Lambda handler receives a batch of SQS records per invocation and processes every record in the batch sequentially, in the order AWS delivers them within that batch. The handler does not report partial-batch-item failures back to the SQS trigger; if any record in the batch raises an unhandled exception, the current implementation does not communicate which earlier records in the same batch already completed successfully, so the trigger's native all-or-nothing redelivery behavior for the batch applies. `[Requires Clarification: whether partial-batch-failure reporting is configured at the event-source-mapping level outside this repository]`
- **Ordering guarantees:** The queue is a standard (non-FIFO) SQS queue; no message-group ID or deduplication ID is set by the producer. Ordering across messages, and even within a batch, is not guaranteed, and the processor does not rely on message order for correctness (each message is scoped to one firmware record by its own identifier).
- **Polling vs. push:** Lambda's native SQS event-source polling triggers the function; this is a push-style invocation from the Lambda service's perspective, not a worker actively long-polling the queue.
- **Expected payload shape:** Each message body is the full firmware record as saved at registration time. The fields that matter functionally are: the firmware's unique identifier, its AWS region, either a File Service download URL or a DataOcean download URL (exactly one is expected to be populated), and the firmware version string. The group identifier is deliberately **not** read from the message; it is resolved independently (see Upstream Dependencies and Processing Steps).

## OTA Firmware Processor Upstream Dependencies

- **What produces the trigger:** The IoT Control Plane API's firmware registration endpoint. When an application registers firmware for a Device Group, the API validates the request, persists the firmware record in `PENDING` status and a firmware-to-group relation record, and only then sends one message describing that firmware record to the preparation queue.
- **Conditions under which the trigger does *not* fire:** If firmware registration validation fails (missing/invalid group, both or neither of the two source URLs supplied, version too long, firmware-per-group limit reached, or a rejected DataOcean URL while the DataOcean deprecation flag is on), the API rejects the request before the record is saved and before any message is queued. No preparation work is ever enqueued for a request that never reaches a saved `PENDING` record.
- **Preconditions that must hold for the trigger to arrive at all:** The firmware record and its firmware-to-group relation must already be durably saved before the message is sent. The queue send itself can still fail independently of those two writes; if it does, the firmware record remains `PENDING` with no in-flight message and no processor invocation will ever occur for it. See [Trimble IoT Firmware Management and OTA Updates (F06)](../features/feature-firmware-ota-updates.md) for the related "stuck PENDING" clarification.

## OTA Firmware Processor Processing Steps

For each SQS message received, the processor performs the following steps on a successful run:

1. Parses the firmware record from the message body.
2. Resolves the owning Device Group by querying the relations store for the firmware-to-group relation **at processing time**, rather than trusting any group identifier embedded in the message. If no such relation is found, this step throws and the message is not marked complete (see Failure, Retry, and Dead-Letter Behavior).
3. Determines the download source: a File Service URL takes precedence if present; otherwise a DataOcean URL is used. If only a DataOcean URL is present and the DataOcean-deprecation configuration flag is enabled, processing fails at this step.
4. Downloads the firmware image from the resolved source URL to local Lambda storage. A download whose reported size exceeds the configured maximum firmware size (1 GiB) is not written to disk and is treated as a failure.
5. Uploads the downloaded image to a platform-owned Amazon S3 bucket selected by the firmware's AWS region, under a key scoped to the group and firmware identifiers. Only on a successful upload does the processor record the resulting file size for the next step's size check.
6. If the uploaded file's size is at or below the configured MQTT firmware size threshold (16 MiB), creates an AWS IoT Stream over that S3 object, using a generated stream identifier scoped to the group. Firmware larger than the threshold skips stream creation and is implicitly restricted to HTTP-based job delivery later.
7. Copies the same image into platform-managed long-lived storage: a File Service folder when the original source was a File Service URL, or DataOcean otherwise (this branch fails outright if DataOcean is deprecated). This step obtains a short-lived platform service token before calling the storage platform.
8. Marks the firmware **SUCCESS** only if the S3 upload, the conditional stream creation, and the managed-storage copy all succeeded; otherwise marks it **FAILED**. The final status (and the metadata captured in the steps above) is written back to the firmware record regardless of which step failed, provided the group was resolved in step 2.

There is no cloud-provider or region branching logic beyond selecting the S3 bucket and AWS IoT endpoint that matches the firmware's own region; the feature is AWS-only end to end, so there is no Azure code path to branch to.

## OTA Firmware Processor Downstream Outputs and Side Effects

- **Store written:** The shared Core Resource Store (`iotcore`) firmware record, keyed by the firmware's unique identifier. The processor is the sole owner of the following fields on that record once registration hands the record off to it: the final status value (`SUCCESS` or `FAILED`), the S3 bucket name and object key, the uploaded file size, the AWS IoT Stream identifier (when a stream was created), and the managed-storage identifiers for whichever of DataOcean (file identifier and path) or File Service (file identifier and space identifier) was used.
- **Resources created:** An Amazon S3 object holding the platform copy of the firmware image; conditionally, an AWS IoT Stream referencing that S3 object; and a managed-storage copy of the image in File Service or DataOcean.
- **Messages or events emitted:** None. The processor does not publish any follow-up queue message, stream event, or notification. Consuming applications learn the outcome only by polling the Get Firmware endpoint on the IoT Control Plane API until the status leaves `PENDING`.

## OTA Firmware Processor Failure, Retry, and Dead-Letter Behavior

- **Failures that are swallowed and recorded as `FAILED` (no retry):** Download failures, S3 upload failures, AWS IoT Stream creation failures, and managed-storage copy failures (File Service or DataOcean, including the deprecation-flag rejection) are all caught inside the processing routine. In every one of these cases the firmware record is still saved with status `FAILED`, so the Lambda invocation for that message completes without throwing, and the message is treated as successfully processed by the queue (it is not redelivered).
- **Failures that propagate and *do* cause a retry:** If the firmware-to-group relation cannot be resolved (the relation is missing or the relations-store lookup fails), the exception is not caught before the status-write step, so no status update happens at all and the exception propagates out of the message handler. This causes the SQS-Lambda integration's standard at-least-once redelivery to apply: the message becomes visible again after its visibility timeout and is retried. The firmware record stays `PENDING` through each retry attempt.
- **Retry count, visibility timeout, batch size, and dead-letter queue destination:** `[Requires Clarification: no AWS infrastructure-as-code defining the queue's redrive policy, maximum receive count, visibility timeout, or batch size was found in either repository inspected; these are managed outside the application repositories]`
- **Self-healing or reconciliation logic:** None observed. There is no suppression of false-positive dead-letter entries and no scheduled reconciliation job for stuck messages.
- **Partial cleanup on failure:** When any step after the S3 upload fails, the processor deletes the S3 object it created in that run. If a stream was created and a later step then failed, the stream is also deleted. The managed-storage copy (File Service or DataOcean) is deliberately **not** cleaned up on failure, by design, because it is the last step in the sequence; if the managed-storage copy itself is what failed, there is nothing to clean up there, but if a future change reorders these steps, an uncleaned managed-storage copy could be left behind. Any local temporary file is always deleted at the end of a processing attempt regardless of outcome.
- **Poison-message / partial-batch behavior:** Because the handler loops over all records in a batch without isolating failures per record or reporting partial-batch-item failures, one record in a batch that throws (the relation-resolution path) can cause the remaining, not-yet-processed records in that same batch to be skipped for that invocation and the whole batch redelivered, which can also cause already-successfully-processed records in the batch to be reprocessed. `[Requires Clarification: whether this repository's omission of partial-batch-failure reporting is intentional or a gap]`

## OTA Firmware Processor Idempotency and Ordering

- **Reprocessing safety:** Reprocessing the same message is **not safely idempotent** with respect to side effects, even though it is safe with respect to the final firmware status field. Each run uploads to the same deterministic S3 key (so a duplicate S3 upload simply overwrites the prior object), but each run that qualifies for MQTT delivery generates a **new, randomly suffixed AWS IoT Stream identifier** and creates a **new managed-storage copy** (a new DataOcean file or File Service file) on every attempt. A duplicate delivery of the same message (the queue is at-least-once with no deduplication) can therefore leave orphaned AWS IoT Streams and orphaned managed-storage copies that the firmware record's single set of metadata fields no longer references after the last write wins. `[Requires Clarification: whether any scheduled cleanup exists for orphaned streams or managed-storage copies left by duplicate processing]`
- **Final-write-wins on the status record:** The firmware record save is an unconditional overwrite by the firmware's identifier, consistent with the rest of the Core Resource Store (no optimistic locking). If two deliveries of the same message are processed concurrently or out of order, whichever save completes last determines the status and metadata a QA engineer will observe.
- **Ordering:** Message order does not affect correctness because each message is scoped to one independent firmware identifier, and the owning group is re-resolved from the relations store on every attempt rather than trusted from the message body. Nothing in the queue or the processor enforces ordering, and nothing currently depends on it.

## OTA Firmware Processor State Owned and Observable

- **Authoritative fields owned only by this processor:** On the firmware record in the Core Resource Store: the final status (`SUCCESS` or `FAILED`), the S3 bucket name and key, the file size, the AWS IoT Stream identifier, and the DataOcean or File Service managed-copy identifiers. The IoT Control Plane API writes the initial `PENDING` status at registration time but never writes `SUCCESS`, `FAILED`, or any of this metadata itself.
- **How a QA engineer can verify success or failure without source access:**
  - Call the Get Firmware endpoint (`GET /iot/v2.1/jobs/ota_firmware/{id}`) on the IoT Control Plane API and poll the status field until it leaves `PENDING`. A transition to `SUCCESS` or `FAILED` confirms the processor ran to completion for that message.
  - If the status never leaves `PENDING`, that is the primary externally observable signal that the message was never delivered, is still retrying on a relation-resolution failure, or was lost before reaching the queue; check the queue's visible and in-flight message counts and any associated dead-letter queue (destination currently unconfirmed — see the clarification above) for that firmware's message.
  - For `SUCCESS` firmware, confirm the platform copy exists by checking for an object in the region-specific firmware S3 bucket under the group/firmware key path, and, for images at or under the MQTT size threshold, confirm an AWS IoT Stream exists for that firmware.
  - A `FAILED` status with no corresponding S3 object or stream present indicates the failure occurred at or before the S3 upload step; a `FAILED` status with an S3 object but no stream (for a small image) indicates failure at or after stream creation, since a failed-and-cleaned-up run deletes the S3 object and any stream it created in that attempt.

## OTA Firmware Processor Multi-Region, Multi-Group, and DR Behavior

- **Region behavior:** The processor always operates in the firmware's own AWS region — the same region as the owning Device Group — for both the S3 bucket selection and the AWS IoT Stream creation. The firmware's region value is read from the firmware record itself, not re-derived from the group at processing time.
- **Multi-group behavior:** The processor resolves the owning group independently through the relations store on every run rather than trusting a group identifier carried in the message, which is a deliberate design choice to tolerate the relation being the single source of truth for group ownership. There is no code path in this processor for a firmware record associated with more than one group; firmware is scoped to exactly one group per [Trimble IoT Firmware Management and OTA Updates (F06)](../features/feature-firmware-ota-updates.md).
- **Disaster recovery behavior:** The processor itself contains no DR-mode-specific branching logic (no check for a Core-DR or message-flow-DR mode was found in this service). However, per the owning feature document, the Disaster Resource Manager does not replicate firmware records to a paired DR region, so after a regional failover there is no firmware record for this processor to act on in the DR region, and no equivalent S3 object, stream, or managed-storage copy exists there either. This is an inherited platform limitation rather than behavior specific to this processor.

## Related Knowledge Base Documents

- [Trimble IoT Firmware Management and OTA Updates (F06)](../features/feature-firmware-ota-updates.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [Background Service Knowledge Index](./README.md)
