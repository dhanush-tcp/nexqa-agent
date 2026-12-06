---
id: feature-device-activation-lifecycle
title: Trimble IoT Device Activation and Lifecycle
category: feature
domain: provisioning
services:
  - IoT Control Plane API
  - Rollback Handler
  - Azure LifeCycle Event Processor
  - Events Listener
  - Disaster Resource Manager
  - Certificate Due Manager
status: draft
last_updated: 2026-12-05
tags:
  - device-activation
  - device-lifecycle
  - x509-certificate
  - multi-group
  - serial-number
  - connection-state
  - rollback
  - disaster-recovery
  - aws
  - azure
---

# Trimble IoT Device Activation and Lifecycle

## Device Activation and Lifecycle Overview and Scope

Device activation registers a device that already exists in IAM (or legacy Profiles) with the Trimble IoT Platform under an activated [Device Group](./feature-device-group-lifecycle.md). Activation binds the device's X.509 certificate to a cloud identity: an AWS IoT thing and certificate, or an Azure IoT Hub device identity authenticated by thumbprint. The group's region decides the cloud.

- **In scope:** device activation, multi-group activation (AWS), get, list, search by serial number, update (certificate rotation and active toggle), delete and dissociation, Azure connection-state tracking, deletion driven by Profiles events, internal device lookup, and on-failure rollback.
- **Out of scope (linked):** MQTT connection authorization and custom policies ([Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)), bootstrap provisioning and rotation ([Bootstrap and Certificate Rotation](./feature-bootstrap-certificate-rotation.md)), permission rules ([Resource Authorization and IAM Migration](./feature-resource-authorization.md)), certificate expiry notifications (Certificate Due Manager, see [Services and Components](../foundation/services-and-components.md)), and legacy device APIs.

## Device Activation and Lifecycle Actors and Dependencies

| Actor / Service / Feature | Role in Device Activation and Lifecycle | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Integrating application or device token | Activates, reads, updates and deletes devices. | — |
| IAM / Profiles | Source of truth for device identity, the registered certificate thumbprint and (in IAM) group association. | Activation and certificate change fail validation. |
| [Device Group Lifecycle](./feature-device-group-lifecycle.md) | The group must be activated. It supplies the region, cloud, hub and delivery type. | Activation fails with "DeviceGroup not found" (HTTP 400). |
| [Resource Authorization and IAM Migration](./feature-resource-authorization.md) | Checks group- or device-scoped permissions, including the group context for multi-group devices. | HTTP 403. |
| AWS IoT Core | Registers the certificate (without a CA), the thing, thing-group membership and the principal attachment. | AWS activation fails and rollback is queued. |
| Azure IoT Hub | Creates the device identity with a thumbprint on the group's hub. | Azure activation fails and rollback is queued. |
| Rollback Handler | Runs the compensating steps after a partial failure ([Events and Async Workflows](../foundation/events-and-async-workflows.md)). | Orphaned cloud identities or records. |
| Azure LifeCycle Event Processor | Updates the connection state and timestamps of Azure devices from IoT Hub connect and disconnect logs. | Azure connection state goes stale. Device operations are unaffected. |
| Events Listener | Deletes the IoT device when its Profiles device is deleted. | The IoT device stays after the Profiles delete. |
| Disaster Resource Manager | Replicates device records and relations to the DR region. | The DR region lacks the device. |
| Certificate Due Manager | Triggered by device record changes, it schedules certificate expiry notices. | Expiry notices are missed. |
| [Bootstrap and Certificate Rotation](./feature-bootstrap-certificate-rotation.md), [Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md), [Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md) | Consume the activated device and its certificate. | — |

## Device Activation and Lifecycle Functional Capabilities

- **Activate a device in a group** (Synchronous; AWS and Azure). Returns HTTP 201 with the device and its group.
- **Activate an existing device in another group** (multi-group; Synchronous; AWS only; behind a feature flag).
- **Get a device** (Synchronous; AWS and Azure). A group ID is required if the device belongs to more than one group.
- **List devices** (Synchronous; AWS and Azure). Lists the devices in one group, or all devices owned by the calling application. Page sizes 1–100 with bookmark paging.
- **Search a device by serial number within a group** (Synchronous; AWS and Azure).
- **Update a device's certificate and/or active state** (Synchronous; AWS and Azure).
- **Delete or dissociate a device** (Synchronous; AWS and Azure). On AWS, removing a multi-group device from one group dissociates it from that group only.
- **Track connection state** (Asynchronous; Azure only). Connected or disconnected, with last-connected and last-disconnected times.
- **Delete devices when Profiles deletes them** (Asynchronous; AWS and Azure). Done by the Events Listener.
- **Internal device lookup** (Synchronous; AWS and Azure). Returns certificate details and connection timestamps to authorized internal callers.

## Device Activation and Lifecycle Business Rules, Limits, and State Transitions

### Device Activation Validations

| Rule | Outcome on violation |
| --- | --- |
| A group ID is given and the group is activated in IoT | HTTP 400 |
| The device profile ID is a valid GUID | HTTP 400 |
| The certificate is a PEM X.509 of 1–65,536 characters with BEGIN and END markers | HTTP 400 |
| The certificate has not expired | HTTP 400 |
| The certificate thumbprint is not used by another device in the same region | HTTP 409 "The certificate already exists" |
| Serial number (preferred, or taken from IAM/Profiles): 1–50 characters from letters, digits, `:`, `_` and `-` | HTTP 400 |
| IAM device: exists in IAM, IAM holds a certificate with a matching thumbprint, and the device is associated with the target group in IAM | HTTP 400 ("thumbprint not found" or "not associated to group") |
| Profiles device: not deleted and has a matching certificate fingerprint | HTTP 400 |
| The device is not already activated (single-group path) | HTTP 409 "already activated" |

- When the IAM lookup-fallback flag is on, IAM not-found, thumbprint or association failures fall back to Profiles.
- **Serial-number uniqueness is not enforced** by modern activation on either cloud. Two devices in the same group can share a serial number. This contradicts the foundation docs and Platform-KB. `[Requires Clarification: whether serial numbers must be unique within a group]`
- Platform-KB: for devices created in Profiles, wait until the Profiles request reports complete before activating. Otherwise activation can fail with an unexpected Forbidden error. The check does not apply to IAM-created devices.

### Device Multi-Group Activation Rules (AWS Only)

| Rule | Outcome on violation |
| --- | --- |
| The multi-group feature flag is on **and** the device's origin is IAM | Otherwise HTTP 409 "already activated" |
| The device has no custom policy | HTTP 400 |
| The target group is in the same region as the device | HTTP 400 |
| The submitted certificate matches the device's existing certificate | HTTP 400 |
| The device is not already in the target group | HTTP 409 "already activated in this group" |
| The group count is below the configured maximum (base configuration default: 2) | HTTP 400 "maximum number of allowed group associations" |

- Azure never supports multi-group: an existing device always returns HTTP 409.
- Platform-KB (multi-group release): devices under one physical device can be activated in different groups, but **not** in the same group. Background processors fan lifecycle, error and certificate events out to every group the device belongs to, and the Custom Authorizer grants the union of the groups' policies ([Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)).
- `[Requires Clarification: per-environment state of the multi-group flag and the maximum groups per device; code defaults are flag off and 2]`

### Device Group-Context Rules for Multi-Group Devices

| Operation | Device in one group | Device in more than one group |
| --- | --- | --- |
| Get | The group ID is optional; if given, it must be the device's group (otherwise HTTP 403) | A group ID is required (otherwise HTTP 400) |
| Update | Allowed | Rejected (HTTP 400 "Modification is not allowed…") |
| Delete | Full delete | A group ID is required; AWS dissociates the device from that group only |

### Device Active State and Connection State

- **Active state** is set at activation (default active) and changed by update. On AWS it is the status of the IoT certificate (ACTIVE or INACTIVE). On Azure it is the status of the hub device identity (enabled or disabled).
- **On update, an omitted active value is treated as active.** An update sent only to rotate the certificate therefore re-activates a deactivated device.
- **Connection state** (Connected or Disconnected, with a timestamp) is kept and returned **only for Azure devices**. AWS connection events go to the group's lifecycle delivery endpoint ([Device Group Lifecycle](./feature-device-group-lifecycle.md)).

## Device Activation and Lifecycle End-to-End Workflows

### AWS Device Activation Workflow

1. The caller sends the device ID, group ID, certificate (PEM), an optional preferred serial number and the active flag.
2. The IoT Control Plane API loads the group, checks permissions (Activate on the group for IAM groups, otherwise Update on the device) and selects AWS from the group's region.
3. The API runs the activation validations above against IAM or Profiles.
4. The API registers the certificate in AWS IoT Core without a CA, as ACTIVE or INACTIVE according to the active flag.
5. The API registers the thing in the group's thing group with the certificate attached and the group and delivery attributes set. Policies are inherited from the group.
6. The API saves the device record, then the device-to-group relation. The relation is a separate, non-atomic write ([Data Model](../foundation/data-model-and-persistence.md)).
7. The caller gets HTTP 201. Later, the Disaster Resource Manager replicates the device and the Certificate Due Manager schedules expiry notices.
8. **On failure**, the error is returned and the Rollback Handler runs the compensating steps in reverse: delete the relation, delete the record, detach and deactivate the certificate, delete the thing, delete the certificate.

### AWS Multi-Group Device Activation Workflow

1. The caller activates an existing IAM device in a second group in the same region, using the same certificate.
2. The API checks the multi-group rules, the IAM association with the new group, certificate expiry and the group-count limit.
3. The API adds the thing to the new thing group, then saves the new relation.
4. The caller gets HTTP 201. **On failure**, compensation removes the relation and the thing-group membership.

### Azure Device Activation Workflow

1. Same request as on AWS. The target group's region is `azure-us`.
2. The API returns HTTP 409 if the device already exists. Otherwise it runs the IAM/Profiles certificate checks, the expiry and thumbprint-uniqueness checks, and serial format validation.
3. The API creates the device identity on the group's IoT Hub, authenticated by certificate thumbprint, with the requested status.
4. The API saves the device record and the device-to-group relation, then returns HTTP 201.
5. **On failure**, compensation deletes the hub device, the record and the relation.

### Device Certificate Rotation and Active Toggle Workflow

1. The caller sends a new certificate and/or an active value. An omitted certificate keeps the current one; an omitted active value means active.
2. Multi-group devices are rejected (HTTP 400).
3. **Certificate change:** the API validates the new certificate against IAM/Profiles, expiry and regional uniqueness.
   - **AWS:** register the new certificate with the requested status, attach the device's custom policy (if any) and the thing, then deactivate the old certificate, detach it and delete it. A separate active toggle is not run.
   - **Azure:** update the device identity's thumbprint and status.
4. **Active-only change:** AWS sets the certificate status; Azure updates the identity's status.
5. The caller gets HTTP 200. **On failure**, AWS compensation restores the old certificate binding.
6. Device-initiated rotation through bootstrap is covered in [Bootstrap and Certificate Rotation](./feature-bootstrap-certificate-rotation.md).

### Device Deletion and Reprovisioning Workflow

1. The caller asks to delete a device, giving a group ID if the device belongs to more than one group.
2. **AWS multi-group device:** remove the thing from that thing group and delete that relation. The thing, certificate and record stay.
3. **AWS full delete:** deactivate the certificate, detach it, detach and delete any custom policy, delete the thing and certificate, then delete the record and relation.
4. **Azure:** delete the hub device, the record and the relation.
5. The caller gets HTTP 204. The Disaster Resource Manager propagates the delete.
6. Platform-KB reprovisioning order: delete the IoT device, then the bootstrap configuration (if used), then the IAM or Profiles device.

### Azure Device Connection-State Tracking Workflow

1. IoT Hub sends connect and disconnect diagnostic logs to an Event Hub.
2. The Azure LifeCycle Event Processor consumes them, ignoring other operations.
3. It finds the device by client ID. If the event is newer than the stored timestamp, it sets Connected or Disconnected and the matching last-connected or last-disconnected time. Older (out-of-order) events are ignored.
4. Errors are logged only. Offsets are auto-committed, so a failed event is not retried.

### Device Deletion from a Profiles Event Workflow

1. Profiles publishes a device delete event through the Trimble Event Service. The Events Listener ignores every other event type.
2. The Events Listener takes the device ID from the event and calls the IoT device delete (modern or legacy) without a group ID.
3. Failures are logged and not retried. A multi-group device is rejected because a group ID is required. `[Requires Clarification: expected handling of multi-group devices and failed deletes]`

## Device Activation and Lifecycle Failure Handling, Rollback, and Disaster Recovery Behaviour

- **Rollback:** AWS and Azure device workflows have real compensating steps, run asynchronously by the Rollback Handler after the error is returned. They can be delayed, so a quick retry can hit a conflict (HTTP 409 "certificate already exists") until rollback completes. Unfinished compensation goes to the rollback dead-letter queue ([Events and Async Workflows](../foundation/events-and-async-workflows.md)).
- **Non-atomic relations:** If the record is saved but the relation write fails, rollback is needed for consistency. Until it runs, the device appears to have no group: Get returns HTTP 403 and the device is missing from group lists.
- **Connection-state loss (Azure):** There is no dead-letter queue for the processor, and whole-record saves without locking can overwrite concurrent API updates. `[Requires Clarification: whether lost connection-state events and concurrent overwrites are acceptable]`
- **DR:** Core DR blocks device activation, update and delete with HTTP 403 "Not allowed to perform this action in disaster mode". Message-flow DR blocks them only for the affected region. Get, list, search and internal lookup keep working. In replication mode, rollback is skipped ([Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)).

## Device Activation and Lifecycle Runtime and Environment Behaviour

- **Completion model:** Activation, update and delete finish synchronously. Rollback, DR replication, connection-state tracking, Profiles-event deletion and expiry scheduling happen later.
- **Search by serial number:** checks IAM first (the device must be associated with the group in both IAM and IoT), then Profiles (fallback or Profiles origin), then the IoT store by serial or legacy naming. The IoT store index is eventually consistent, so a just-activated device may not be found yet.
- **Owner-scoped list:** Without a group ID, the list returns devices owned by the calling application. `[Requires Clarification: whether owner scoping should be per account rather than per application]`
- **Internal lookup:** checks that the device exists before authorizing, so a missing device returns HTTP 404 even to an unauthorized caller. `[Requires Clarification: whether returning 404 before authorization is acceptable]`
- **Unknowns:** `[Requires Clarification: gateway rate limits on device operations]`, `[Requires Clarification: rollback retry count and delay in production]`.

## Device Activation and Lifecycle QA Considerations

### Device Activation and Lifecycle Positive Scenarios

- Activate IAM and Profiles devices on AWS and Azure, as active and as inactive. Check the certificate or identity status.
- Rotate the certificate on each cloud. Check that the old certificate is deleted (AWS) or the thumbprint replaced (Azure), and that MQTT connects with the new certificate.
- Activate an IAM device in two groups (flag on). Get with each group ID. Delete from one group, then check the other association survives.
- Search by serial number within a group. On Azure, connect and disconnect a device, then check the connection state and timestamps.

### Device Activation and Lifecycle Negative Scenarios

- An unactivated group, an expired certificate, a malformed PEM, a certificate already used in the region (409), a thumbprint mismatch with IAM, or a device not associated with the group in IAM.
- Re-activate on Azure (409). Multi-group activation with the flag off, a Profiles origin, a custom policy, a different region, a different certificate, the same group, or over the limit.
- On a multi-group device: get without a group ID (400), update (400), or delete without a group ID (400). Get with a group the device is not in (403).
- Device operations during Core DR (403).

### Device Activation and Lifecycle Boundary Scenarios

- Serial numbers of 50 and 51 characters. Certificates of 65,536 and 65,537 characters. Page sizes of 0, 1, 100 and 101.
- A certificate that expires minutes after activation. The group count exactly at the maximum.

### Device Activation and Lifecycle Integration and Asynchronous Scenarios

- Inject a failure after the AWS certificate registration. Check the Rollback Handler cleans up and a later retry succeeds.
- Delete a device in Profiles. Check the Events Listener removes it from IoT, including the multi-group case.
- Send out-of-order Azure connect and disconnect events. Check the newer state wins.
- Check DR replication of devices and relations, and Certificate Due Manager scheduling after activation or rotation.

### Device Activation and Lifecycle Regression Hotspots

- An omitted active value re-activates the device on update.
- No serial-number uniqueness check.
- Non-atomic writes of the record and relation.
- Group-context enforcement for multi-group devices.
- The Azure connection-state processor overwriting records.

## Device Activation and Lifecycle Items Requiring Clarification

- `[Requires Clarification: whether serial numbers must be unique within a group]`
- `[Requires Clarification: per-environment state of the multi-group flag and the maximum groups per device; code defaults are flag off and 2]`
- `[Requires Clarification: expected handling of multi-group devices and failed deletes]`
- `[Requires Clarification: whether lost connection-state events and concurrent overwrites are acceptable]`
- `[Requires Clarification: whether owner scoping should be per account rather than per application]`
- `[Requires Clarification: whether returning 404 before authorization is acceptable]`
- `[Requires Clarification: gateway rate limits on device operations]`
- `[Requires Clarification: rollback retry count and delay in production]`

## Related Knowledge Base Documents

- [IoT System Overview](../foundation/system-overview.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [Device Group Lifecycle](./feature-device-group-lifecycle.md)
- [Resource Authorization and IAM Migration](./feature-resource-authorization.md)
- [Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)
- [Bootstrap and Certificate Rotation](./feature-bootstrap-certificate-rotation.md)
- [Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md)
