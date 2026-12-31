---
id: service-azure-storage-processor
title: Trimble IoT Azure Storage Processor Service Integration Contract
category: service
domain: iot
services:
  - Azure Storage Processor
status: draft
last_updated: 2026-12-30
tags:
  - azure
  - blob-trigger
  - event-hub-capture
  - dataocean
  - file-service
  - archival
  - telemetry
---

# Trimble IoT Azure Storage Processor Service Integration Contract

## Azure Storage Processor Service Overview and Ownership

The Azure Storage Processor is an Azure Function that runs in the `iot-bg-services` repository. It has no public HTTP surface and is triggered only by new blobs appearing under a specific Azure Blob Storage path (`events/{name}`) in the storage account referenced by its blob-trigger connection setting.

This service belongs to one owning feature: [Trimble IoT Telemetry Archival and File Storage Export (F20)](../features/feature-telemetry-archival-file-storage-export.md). It is not currently shared by any other feature. The upstream capture configuration that produces its trigger blobs is owned by Azure Routes (F09); see [Related Knowledge Base Documents](#azure-storage-processor-related-knowledge-base-documents) below.

In plain functional terms, the Azure Storage Processor is the asynchronous worker that forwards a batch of captured Azure Event Hub events — written to Blob Storage by the Azure-side route capture mechanism — into whichever external binary storage backend the originating route was configured for: **DataOcean** (legacy) or **File Service** (its platform successor). It decodes the captured batch from its stored binary encoding into a line-delimited JSON payload, determines the target backend purely from the shape of the blob's own path, obtains a short-lived platform identity token, creates or prepares an upload target in that backend, and uploads the decoded payload. This is the Azure-side counterpart to the AWS-side [S3 Event Trigger](./service-s3-event-trigger.md), which performs the equivalent forwarding for AWS rule archival.

## Azure Storage Processor Trigger Contract

- **Trigger source:** An Azure Blob Storage trigger scoped to the blob path `events/{name}` (that is, any blob created directly under an `events` container/prefix) in the storage account identified by the function's storage-connection application setting.
- **Delivery model:** Single-blob-per-invocation. Each new blob under the trigger path causes exactly one function execution; there is no batching of multiple blobs into one invocation, and the trigger does not expose any partial-batch-item-failure reporting (that concept does not apply to a single-blob trigger).
- **Ordering guarantees:** None. Azure Blob triggers do not guarantee the order in which new blobs are detected or processed relative to one another, and this processor does not depend on cross-blob ordering: each blob is a self-contained captured batch for one route and one capture time window.
- **Polling vs. push:** The Azure Functions blob-trigger listener detects new blobs (via the platform's blob-change notification/polling mechanism) and pushes one invocation per detected blob to the function; this is not an application-level long-poll.
- **Expected payload shape:** The function receives the blob's binary content stream together with the full blob name (path). The blob content is a binary-encoded batch of one or more captured event records; each record's actual message body is itself a nested, separately-encoded value that the processor decodes into readable JSON as part of its first processing step (see Processing Steps). The fields that matter functionally are: the decoded message body for every captured event in the batch. The blob's **path** also carries functional metadata consumed by this processor — see Upstream Dependencies and Processing Steps below.

## Azure Storage Processor Upstream Dependencies

- **What produces the trigger:** An Azure Route (F09) with a DataOcean or File Service storage action enabled relies on the underlying Azure Event Hub's built-in capture mechanism to automatically write batches of matched, routed events to Blob Storage at the route's configured buffer interval (60–900 seconds, per [F20](../features/feature-telemetry-archival-file-storage-export.md) and the Azure Routes field validations) or buffer-size threshold. Each capture write is one new blob under the `events/{name}` trigger path, and that new-blob event is what fires this processor.
- **Blob path as a functional carrier:** The capture mechanism writes each blob under a path that embeds, in order: the Event Hub namespace, an identifier segment (the DataOcean directory ID for a DataOcean-targeted route, or the File Service space ID followed by the parent folder ID for a File-Service-targeted route), the Event Hub name, the partition ID, and a year/month/day/hour/minute/second timestamp breakdown, followed by a generated file name. That generated file name itself starts with a short backend marker prefix (one value for a DataOcean-targeted capture, a different value for a File-Service-targeted capture) followed by the owning group ID and the route's own identifier. This processor relies entirely on this path and file-name shape — not on re-querying the route record — to tell a DataOcean-targeted capture apart from a File-Service-targeted one (see Processing Steps).
- **Preconditions that must hold for the trigger to arrive at all:** The owning Azure Route must have exactly one storage action (DataOcean or File Service) enabled and must have matched at least one event within the buffer window; the Event Hub's capture feature must be enabled and correctly pointed at the storage account and container this processor's blob trigger is watching. If the route has no storage action enabled, if capture is not configured, or if the storage account/container the capture is pointed at does not match the one this trigger watches, no blob — and therefore no invocation — is ever produced for that route's events.
- **Platform identity dependency:** Both branches of processing (DataOcean and File Service) require fetching an OAuth bearer token from the platform identity service before calling the target backend; the token request uses an application consumer key together with a secret retrieved at runtime from an Azure Key Vault. A Key Vault outage or a misconfigured/rotated secret blocks every forwarding attempt regardless of which backend is targeted.

## Azure Storage Processor Processing Steps

On a successful run, the processor performs the following steps for the triggering blob:

1. Reads the full blob name (path) and the blob's binary content stream.
2. Decodes the blob's binary-encoded batch into JSON. For each event record in the decoded batch (the batch may be a single record or an array of records), the record's own message body — itself stored as a separately base64-encoded value — is decoded and re-embedded as structured JSON inside that record. Every decoded record is appended as one line to an in-memory line-delimited JSON (NDJSON) payload.
3. Splits the blob's path into its individual path segments and inspects the generated file-name segment for the File-Service backend marker. If the path has enough segments and that marker is present, the blob is treated as a File-Service-targeted capture; otherwise it is treated as a DataOcean-targeted capture. This routing decision is made purely from the path/file-name shape, without any call back to the IoT Control Plane API or the route record.
4. **For a File-Service-targeted capture:** fetches a platform identity token (Key Vault secret plus client-credentials token exchange). If the token cannot be obtained, the run stops and the batch is not forwarded. Otherwise, the processor extracts the space ID and parent folder ID from the blob path, builds an upload file name from the remaining path segments plus a newly generated unique suffix, and calls File Service to prepare an upload in that space/folder, obtaining an upload URL from the response.
5. **For a DataOcean-targeted capture:** first checks the platform-wide DataOcean-deprecation configuration flag. **If the flag is on, the processor stops here and logs an error; the batch is not forwarded and no identity token or DataOcean call is made.** Otherwise, it fetches a platform identity token the same way as the File Service path, extracts the DataOcean directory ID from the blob path, looks up that directory, creates a new DataOcean file entry under the directory's resolved path (using a fixed single-region designation), and obtains an upload URL from the file-creation response.
6. Uploads the NDJSON payload built in step 2 to whichever upload URL was obtained in step 4 or step 5, using the signed query parameters embedded in that URL.
7. Logs a success message once the upload completes.

There is no cloud-provider or region branching logic in this processor beyond the DataOcean-vs-File-Service backend selection itself; the processor is Azure-only end to end, consistent with the Azure-only scope of its owning route capture mechanism.

## Azure Storage Processor Downstream Outputs and Side Effects

- **Stores written:** None in the platform's own stores. This processor does not write to the Core Resource Store, the events store, or any other platform-owned table; its only write target is the external backend file itself.
- **Resources created:** Exactly one new file per successfully processed blob, in whichever external backend the blob's path resolved to — a new DataOcean file entry under the resolved DataOcean directory, or a new File Service upload under the resolved space/parent folder.
- **Messages or events emitted:** None. The processor does not publish any follow-up queue message, Event Hub event, or notification, and there is no platform-visible status field anywhere that reflects whether a given captured blob was successfully forwarded.

## Azure Storage Processor Failure, Retry, and Dead-Letter Behavior

- **All business failures are caught and only logged — none are retried:** Every failure branch inside this processor's core forwarding logic (identity token request failure or empty token response, File Service upload-preparation failure, DataOcean directory-lookup failure, DataOcean file-creation failure, or a missing/unreadable upload URL in the DataOcean response) is caught internally, logged as an error, and causes the function to return normally without throwing. The DataOcean-deprecation rejection in step 5 of Processing Steps behaves the same way: it is a logged stop, not a thrown exception.
- **The outer function handler also swallows exceptions:** The function's entry point wraps the entire per-blob processing call (including the Avro-to-JSON decode step) in its own try/catch and logs any exception that escapes the inner processing logic, again without rethrowing. In combination with the point above, an exception essentially never propagates out of this function's trigger invocation for any failure this processor's own code can produce.
- **Practical consequence for Azure's native blob-trigger retry and poison-blob handling:** Azure Functions' blob trigger has a platform-level mechanism for retrying an invocation that throws an unhandled exception and, after repeated failures, recording the blob as a "poison" blob. Because this processor's own code catches and swallows every failure path it is aware of, that native retry/poison mechanism is not expected to engage for any of the business failures described above — the function always reports a normal completion to the trigger infrastructure, so Azure does not know a given blob's forwarding failed and will not retry or redeliver it. `[Requires Clarification: whether any host.json or deployment-level configuration overrides the default blob-trigger retry count or poison-blob queue destination was not found in the inspected repository; this could not be independently verified beyond the generic project-level host.json, which configures only Application Insights sampling]`
- **No application-level dead-letter destination:** There is no dead-letter queue, hub, or table that this processor routes failed forwarding attempts to. A QA engineer cannot look in a dead-letter location to find a failed batch; the only artifact of a failure is a log entry.
- **Self-healing or reconciliation logic:** None observed. There is no suppression of false-positive failures and no scheduled reconciliation job that re-attempts a previously failed blob.
- **Poison-blob / partial-batch behavior:** Not applicable in the SQS-style sense, since each invocation processes exactly one blob rather than a batch of independent messages. However, a single blob can itself contain multiple captured event records; a decode failure anywhere in that batch aborts processing for the *entire* blob (caught by the outer handler as described above), so partial forwarding of some records within a failed blob does not occur — the whole blob's batch is either fully decoded and forwarded, or not forwarded at all and only logged.

## Azure Storage Processor Idempotency and Ordering

- **Reprocessing is not safely idempotent:** Unlike a deterministic overwrite-by-key design, every successful run creates a **new** destination file: a File-Service upload uses a freshly generated unique suffix in its file name, and a DataOcean file-creation call embeds a freshly generated unique path segment. Reprocessing the same blob a second time (for example, during manual QA re-testing, or if Azure's infrastructure were ever to redeliver the same blob-created notification) produces a **second, separate file** in the target backend rather than overwriting or deduplicating against the first attempt's output.
- **No message-order dependency:** Each blob is processed entirely independently and is self-contained (one capture batch for one route and one time window), so the lack of cross-blob ordering guarantees does not affect correctness. Nothing in this processor depends on one blob being processed before or after another.
- **Final destination has no "last write wins" conflict:** Because every attempt creates a new file rather than updating a shared record, there is no overwrite race to reason about; the risk is purely duplicate files accumulating in the target backend if the same blob is ever processed more than once.

## Azure Storage Processor State Owned and Observable

- **No platform-store fields are owned by this processor.** It does not write any field on any Core Resource Store, relations, or events-store record; its only authoritative output is the file it creates in the external backend.
- **How a QA engineer can verify success or failure without source access:**
  - Check the target DataOcean directory (via the Data Ocean file-listing/lookup capability) or the target File Service folder for a new file whose name embeds the owning group's identifier and the route's identifier, consistent with the archive naming pattern described in Upstream Dependencies.
  - If no new file appears within the expected window after a route's buffer interval elapses, check the function's own execution logs (Application Insights) for one of this processor's specific error messages (for example, a failed identity-token retrieval, a DataOcean-deprecation stop, a directory-lookup failure, a file-creation failure, or an upload-URL extraction failure) to determine which step failed.
  - There is no route-level or group-level status field in the IoT Control Plane API that reflects per-blob forwarding outcome; per [F20](../features/feature-telemetry-archival-file-storage-export.md), forwarding failures are silent from the caller's perspective, so downstream backend state (or logs) is the only source of truth.
  - A successful run logs an explicit upload-success message; absence of that log line for a given blob, combined with presence of one of the error messages above, confirms a failed forwarding attempt for that capture window.

## Azure Storage Processor Multi-Region, Multi-Group, and DR Behavior

- **Region behavior:** The processor operates against whichever storage account, Event Hub namespace, and backend directory/folder identifiers are embedded in the triggering blob's own path; it performs no independent region selection logic beyond reading the single fixed region value used for the DataOcean file-creation call. `[Requires Clarification: whether the Azure Storage Processor function app itself is deployed per Azure region or as a single shared deployment was not confirmed from the repository's build/deploy configuration]`
- **Multi-group behavior:** The owning group's identifier is embedded in the generated blob file name purely for naming/traceability purposes; the processor does not branch its logic based on group identity, and there is no multi-group fan-out or group-specific routing in this processor.
- **Disaster recovery behavior:** No DR-mode-specific branching logic was found in this processor. `[Requires Clarification: whether Azure Event Hub capture configuration and in-flight captured blobs are replicated to, or recreated in, a paired DR region was not confirmed in the inspected repositories; the related platform disaster-recovery documentation does not describe Azure route/capture replication]`

## Azure Storage Processor Related Knowledge Base Documents

- [Trimble IoT Telemetry Archival and File Storage Export (F20)](../features/feature-telemetry-archival-file-storage-export.md)
- [AWS S3 Event Trigger Service Integration Contract](./service-s3-event-trigger.md) — the AWS-side architectural equivalent of this processor; both forward archived/captured events into DataOcean or File Service under the same deprecation-flag rule, but differ in their failure-handling model: the S3 Event Trigger is an AWS Lambda whose retry/dead-letter behavior follows the standard SQS or Lambda event-source redrive model, while this processor's Azure Functions blob trigger relies on Azure's built-in blob-trigger retry/poison-blob mechanism — a mechanism that, per Failure, Retry, and Dead-Letter Behavior above, does not actually engage for this processor's own business failures because those failures are caught and only logged rather than thrown.
- [Azure Routes and Event Hubs (F09)](../features/feature-azure-routes-event-hubs.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [Background Service Knowledge Index](./README.md)
