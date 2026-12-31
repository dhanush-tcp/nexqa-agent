---
id: service-s3-event-trigger
title: Trimble IoT S3 Event Trigger Service Integration Contract
category: service
domain: iot
services:
  - S3 Event Trigger
status: draft
last_updated: 2026-12-30
tags:
  - aws
  - lambda
  - s3
  - firehose
  - dataocean
  - file-service
  - archival
  - telemetry
---

# Trimble IoT S3 Event Trigger Service Integration Contract

## S3 Event Trigger Service Overview and Ownership

The S3 Event Trigger is an AWS Lambda function that runs in the `iot-bg-services` repository. It has no public HTTP surface and is triggered only by Amazon S3 object-creation notifications. `[Requires Clarification: the deployed Lambda function name, the specific S3 bucket name(s) it is attached to, and the exact S3 event-notification configuration (prefix/suffix filters, which event types) are set in infrastructure definitions outside the repositories inspected and were not found there]`

This service is the AWS-side forwarding mechanism described by [Trimble IoT Telemetry Archival and File Storage Export (F20)](../features/feature-telemetry-archival-file-storage-export.md), which treats it as the canonical, cross-cutting owner of its trigger, retry, and forwarding behavior. It directly serves the archival capability of [Trimble IoT AWS Message Routing Rules (F08)](../features/feature-aws-message-routing-rules.md): an AWS rule's optional storage action is what ultimately causes objects to appear in the bucket this service watches. The service has no other owning feature.

In plain functional terms, the S3 Event Trigger is the component that finishes an AWS message-routing rule's archival action: once a buffered batch of routed messages has been written to interim S3 storage, this service identifies which rule and group the batch belongs to, decides whether the batch is destined for DataOcean (legacy) or File Service (successor), and uploads the batch content to that destination. It performs no database writes of its own; it is a pure forwarding/relay step between two storage systems.

## S3 Event Trigger Trigger Contract

- **Trigger source:** Amazon S3 object-creation events on the interim archival bucket that AWS Message Routing Rules write batched, buffered archives into. `[Requires Clarification: exact bucket name(s) per environment/region and whether the S3 event-notification configuration is scoped to a specific key prefix or suffix, since none of that filtering is visible in the function's own code]`
- **Delivery model:** The function receives a single S3 notification event per invocation, which can in principle contain more than one record. The current implementation reads **only the first record** in the event and ignores any additional records that might be present in the same invocation payload; there is no looping over multiple records and no partial-result reporting. This means that if AWS ever batches more than one object-creation notification into a single invocation for this bucket, any records beyond the first are silently dropped with no error raised. `[Requires Clarification: whether S3-to-Lambda notifications for this bucket are expected to ever contain more than one record per invocation, and whether the single-record-only handling is a known, accepted limitation]`
- **Ordering guarantees:** Amazon S3 event notifications are not FIFO and do not guarantee delivery order or exactly-once delivery across invocations. The service does not depend on cross-invocation ordering for correctness, since each invocation is scoped to one independently named batch object.
- **Polling vs. push:** Push-style invocation; AWS S3 invokes the function asynchronously when a matching object is created.
- **Expected payload shape:** The S3 bucket name and the object key of the newly created object. The object key is expected to be a multi-segment path whose first segment identifies the originating batch stream (and therefore the rule), and whose sixth segment is the file name; the segments in between form a folder path that is reused when building the destination path. `[Requires Clarification: the authoritative definition of the full key-path shape (for example, whether the middle segments are always a year/month/day/hour folder structure) beyond what the segment-position parsing in this service implies]`

## S3 Event Trigger Upstream Dependencies

- **What produces the trigger, and under what condition:** An AWS Message Routing Rule with a DataOcean or File Service storage action buffers matched device messages for a configured interval (60–900 seconds) into an Amazon Kinesis Data Firehose delivery stream that the IoT Control Plane API creates when the storage action is added to the rule. That delivery stream is configured to compress each buffered batch as a ZIP archive and deliver it to the interim S3 bucket under a key prefix equal to the delivery stream's own name; successful delivery of a batch to that bucket is what creates the S3 object this service reacts to. See [Trimble IoT AWS Message Routing Rules (F08)](../features/feature-aws-message-routing-rules.md) for the rule-side configuration and buffering behavior.
- **Delivery-stream naming, and how it ties back to the rule:** The delivery stream (and therefore the S3 key prefix) is named using a fixed platform prefix, a short marker that distinguishes a DataOcean-targeted stream from a File Service-targeted stream, and the rule's own identifier. This service relies on that naming convention to recover the rule identifier directly from the object key's first path segment, without needing any separate lookup table.
- **Conditions under which the trigger does *not* fire:** No storage action configured on the rule (no delivery stream exists, so nothing is ever buffered or delivered to S3); the buffer interval has not yet elapsed; or the delivery stream's own delivery to S3 fails and the batch is instead written to the delivery stream's configured error-output location rather than its normal prefix. `[Requires Clarification: whether S3 event notifications are also configured on the error-output prefix, and if so what this service does when it receives an event for an error-output object instead of a successfully delivered batch]`
- **Preconditions that must hold for the trigger to arrive at all:** The rule record and its rule-to-group relation must already exist in the shared Core Resource store and relations store respectively, because this service looks both up by the identifier recovered from the object key (see Processing Steps). If the rule or the relation was deleted between the time the batch was buffered and the time the batch lands in S3, the trigger still fires, but the processing that follows fails (see Failure, Retry, and Dead-Letter Behavior).

## S3 Event Trigger Processing Steps

On a successful run, the service performs the following steps for the single S3 record it reads:

1. Extracts the S3 bucket name and object key from the event's first record. A null event, an event with no records, or a record with no S3 entity all fail immediately.
2. Splits the object key into path segments: the first segment is the originating stream name, the sixth segment is the file name, and everything in between (with the stream-name prefix and the file-name suffix removed) becomes the folder path used later when building the destination path.
3. Recovers the rule identifier from the stream name by stripping a known DataOcean-stream or File Service-stream platform prefix from the front of it; if neither known prefix matches, the stream name itself is used as the rule identifier.
4. Looks up the rule record by that identifier in the shared Core Resource store. Not found fails the run.
5. Resolves the rule's owning Device Group by querying the relations store for the rule's parent group **at processing time**, independent of anything carried in the S3 key. Not found fails the run.
6. Reads the rule's configured storage actions and decides the destination: a File Service action on the rule takes precedence over a DataOcean action when both could somehow apply; otherwise a DataOcean action with a resolved directory path is used. If neither is present, the run fails with no supported storage action found.
7. Builds a destination file name by replacing the stream-name portion of the original uploaded file's name with a generated name that combines a fixed platform prefix, the same DataOcean/File Service marker used in the stream name, the resolved group identifier, and the rule identifier.
8. Fetches the uploaded object's content from S3. If the object key ends in `.zip`, the service opens it as a ZIP archive and reads only the **first entry** in that archive as the content to forward; any additional entries in the same archive are not read or forwarded. `[Requires Clarification: whether a buffered batch archive is expected to ever contain more than one entry, and what should happen to additional entries if so]`
9. **For a File Service destination:** obtains a platform identity bearer token (an OAuth client-credentials-style exchange using a configured consumer key and a secret retrieved from SSM Parameter Store), then calls File Service to prepare an upload in the rule's configured space and parent folder, using the generated destination file name, and receives a signed upload URL in response.
10. **For a DataOcean destination:** first checks the platform's DataOcean-deprecation configuration flag; if the flag is on, the run fails without uploading (see Failure, Retry, and Dead-Letter Behavior). Otherwise it obtains the same kind of platform identity bearer token, then calls DataOcean to create a new file resource at a path built from the rule's configured DataOcean directory path, the folder path recovered in step 2, and the generated destination file name, specifying the configured DataOcean region, and receives a signed upload URL in response.
11. Uploads the fetched content (decompressed in step 8 if it was a ZIP) to the signed upload URL obtained in step 9 or 10, using the signature, policy, and key-pair query parameters embedded in that URL.
12. Logs success. No further record is written anywhere by this service.

There is no region- or feature-flag branching in this service beyond the DataOcean-deprecation check in step 10; the service itself is AWS-only end to end.

## S3 Event Trigger Downstream Outputs and Side Effects

- **Stores written:** None. This service does not write to the shared Core Resource store, the relations store, or any other application-owned database; it only reads the rule record and the rule-to-group relation to resolve its destination.
- **Resources created:** A single uploaded file object in whichever external backend was selected — a DataOcean file at the resolved directory/folder/name path, or a File Service upload at the resolved space/parent/name path. No local or intermediate copy is retained after the run completes.
- **Messages or events emitted:** None. The service does not publish a follow-up queue message, stream event, or notification on success or failure. A consuming application has no synchronous or asynchronous signal from this service; it can only observe the presence (or absence) of the resulting file in the target DataOcean directory or File Service folder.

## S3 Event Trigger Failure, Retry, and Dead-Letter Behavior

- **No application-level catch-and-continue logic:** Every failure mode described in Processing Steps (S3 event missing records, rule not found, group relation not found, no supported storage action, DataOcean deprecated, a failed create/prepare-upload call, a failed content fetch from S3, or a failed upload to the signed URL) raises an exception that propagates all the way out of the handler. The shared Lambda hosting code logs the failure and re-throws rather than swallowing it or writing any failure record.
- **Retry behavior:** Because this service has no application-level retry, catch, or compensation logic, the only retry behavior available is whatever AWS Lambda's native asynchronous-invocation retry policy and the S3 event-notification configuration provide. `[Requires Clarification: no infrastructure-as-code defining this function's reserved/maximum concurrency, asynchronous-invocation retry attempts, maximum event age, or an on-failure destination (DLQ, SNS topic, or another Lambda) was found in the repositories inspected; these are managed outside the application repository]`
- **Dead-letter destination:** `[Requires Clarification: no dead-letter queue, table, or equivalent destination specific to this service was found anywhere in the inspected repositories]`. A QA engineer cannot currently assume any application-owned dead-letter location exists for this service; failed invocations should be investigated through the function's own execution logs and metrics instead.
- **Self-healing, suppression, or reconciliation logic:** None observed. A failed run leaves the source batch object in the interim S3 bucket untouched; nothing in this service deletes, moves, or marks that object, and nothing scans the bucket afterward to find and reprocess failed batches.
- **Partial-batch / multi-record behavior:** As noted in the Trigger Contract, only the first record of a multi-record S3 event is processed; any further records in that same invocation are neither processed nor reported as failed, so a failure on the first record and silent skipping of later records look identical to an external observer (no file appears for any of the records in that invocation).

## S3 Event Trigger Idempotency and Ordering

- **Reprocessing the same S3 object:** Re-invoking the service for the same S3 object (for example, through an AWS Lambda async retry) repeats every step, including re-fetching the bearer token and re-calling the DataOcean "create file" or File Service "prepare upload" call. Both of those calls create a request for a **new** upload target rather than resuming a prior one. Whether a second call for the same resolved destination path results in a new file version, an overwrite, or a duplicate/conflicting file object depends on the destination platform's own semantics. `[Requires Clarification: DataOcean and File Service's own behavior when this service's generated destination path is requested a second time for the same batch, for example after a Lambda retry of a run that partially succeeded]`
- **What breaks on unsafe reprocessing:** Because the rule and group lookups (steps 4–5) are re-run from scratch on every attempt rather than cached across retries, a rule or relation that is deleted between the first failed attempt and a subsequent retry will correctly fail the retry too, rather than succeeding on stale data.
- **Ordering:** Message order across different S3 objects does not matter for correctness, since each invocation resolves its own rule, group, and destination independently and no step depends on a previous batch for the same rule having already been forwarded. Nothing in this service enforces or depends on the relative order in which multiple batches for the same rule are delivered to S3.

## S3 Event Trigger State Owned and Observable

- **Authoritative fields owned by this service:** None. This service owns no field on any shared store; it is strictly a read-only consumer of the rule record and the rule-to-group relation, both of which remain owned by the IoT Control Plane API and the Disaster Resource Manager respectively.
- **How a QA engineer can verify success or failure without source access:**
  - Check for the presence of a new file at the expected destination: in the rule's configured DataOcean directory (under the hourly folder structure documented for AWS rules) or in the rule's configured File Service space/parent folder, named using the platform-prefix-plus-marker-plus-group-plus-rule pattern described in Processing Steps. Presence of that file, with content matching the archived batch, confirms the run completed successfully.
  - Absence of the expected file after the rule's buffer interval plus a reasonable forwarding delay have elapsed indicates either that the batch never reached the interim S3 bucket (an upstream Firehose delivery problem, see [Trimble IoT AWS Message Routing Rules (F08)](../features/feature-aws-message-routing-rules.md)) or that this service's invocation failed; since there is no application-owned dead-letter location, the function's own execution logs and metrics are the only way to distinguish those two cases.
  - A rule or group that was deleted shortly before its archive batch landed in S3 is expected to produce a failed invocation with no uploaded file, since both lookups are re-verified at processing time rather than cached from rule-creation time.

## S3 Event Trigger Multi-Region, Multi-Group, and DR Behavior

- **Region behavior:** The service operates against the DataOcean region configured for its deployment and the interim S3 bucket it is attached to; it performs no cross-region branching of its own. `[Requires Clarification: whether one instance of this function is deployed per AWS region that hosts Device Groups, or a single instance serves multiple regions, since the regional deployment topology is not visible from the application code alone]`
- **Multi-group behavior:** Each rule belongs to exactly one Device Group, consistent with the platform's rule model (see [Trimble IoT AWS Message Routing Rules (F08)](../features/feature-aws-message-routing-rules.md)). This service re-resolves that single owning group independently on every run rather than trusting any group identifier embedded in the S3 key, and it embeds the resolved group identifier into the destination file name so a QA engineer can trace an uploaded file back to its group from the file name alone.
- **Disaster recovery behavior:** No DR-mode-specific branching logic (no check for a Core-DR or message-flow-DR mode) was found in this service. `[Requires Clarification: whether the interim S3 bucket, its Kinesis Data Firehose delivery streams, and this Lambda function itself are provisioned and kept in sync in the paired DR region, since [Trimble IoT AWS Message Routing Rules (F08)](../features/feature-aws-message-routing-rules.md) only confirms that rule *records* are replicated by the Disaster Resource Manager, not the underlying archival infrastructure this service depends on]`

## Related Knowledge Base Documents

- [Trimble IoT Telemetry Archival and File Storage Export (F20)](../features/feature-telemetry-archival-file-storage-export.md)
- [Trimble IoT AWS Message Routing Rules (F08)](../features/feature-aws-message-routing-rules.md)
- [Trimble IoT Azure Storage Processor Service Integration Contract](./service-azure-storage-processor.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [Background Service Knowledge Index](./README.md)
