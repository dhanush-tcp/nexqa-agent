---
id: feature-telemetry-archival-file-storage-export
title: Trimble IoT Telemetry Archival and File Storage Export (DataOcean to File Service) (F20)
category: feature
domain: telemetry
services:
 - IoT Control Plane API
 - S3 Event Trigger
 - Azure Storage Processor
 - OTA Firmware Processor
status: draft
last_updated: 2026-12-28
tags:
 - aws
 - azure
 - archival
 - dataocean
 - file-service
 - telemetry
 - firmware
 - migration
 - deprecation
---

# Trimble IoT Telemetry Archival and File Storage Export (F20)

## Telemetry Archival and File Storage Export Overview and Scope

This feature is the cross-cutting, cross-cloud view of how the IoT platform exports buffered telemetry/event archives and firmware binaries to one of two external binary storage backends: **DataOcean** (legacy) and **File Service** (its platform successor). Three surfaces select between these two backends using the same underlying rule:

- **AWS Message Routing Rules** ([F08](./feature-aws-message-routing-rules.md)) archive matched messages via Firehose to interim storage, then the **S3 Event Trigger** forwards each batch to DataOcean or File Service.
- **Azure Routes** (F09, part of the same feature batch) capture matched messages to Azure Blob Storage, then the **Azure Storage Processor** forwards each captured blob to DataOcean or File Service.
- **Firmware Management and OTA Updates** ([F06](./feature-firmware-ota-updates.md)) registers a firmware image from a DataOcean or File Service source URL, and the platform's managed copy of that image is itself stored in whichever backend the source used.

A platform feature flag marks DataOcean as deprecated. When the flag is on, all three surfaces reject new DataOcean usage, and in-flight DataOcean archival forwarding stops. Platform release notes confirm a published migration ("Migrate IoT Rule Actions and OTA File Storage from Data Ocean to Trimble File Service," introducing "dual-backend support to dynamically route requests based on the specified action"), and the DataOcean action configuration steps for both AWS rules and Azure routes are documented in platform how-to guides. **However, the per-surface deprecation-flag validation matrix, the shared validation logic between rules/routes/firmware, and File-Service-precedence-at-forwarding-time behavior documented below are not described in platform documentation; they are verified only through application code inspection.** This document exists so a QA engineer has one canonical place to check archival/export regression behavior across all three surfaces instead of three partially-overlapping feature documents.

- **Cloud scope:** AWS (rule archival) and Azure (route capture) for message archival. Firmware source/managed-copy selection applies to AWS only, since OTA is AWS-only (see [F06](./feature-firmware-ota-updates.md)).
- **Regions:** Archival and firmware storage follow the parent rule's, route's, or firmware's own region; DataOcean directories are regional (us1, eu1, ap1, ap2 for firmware URLs).
- **Exclusions:** Rule and route CRUD validation beyond the storage-action and deprecation rules (covered in [F08](./feature-aws-message-routing-rules.md) and the Azure Routes document), Custom Function parsing, and OTA job rollout mechanics (covered in [F06](./feature-firmware-ota-updates.md)) are not repeated here.

## Telemetry Archival and File Storage Export Impacted Services and Components

| Service / Component | Role in Telemetry Archival and File Storage Export | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| IoT Control Plane API | Validates storage-action fields and the deprecation-flag rule on rule, route, and firmware create/update requests. | Invalid storage-action combinations or disallowed DataOcean usage would be accepted instead of rejected. |
| S3 Event Trigger | AWS background processor. Forwards archived rule batches from interim storage to DataOcean or File Service; see [F08](./feature-aws-message-routing-rules.md) for its full forwarding workflow (File Service takes precedence when both actions could apply, and forwarding fails for DataOcean-targeted batches once the deprecation flag is on). | AWS archives stay in interim storage and never reach the customer's DataOcean directory or File Service folder. |
| Azure Storage Processor | Azure background processor. Forwards captured route blobs from Azure Blob Storage to DataOcean or File Service, applying the same deprecation-flag check. | Azure captured blobs are never uploaded to the customer's target storage. |
| OTA Firmware Processor | Downloads the firmware source (DataOcean or File Service URL) and creates the platform's managed copy in the matching backend; see [F06](./feature-firmware-ota-updates.md) for the full preparation workflow. | Firmware preparation fails (FAILED status) when the source or managed-copy backend is unavailable or deprecated. |
| [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) | Owns the AWS storage-action fields, the rule-level deprecation validation, and the archival buffering stream. | A broken rule storage action blocks AWS archival entirely for that rule. |
| Azure Routes (F09) | Owns the Azure route storage-action fields and the route-level deprecation validation. The same internal validation rule used for AWS rules is reused here. | A broken route storage action blocks Azure capture entirely for that route. |
| [Firmware Management and OTA Updates (F06)](./feature-firmware-ota-updates.md) | Owns the firmware source-URL fields, the firmware-level deprecation validation, and the HTTP-download-URL-with-expiry path that also depends on the managed-copy backend. | Firmware registration or HTTP-expiry job creation fails incorrectly if the deprecation rule misfires. |
| DataOcean and File Service | External binary storage backends. DataOcean is the legacy backend being retired; File Service is its successor. Both are verified live during rule/route create or update (folder/directory existence) and used for the actual upload. | Archival forwarding and firmware preparation/upload fail with a validation or server error depending on which check failed. |
| TID | Supplies the platform token used by the S3 Event Trigger, Azure Storage Processor, and OTA Firmware Processor to call DataOcean and File Service. | Token failures block every forwarding and firmware-preparation attempt. |
| [IoT Platform Dependencies](../foundation/platform-dependencies.md) | Documents DataOcean/File Service as a platform dependency pair, with DataOcean scheduled for retirement. | Not applicable; informational. |

## Telemetry Archival and File Storage Export API Contracts and Inputs

This feature has no endpoints of its own. The storage-action and deprecation-flag inputs are fields on three existing endpoint families, each owned by its primary feature document:

| Surface | Owning Endpoint(s) | Storage-Action Inputs | Primary Document |
| --- | --- | --- | --- |
| AWS rule create/update | `POST /rules`, rule update endpoint | A DataOcean action (directory ID, buffer seconds) or a File Service action (space ID, parent folder ID, buffer seconds); at most one of the two. | [F08](./feature-aws-message-routing-rules.md) |
| Azure route create/update | `POST /routes`, route update endpoint | A DataOcean action (directory ID, buffer seconds) or a File Service action (space ID, parent ID, buffer seconds); at most one of the two. | Azure Routes (F09) |
| Firmware registration | `POST /jobs/ota_firmware` (firmware registration) | Exactly one of a DataOcean download URL or a File Service download URL. | [F06](./feature-firmware-ota-updates.md) |

All three validate the storage-action and deprecation-flag rules synchronously at the HTTP boundary; the actual archival forwarding and firmware download/preparation complete asynchronously afterward.

## Telemetry Archival and File Storage Export Business Rules, Validations, and State Transitions

### Shared Deprecation-Flag Validation Logic (VC: Not Documented in Platform Docs)

Application code inspection confirms that AWS rules, Azure routes, and firmware registration all evaluate the **same underlying deprecation rule** rather than three independently implemented checks. This sharing, and the exact matrix below, is not described in any platform documentation found during research (platform release notes announce the migration at a feature-summary level only; platform how-to guides document the DataOcean action request/response shape but not the deprecation behavior). Treat every row below as verified-in-code only:

| Deprecation Flag | Stored Storage Action → Requested Storage Action | Rule Create | Rule Update | Route Create | Route Update | Firmware Register |
| --- | --- | --- | --- | --- | --- | --- |
| Off | Any → DataOcean | Allowed | Allowed, unless currently File Service only | Allowed | Allowed, unless currently File Service only | Allowed |
| Off | File Service → DataOcean | Not applicable | **Rejected** | Not applicable | **Rejected** | Not applicable (firmware has no update) |
| Off | DataOcean → File Service | Not applicable | Allowed | Not applicable | Allowed | Not applicable |
| On | Any → DataOcean | **Rejected** | **Rejected** | **Rejected** | **Rejected** | **Rejected** |
| On | DataOcean → File Service | Not applicable | Allowed | Not applicable | Allowed | Not applicable |

- **Rules and routes** both run two checks on update: the same "no new DataOcean while deprecated" check, plus a second check that blocks switching a File-Service-only rule/route to DataOcean while the flag is off (a rule or route that has both actions, or DataOcean only, is not blocked by the second check).
- **Firmware** only has a create-time check, since firmware records cannot be updated (see [F06](./feature-firmware-ota-updates.md)); the "File Service → DataOcean" update scenario does not apply to firmware.
- **Error wording:** Rules and routes return a message to the effect of "DataOcean is deprecated…" when the flag blocks a DataOcean request, and "Switching from File Storage to DataOcean is not supported" when the update-only check blocks the switch. Firmware returns the same deprecation message as rules and routes.
- **Precondition for the "Off → File Service → DataOcean rejected" row:** This check only looks at whether the stored configuration has File Service and **not** DataOcean; a rule or route storing both, or DataOcean only, is unaffected.

### AWS Rule and Azure Route Storage-Action Field Validations

The field-level validations for the storage actions themselves (DataOcean directory ID, File Service space/parent IDs, buffer-seconds range, and the exclusivity rule that a rule or route cannot carry both a DataOcean and a File Service action at once) are identical in shape between AWS rules and Azure routes:

| Rule | AWS Rule | Azure Route |
| --- | --- | --- |
| Storage actions | At most one DataOcean action or one File Service action, never both. | At most one DataOcean action or one File Service action, never both. |
| Buffer interval | 60–900 seconds for either storage action. | 60–900 seconds for either storage action. |
| DataOcean directory ID | Required, must be a GUID; the directory is checked live. | Required, must be a GUID; the directory is checked live. |
| File Service space/parent IDs | Required, must be GUIDs; the folder is checked live. | Required, must be GUIDs; the folder is checked live (verified in code; live-check error-status mapping for routes was not independently re-verified here — see [F08](./feature-aws-message-routing-rules.md) for the AWS error-status behavior). |

For the full AWS field-level validation detail (including error statuses for a missing folder vs. a missing DataOcean directory), see [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md). Azure Routes (F09) owns the equivalent Azure-specific detail.

### Firmware Source-URL Selection Rules

| Rule | Verified Behaviour |
| --- | --- |
| Source exclusivity | Exactly one of a DataOcean URL or a File Service URL is required; both or neither is rejected. |
| URL format | A DataOcean URL must match the regional DataOcean read-only URL pattern (us1, eu1, ap1, ap2). A File Service URL must match a configurable File Service URL pattern. |
| Deprecation | When the deprecation flag is on, a DataOcean source URL is rejected with the same message used by rules and routes. |

See [Firmware Management and OTA Updates (F06)](./feature-firmware-ota-updates.md) for the surrounding registration workflow, size limits, and lifecycle states.

## Telemetry Archival and File Storage Export Data and Persistence Behavior

- **Archived message files:** Written as batch files under either a DataOcean directory (hourly folders: year/month/day/hour) or a File Service space/folder, depending on which storage action the rule or route carries. Neither the AWS nor the Azure archival path writes these files into the platform's own event store; the events store write is a separate default action (see [F08](./feature-aws-message-routing-rules.md)).
- **Firmware managed copy:** The platform's own copy of a registered firmware image is stored in File Service when the source URL was File Service, or in DataOcean when the source URL was DataOcean (legacy). This selection happens once, at firmware preparation time, and does not change afterward since firmware cannot be updated.
- **Firmware HTTP-download-with-expiry URL:** Generated against whichever backend holds the managed copy: a File Service download URL when the managed copy is in File Service, otherwise a DataOcean download URL. **File Service is checked first**, so a firmware record that somehow had both identifiers populated would resolve to File Service — this mirrors the File-Service-precedence pattern used by the S3 Event Trigger for rule archival forwarding (see [F08](./feature-aws-message-routing-rules.md)).
- **No shared archival record:** Each surface (rule, route, firmware) persists its own storage-action configuration on its own record; there is no shared or centralized "archival configuration" entity across rules, routes, and firmware. The only shared element verified in code is the deprecation-flag validation logic itself.

## Telemetry Archival and File Storage Export End-to-End Workflows

### AWS Archival Forwarding Workflow (Summary — Full Detail in F08)

1. A rule with a storage action buffers matched messages into interim storage for the configured interval (60–900 seconds).
2. The **S3 Event Trigger** resolves the originating rule and group, then forwards the batch: **File Service takes precedence** when the rule's actions resolve to a File Service upload; otherwise the batch goes to the DataOcean directory.
3. If the deprecation flag is on and the batch targets DataOcean, forwarding fails and the archive is not delivered.
4. See [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) for the full workflow, including rule/group resolution failures and file-naming detail.

### Azure Capture-and-Forward Workflow

1. A route with a storage action captures matched messages into Azure Blob Storage at the configured interval (per Azure Routes (F09), which owns the route-level capture configuration).
2. The **Azure Storage Processor** is triggered by the new blob. It decodes the captured batch (Avro-encoded event records) into a line-delimited JSON payload.
3. The processor determines the target backend from the blob's own path shape: a File Service-targeted capture carries one additional path segment and a distinct file-name marker compared to a DataOcean-targeted capture. This path-based routing is how the processor tells the two backends apart without re-querying the route record.
4. **For a File Service target:** the processor fetches a platform identity token, then calls File Service to prepare an upload (space ID and parent ID taken from the blob path) and obtains an upload URL.
5. **For a DataOcean target:** the processor first checks the deprecation flag. **If the flag is on, the processor stops and logs an error; the batch is not forwarded.** Otherwise, it fetches a platform identity token, looks up the DataOcean directory, creates a file entry under it, and obtains an upload URL.
6. The processor uploads the decoded batch to whichever upload URL it obtained.
7. **On any failure** (missing identity token, File Service upload-preparation failure, DataOcean directory lookup failure, DataOcean file-creation failure, or a missing upload URL in the DataOcean response), the processor logs the error and returns without uploading; the batch is effectively dropped for that trigger invocation. There is no documented retry or dead-letter path for this processor distinct from the standard Azure Function trigger retry behavior.
8. This confirms the plan's claim that **"the same checks apply to Azure Routes"**: the Azure Storage Processor evaluates the identical deprecation-flag condition as the AWS S3 Event Trigger before allowing a DataOcean upload, and Azure Routes' create/update validation reuses the same shared deprecation-rule logic as AWS rules (see the shared validation table above).

### Firmware Source Selection and Managed-Copy Workflow (Summary — Full Detail in F06)

1. The application uploads a signed firmware image to File Service or DataOcean (legacy) outside the platform, then registers the firmware with that download URL.
2. The deprecation-flag check runs first: a DataOcean source URL is rejected if the flag is on.
3. The OTA Firmware Processor downloads the image from the given source, then copies it into platform-managed storage: a platform File Service folder when the source was File Service, or a DataOcean directory otherwise. **When the deprecation flag is on, the DataOcean managed-copy step fails**, which fails firmware preparation overall.
4. For an HTTP job with a download-URL expiry, the API builds the download URL against whichever backend holds the managed copy (File Service checked first, DataOcean as the fallback). With the deprecation flag on, an HTTP-expiry job against DataOcean-backed firmware is rejected.
5. See [Firmware Management and OTA Updates (F06)](./feature-firmware-ota-updates.md) for the full registration, preparation, and job-creation workflow.

## Telemetry Archival and File Storage Export Error Handling and Edge Cases

- **Synchronous validation failures:** Rule, route, and firmware create/update requests that violate the deprecation-flag matrix or the storage-action field rules return a validation error at the HTTP boundary (see each owning feature document for exact status codes).
- **Asynchronous forwarding failures:** The S3 Event Trigger and Azure Storage Processor both fail silently from the caller's perspective — forwarding happens after the synchronous create/update response has already been returned. A QA engineer must check downstream state (the target DataOcean directory or File Service folder) rather than the API response to confirm a batch was delivered.
- **Flag flipped after create:** Turning the deprecation flag on while existing rules, routes, or firmware still reference DataOcean does not retroactively invalidate those records; it only blocks *new* DataOcean usage on create/update and blocks the *forwarding/preparation* step for DataOcean-targeted archives and managed copies going forward.
- **Azure path-based routing fragility:** Because the Azure Storage Processor infers File Service vs. DataOcean from the blob's path shape and a file-name marker rather than re-querying the route record, any change to how Azure Routes names or structures capture paths is a direct regression risk for this forwarding logic.
- **Known accepted gap:** No platform documentation (release notes or how-to guides) describes the deprecation-flag matrix, the File-Service-precedence rule at forwarding time, or the shared validation logic across rules/routes/firmware. These behaviors are documented in this Knowledge Base only on the basis of application code inspection, and should be reconfirmed if the underlying code changes.

## Telemetry Archival and File Storage Export QA Considerations

### Telemetry Archival and File Storage Export Positive Scenarios

- Create an AWS rule with a File Service action and an Azure route with a File Service action; verify both produce an uploaded file in the target folder.
- Create an AWS rule with a DataOcean action (flag off) and an Azure route with a DataOcean action (flag off); verify both produce an uploaded file in the target DataOcean directory.
- Register firmware from a File Service URL and from a DataOcean URL (flag off in each case); verify the managed copy lands in the matching backend.
- Create an HTTP job with a download-URL expiry against File-Service-backed firmware and against DataOcean-backed firmware (flag off); verify both produce a working download URL from the expected backend.

### Telemetry Archival and File Storage Export Negative Scenarios

- With the deprecation flag on: attempt to create or update an AWS rule, an Azure route, and a firmware registration, each with a DataOcean action/URL; verify all three are rejected.
- With the deprecation flag off: attempt to update a File-Service-only AWS rule and a File-Service-only Azure route to add a DataOcean action; verify both are rejected, while the reverse direction (DataOcean to File Service) succeeds.
- Both a DataOcean and a File Service action/URL on the same rule, route, or firmware request; verify all three reject the combination.

### Telemetry Archival and File Storage Export Boundary Scenarios

- Buffer intervals of 59, 60, 900, and 901 seconds on both AWS rule and Azure route storage actions.
- Toggle the deprecation flag between a rule/route/firmware create request and its corresponding asynchronous forwarding/preparation step, to see whether the flag is re-checked at forwarding time (confirmed for AWS and Azure forwarding) versus only at the original request time (firmware registration is checked once, at registration).

### Telemetry Archival and File Storage Export Integration and Asynchronous Scenarios

- Turn the deprecation flag on while AWS rules, Azure routes, and firmware all still reference DataOcean from before the flag changed. Verify: existing DataOcean archival forwarding stops for rules and routes, existing DataOcean-backed firmware cannot gain a new HTTP-expiry job, and none of the existing records are modified or deleted by the flag change itself.
- Make File Service or DataOcean unavailable during Azure Storage Processor forwarding and during OTA Firmware Processor preparation; verify both fail without a visible caller-facing error (Azure capture) or with a FAILED firmware status (firmware), per each surface's own failure-handling section.
- Cross-check the unified deprecation-flag matrix above against the independent per-surface tables in [F08](./feature-aws-message-routing-rules.md) and [F06](./feature-firmware-ota-updates.md) whenever any of those documents is updated, since this document's matrix is derived from the same shared validation logic and must not drift from them.

### Telemetry Archival and File Storage Export Regression Hotspots

- The Azure Storage Processor's path-based (rather than route-record-based) determination of File Service vs. DataOcean target.
- The update-only "File Service → DataOcean" block applying identically to rules and routes, but not existing for firmware (since firmware has no update).
- File Service precedence at both AWS archival-forwarding time and firmware HTTP-expiry-URL-selection time.
- This entire migration's validation matrix and forwarding precedence rules having no counterpart in platform documentation, meaning documentation drift here is undetectable except through direct code re-verification.

## Related Knowledge Base Documents

- [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md)
- [Firmware Management and OTA Updates (F06)](./feature-firmware-ota-updates.md)
- [Azure Routes and Event Hubs (F09)](./feature-azure-routes-event-hubs.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
