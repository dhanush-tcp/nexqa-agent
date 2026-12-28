---
id: feature-firmware-ota-updates
title: Trimble IoT Firmware Management and OTA Updates (F06)
category: feature
domain: ota
services:
  - IoT Control Plane API
  - OTA Firmware Processor
  - Disaster Resource Manager
status: draft
last_updated: 2026-12-05
tags:
  - aws
  - ota
  - firmware
  - jobs
  - mqtt-stream
  - http-download
  - dataocean
  - file-service
  - disaster-recovery
---

# Trimble IoT Firmware Management and OTA Updates (F06)

## Firmware and OTA Updates Overview and Scope

Firmware Management and OTA Updates let an application register a digitally signed firmware image for a Device Group and roll it out to devices as an AWS IoT over-the-air (OTA) job.

- The application signs the firmware and uploads it to File Service, or to DataOcean (legacy), **outside the IoT platform**. It then registers the firmware by passing the download URL.
- Registration completes asynchronously. The **OTA Firmware Processor** downloads the image, stores a platform-owned copy, prepares an MQTT stream when the image is small enough, and marks the firmware SUCCESS or FAILED.
- Once the firmware reaches SUCCESS, the application creates an OTA job that targets one device or a whole group. Devices download the image over an MQTT stream or over HTTP(S).
- The application can monitor per-device job executions and cancel them.

- **Cloud scope:** AWS only. Azure has no firmware or OTA capability in this platform.
- **Regions:** The firmware and the job live in the region of the parent group, or of the target device or group.
- **Exclusions:** Device-side OTA agent behaviour and code-signing certificate management aren't covered. Archival storage migration is covered in [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md).

## Firmware and OTA Updates Actors and Dependencies

| Actor / Service / Feature | Role in Firmware and OTA Updates | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Consuming application | Signs and uploads firmware externally, registers it, and creates, monitors, cancels, and deletes jobs. | Not applicable. |
| IoT Control Plane API | Validates requests, stores firmware and job records and relations, queues firmware preparation, and creates and deletes AWS IoT jobs synchronously. | No firmware or OTA operations. |
| OTA Firmware Processor | Resolves the group through relations, downloads the image, stores the platform copy, creates the MQTT stream, copies the image to platform-managed storage, and sets the final status. | Firmware stays PENDING and jobs can't be created. |
| AWS IoT Core (Jobs and Streams) | Delivers job documents and stream blocks to devices and tracks execution states. | No rollout. |
| File Service / DataOcean | Source of the uploaded image. They also hold the platform-managed copy used for long-lived HTTP download URLs. | Preparation fails with FAILED status. HTTP jobs with an expiry can't be created. |
| TID | Supplies the platform tokens used for File Service and DataOcean calls. | Preparation and HTTP-expiry job creation fail. |
| [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md) | Owns the firmware and is the group target for jobs. | A missing group rejects registration and job creation. |
| [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md) | Device targets and group membership, including multi-group devices. | Device-target jobs fail with "target not found" or a group mismatch. |
| [Device Connectivity and MQTT Access (F04)](./feature-device-connectivity-mqtt-access.md) | Devices need MQTT access to receive job notifications and stream blocks. | Executions stay QUEUED. |
| [Resource Authorization (F03)](./feature-resource-authorization.md) | Checks group and device permissions. | Requests are denied with 403. |

## Firmware and OTA Updates Functional Capabilities

- **Register firmware for a group** from one File Service or DataOcean URL (asynchronous preparation, AWS).
- **Get firmware** and **list firmware by group**, with bookmark pagination and a page size of 1–100 (synchronous, AWS). Firmware can't be updated.
- **Delete firmware**, which removes the platform copy, the stream, the managed-storage copy, and the record (synchronous, AWS).
- **Create an OTA job** for a device or group, using MQTT stream or HTTP delivery (synchronous AWS job creation; rollout to devices is asynchronous).
- **Get a job**, and **list jobs for a firmware** with bookmark pagination and a page size of 1–100 (synchronous, AWS).
- **List executions for a job**, optionally filtered by status, with a page size of 1–100 (synchronous, AWS).
- **Get a device's execution** and **cancel a device's execution** (synchronous, AWS).
- **Delete a job** (synchronous response, but AWS completes the deletion asynchronously).

## Firmware and OTA Updates Business Rules, Limits, and State Transitions

### Firmware Registration Validations

| Rule | Verified Behaviour |
| --- | --- |
| Group | Required and must be a GUID. The group must exist. |
| Version | Required, 1–20 characters. |
| Source URL | Exactly one of a DataOcean URL or a File Service URL. Sending neither returns "Download URL is not valid", and sending both returns "Exactly one storage action supported". |
| URL format | A DataOcean URL must be a read-only regional DataOcean URL (us1, eu1, ap1, ap2). A File Service URL must match the File Service file URL pattern, which is configurable. |
| DataOcean deprecation | When the deprecation feature flag is on, a DataOcean URL is rejected ("DataOcean is deprecated…"). |
| Firmware per group | **50** by default (configurable). Registering at the limit fails with a limit-exceeded error. |
| Image size | The processor rejects a download larger than **1 GiB**, which ends in FAILED status. |

### Firmware Lifecycle States

| State | Meaning | Transitions |
| --- | --- | --- |
| PENDING | Record stored and preparation queued. | → SUCCESS or → FAILED (set by the processor). |
| IN_PROGRESS | Defined state that blocks deletion. | `[Requires Clarification: the processor never sets IN_PROGRESS; whether any path does]` |
| SUCCESS | Platform copy, managed copy, and (if the image is 16 MiB or smaller) MQTT stream all exist. | Can be used by jobs. Can be deleted when no job references it. |
| FAILED | Preparation failed. Partial platform resources are cleaned up. | Can be deleted. Can't be used by jobs. |

- **Delete guards:** Deletion is blocked while the firmware is PENDING or IN_PROGRESS ("Cannot delete the Firmware while upload IN_PROGRESS/PENDING"). It is also blocked while any OTA job record references the firmware ("has associated OTA update job").

### OTA Job Creation Validations

| Rule | Verified Behaviour |
| --- | --- |
| Target | Target type must be Device or Group, and the target ID must be a GUID that exists ("The target is not found"). |
| Firmware status | Must be SUCCESS. Otherwise the error is "Firmware upload is <status>". |
| Shared group | Group target: the firmware must belong to that group. Device target: the firmware's group must be one of the device's groups, which supports multi-group devices. A mismatch returns "Firmware belongs to a different group". |
| Empty group | A group target with no devices is rejected ("Group has 0 devices"). |
| Transfer protocol | Exactly one protocol, MQTT or HTTP. |
| Size by protocol | MQTT: image of **16 MiB or less**. HTTP: image of **1 GiB or less**. |
| Code signing | RSA requires SHA-1. ECDSA accepts SHA-1 or SHA-256. The signature must be Base64. The certificate name and target file name are required. |
| Download URL expiry | Optional, **1–7 days**, and **HTTP only**. With DataOcean deprecation on, an HTTP job with an expiry is rejected for firmware whose managed copy is in DataOcean. |
| Description | Optional. Control characters aren't allowed. |

### OTA Job Execution States and Rules

- **Job record states:** A successful create stores CREATE_COMPLETE. Delete is allowed only from CREATE_COMPLETE or CREATE_FAILED.
- **Device execution states:** QUEUED → IN_PROGRESS → SUCCEEDED, FAILED, REJECTED, TIMED_OUT, CANCELED, or REMOVED. The list filter accepts these values.
- **Execution queries:** Getting or cancelling an execution requires the job to be CREATE_COMPLETE, and the device must be the job target or a member of the target group.
- **Cancel rules:** The request status must be CANCELED (status details are optional). Only QUEUED or IN_PROGRESS executions can be cancelled; any other state is rejected.
- **Job delete rule:** The AWS job must be **COMPLETED**, or **IN_PROGRESS with every execution still QUEUED**. Any started or finished execution blocks deletion ("cannot be deleted").
- **Concurrent deletions:** AWS allows at most **10** jobs in deletion at the same time. Beyond that, deletes fail with a limit error. See [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md).

## Firmware and OTA Updates End-to-End Workflows

### Firmware Registration and Preparation Workflow

1. The application signs the firmware and uploads it to File Service (or DataOcean, legacy), then gets a download URL.
2. The application asks to register the firmware with a group ID, version, and URL. The API requires Update permission on the group (Create if the group isn't yet in IAM; see [F03](./feature-resource-authorization.md)).
3. The API validates the request, checks the group and the 50-firmware limit, saves the firmware record (**PENDING**) and the firmware-to-group relation, and queues a preparation message.
4. The caller receives **201** with status PENDING. Preparation continues asynchronously.
5. The OTA Firmware Processor resolves the group **from the relations store**, not from the message, which supports multi-group changes. If the relation is missing, processing throws and the message is retried.
6. The processor downloads the image (rejecting anything over 1 GiB) and stores the platform copy. If the image is 16 MiB or smaller, it creates an MQTT stream.
7. The processor copies the image to platform-managed storage: a platform File Service folder when the source was File Service, or DataOcean otherwise. When DataOcean is deprecated, this step fails.
8. The processor sets the status to **SUCCESS** if every step succeeded, otherwise **FAILED**. On failure, it deletes the platform copy and the stream; the managed-storage copy isn't cleaned up.
9. The application polls the firmware until the status is SUCCESS or FAILED.

### OTA Job Creation and Rollout Workflow

1. The application asks to create an OTA job for a device or group, giving the firmware, protocol, code signing details, target file name, and optional expiry. Permission check: device target needs Update on devices in the device's groups; group target needs Update on the group.
2. The API runs the validations above. For older firmware without a stream, an MQTT job creates the stream at this point.
3. The API builds the job document:
   - **MQTT:** references the firmware stream.
   - **HTTP without expiry:** AWS generates a presigned URL to the platform copy when the device fetches the job. The default configuration gives it 1 hour of validity.
   - **HTTP with expiry:** a File Service or DataOcean download URL valid for N days. The job is scheduled to end after N days and force-cancels outstanding executions at that point.
4. The API creates the AWS IoT job **synchronously**, then saves the job record and the job-to-firmware and job-to-target relations. The caller receives **201** with status CREATE_COMPLETE.
5. Devices receive the job over MQTT, download the image, and report execution states asynchronously. The application tracks progress by listing or getting executions.
   - **Device prerequisite (platform documentation):** To receive OTA notifications, the device subscribes to its AWS IoT job notification topics (notify, notify-next, and the start-next accepted and rejected responses). An online device receives a notify-next message with a QUEUED execution as soon as the job is created. `[Requires Clarification: expected notification behaviour for a device that is offline when the job is created]`
   - Platform documentation recommends signing the firmware with the device certificate key.
6. **On failure:** Job creation has **no rollback compensation**. If a record or relation write fails after the AWS job exists, the AWS job is orphaned.

### OTA Job Cancellation and Deletion Workflows

1. **Cancel a device execution:** After a permission check on the target (the code checks Read permission; see the clarification items) and the association check, the API cancels the execution if it is QUEUED or IN_PROGRESS. The caller receives 200.
2. **Delete a job:** After a Delete permission check on the target and the state checks, the API asks AWS to delete the job. AWS **starts** the deletion and returns success. The API then removes the job record and relations immediately and returns **204**.
3. AWS keeps removing executions asynchronously (minutes for jobs with many devices). During that time a get returns **404**, the firmware no longer counts as referenced (so it can be deleted early), and further concurrent deletes can hit the 10-job deletion limit. This is accepted behaviour for API v2.1 under an architecture decision record. See [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md).

### Firmware Deletion Workflow

1. After the permission check, the API checks the state and job-reference guards and resolves the group relation.
2. For SUCCESS firmware, the API deletes the platform copy, the MQTT stream, and the managed-storage copy (File Service or DataOcean), then the record and the relation. The caller receives 204.
3. These steps have no compensation. A failure partway through can leave some resources deleted while the record remains.

## Firmware and OTA Updates Failure Handling, Rollback, and Disaster Recovery Behaviour

- **No orchestrated rollback:** Firmware registration, firmware deletion, job creation, and job deletion run as sequential writes without compensation records. The Rollback Handler isn't involved.
- **Stuck PENDING:** If the preparation message is never processed (for example, it fails to queue after the record is saved, or relation resolution keeps failing), the firmware stays PENDING and **can't be deleted** through the API. `[Requires Clarification: recovery procedure for stuck PENDING firmware]`
- **Preparation failure:** The status becomes FAILED. Partial cleanup removes the platform copy and the stream; the managed-storage copy can remain.
- **Dead-letter handling:** `[Requires Clarification: retry count and dead-letter queue for the firmware preparation queue]`
- **DR blocking:** In Core DR mode, every firmware and OTA write returns **403** (register, delete, job create, job delete, and cancel execution). In message-flow DR mode, writes are blocked only for impacted regions. Get and list operations remain available.
- **DR replication:** The Disaster Resource Manager does **not** replicate firmware or OTA job records to the paired region, so firmware and jobs don't exist in the DR region after failover.

## Firmware and OTA Updates Runtime and Environment Behaviour

- **Completion model:** Registration returns PENDING and completes asynchronously in the OTA Firmware Processor. Job creation is synchronous with AWS, while device rollout is asynchronous. Job deletion returns 204 while AWS completes the deletion asynchronously.
- **Delivery channels:** MQTT stream blocks (for images of 16 MiB or less) or HTTP(S) download through a 1-hour AWS presigned URL or a managed-storage URL valid for 1–7 days.
- **Duplicates:** The preparation queue is at-least-once with no deduplication. A duplicate message re-runs preparation and creates a new stream. `[Requires Clarification: whether duplicate preparation leaves orphaned streams]`
- **Feature-flag behaviour:** The DataOcean deprecation flag blocks DataOcean registration URLs, DataOcean managed-copy preparation, and HTTP-expiry jobs on DataOcean-backed firmware.
- **Configurable values:** The firmware limit (50), the MQTT and HTTP size limits, the presigned URL lifetime (3,600 seconds), and the File Service URL pattern `[Requires Clarification: per-environment production values]`.
- **Latency:** `[Requires Clarification: firmware preparation latency SLO]`

## Firmware and OTA Updates QA Considerations

### Firmware and OTA Updates Positive Scenarios

- Register a File Service URL and poll until the status goes from PENDING to SUCCESS. Verify a stream exists when the image is 16 MiB or less.
- Create an MQTT job for a device and an HTTP job for a group. Track executions through QUEUED, IN_PROGRESS, and SUCCEEDED.
- Create an HTTP job with a 7-day expiry and verify the job's scheduled end.
- Device target in two groups: verify firmware from either group is accepted.

### Firmware and OTA Updates Negative Scenarios

- Both URLs, neither URL, a malformed URL, or a version longer than 20 characters.
- A DataOcean URL with deprecation on.
- A job on PENDING or FAILED firmware, on firmware from another group, on an empty group, with two protocols, with RSA and SHA-256, with a non-Base64 signature, or with an expiry on an MQTT job.
- Deleting PENDING firmware or firmware referenced by a job. Cancelling a SUCCEEDED execution. Cancelling with a status other than CANCELED. Querying an execution for a device that isn't in the target.
- Deleting a job with a started execution.

### Firmware and OTA Updates Boundary Scenarios

- The 50th and 51st firmware in a group.
- Images of exactly 16 MiB and 16 MiB + 1 byte on an MQTT job. An image over 1 GiB during preparation.
- Expiry of 0, 1, 7, and 8 days. Page sizes of 0, 1, 100, and 101.
- 11 concurrent deletions of large jobs.

### Firmware and OTA Updates Integration and Asynchronous Scenarios

- Delete a job, then immediately get it (expect 404) and delete its firmware (it unlocks early). Verify AWS is still deleting the job.
- Change the device's group membership between registration and job creation.
- Make File Service unavailable during preparation and expect FAILED.
- Verify writes return 403 in DR mode and that firmware is missing in the DR region.

### Firmware and OTA Updates Regression Hotspots

- No compensation on job creation or firmware writes, leading to orphaned AWS jobs or stuck PENDING firmware.
- The early firmware unlock after job deletion.
- The deprecation flag affects three different paths.
- Multi-group firmware matching.
- Stream creation at job time for older firmware.

## Firmware and OTA Updates Items Requiring Clarification

- [Requires Clarification: whether any path sets firmware status IN_PROGRESS; the processor goes directly from PENDING to SUCCESS or FAILED]
- [Requires Clarification: recovery procedure for firmware stuck in PENDING, which cannot be deleted]
- [Requires Clarification: retry count and dead-letter queue for the firmware preparation queue]
- [Requires Clarification: whether duplicate preparation messages leave orphaned MQTT streams]
- [Requires Clarification: cancelling a device execution checks only Read permission on the target; confirm whether this is intended]
- [Requires Clarification: per-environment values for the firmware limit, size limits, presigned URL lifetime, and File Service URL pattern]
- [Requires Clarification: firmware preparation latency SLO]
- [Requires Clarification: cleanup of orphaned AWS jobs when record or relation writes fail after job creation]

## Related Knowledge Base Documents

- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md)
- [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md)
- [Resource Authorization and IAM Migration (F03)](./feature-resource-authorization.md)
- [Device Connectivity and MQTT Access Control (F04)](./feature-device-connectivity-mqtt-access.md)
- [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md)
