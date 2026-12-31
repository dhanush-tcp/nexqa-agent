---
id: feature-device-state-management
title: Trimble IoT Device State Management (F12) - AWS Shadows and Azure Device Twins
category: feature
domain: iot
services:
 - IoT Control Plane API
 - System Topic Message Processor
 - License Events Processor
status: draft
last_updated: 2026-12-28
tags:
 - device-state
 - shadow
 - classic-shadow
 - named-shadow
 - device-twin
 - multi-group
 - reserved-shadow
 - platform-license-notification
 - platform-device-block
 - aws
 - azure
---

# Trimble IoT Device State Management (F12) - AWS Shadows and Azure Device Twins

## Device State Management Overview and Scope

Device State Management lets a caller hold and exchange a desired/reported state document for a device without the device needing to be online. On AWS this is the **AWS IoT Device Shadow** service; on Azure it is the **Azure IoT Hub Device Twin**. Both expose desired-state write and reported-state read through the IoT Control Plane API rather than through AWS or Azure SDKs directly.

- **In scope:** AWS classic (unnamed) shadow get/update/delete, AWS named shadow get/update/delete, AWS named-shadow listing for a thing, shadow-group context for multi-group devices, the two reserved platform shadows (`platform-license-notification` and `platform-device-block`) and their schema validation and restricted write access, and Azure device twin get/update/delete.
- **Cloud scope:** AWS (shadows) and Azure (device twin). The two models are not equivalent: AWS supports an unlimited number of named shadows plus one classic shadow per thing; Azure has exactly one twin per device with `desired` and `reported` property sections.
- **Regions:** Follows the device's own region/cloud. A device twin request against a device in a non-Azure region is rejected; a shadow request is only meaningful for AWS-region devices (addressed by AWS IoT Core, keyed by the device's region).
- **Exclusions (linked):** Device-to-shadow MQTT delivery of connect/disconnect/subscription events is [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) territory only insofar as system topics are concerned; this document covers the request/response shadow and twin API, not general MQTT connectivity ([Device Connectivity and MQTT Access Control (F04)](./feature-device-connectivity-mqtt-access.md)). Telemetry-driven Last-Known-State (a separate, schema-validated per-leaf merge store) is covered in [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md) and is **not** the same mechanism as a shadow or twin. License event generation and its full business rules belong to [Platform License Event Notifications (F17)](./feature-platform-license-event-notifications.md); this document only covers the shadow write/read contract that F17 depends on. Device-block notification generation belongs to **Device Block/Unblock Notification (F23)** (not yet documented in this Knowledge Base); this document only covers the reserved shadow contract that F23 writes to.
- **Discovery note:** Azure device twin **delete** is implemented in the Control Plane API but is **not described in the platform's published documentation** (verified in code, absent from platform docs/foundation docs). Treat its exact semantics (see Business Rules below) as something to validate carefully in test, since it is not an officially documented contract.

## Device State Management Impacted Services and Components

| Actor / Service / Feature | Role in Device State Management | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Consuming application or platform service | Reads, writes, and deletes shadows or twins; lists named shadows. | Not applicable. |
| IoT Control Plane API | Validates shadow/twin requests, resolves the device's group(s) and region/hub, enforces reserved-shadow schema and write-access rules, and calls AWS IoT Data Plane or Azure IoT Hub. | No shadow/twin read or write. |
| AWS IoT Core (Device Shadow service) | Stores and serves classic and named shadow documents per thing, keyed by the thing's region. | Shadow get/update/delete/list fail. |
| Azure IoT Hub | Stores and serves the device twin document per device, on the hub tied to the device's group. | Twin get/update/delete fail. |
| [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md) | Supplies the device record (region, cloud, client ID) and its device-to-group relation(s) that this feature resolves before every shadow or twin call. | A device not found, or with no group relation, fails shadow/twin requests with "not found" instead of reaching the cloud call. |
| [Resource Authorization (F03)](./feature-resource-authorization.md) | Decides, per request, whether the caller needs Topics/Publish, Groups/Read-or-the-requested-action, or one of the two reserved-shadow fallback permissions (Licenses/Assign, Devices/NotifyStatus). | Wrong-permission callers are denied with 403; a permission-map regression can over- or under-grant reserved-shadow writes. |
| [Platform License Event Notifications (F17)](./feature-platform-license-event-notifications.md) | The privileged license-events service admin writes the `platform-license-notification` named shadow through this feature's update endpoint. Full license business logic is documented in F17. | License notifications never reach the device's shadow. |
| **Device Block/Unblock Notification (F23)** (P2, not yet documented) | The privileged device-block consumer admin writes the `platform-device-block` named shadow through this feature's update endpoint. | Block/unblock notifications never reach the device's shadow. |
| System Topic Message Processor | Not part of the request path. Separately consumes AWS IoT Core's shadow system-topic events (device-initiated shadow updates/deltas) and fans them out to the owning group's lifecycle delivery endpoint so consuming applications can observe shadow activity; see [System Event and Error Notifications (F14)](./feature-system-event-error-notifications.md) and [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md). | Applications stop seeing shadow-change notifications, but shadow reads/writes through the Control Plane API are unaffected. |

## Device State Management API Contracts and Inputs

### AWS Shadow Endpoints

| Method | Path | Purpose | Authorization | Key Inputs | Success | Key Error Statuses |
| --- | --- | --- | --- | --- | --- | --- |
| `PUT` | `iot/v2.1/shadow/{clientId}` | Create/update the classic shadow (no `name`) or a named shadow (`name` query parameter). | See Permission Resolution below. | `clientId` (route), `name` (query, optional), shadow document (body). | 201 with the AWS update response (including the new shadow version). | 400 (validation, including multi-group-without-name and reserved-document-schema failures), 401, 403, 404 (device not found), 409, 500. |
| `GET` | `iot/v2.1/shadow/{clientId}` | Read the classic shadow (no `name`) or a named shadow (`name` query parameter). | See Permission Resolution below. | `clientId` (route), `name` (query, optional). | 200 with the shadow document. | 400, 401, 403, 404, 500. |
| `DELETE` | `iot/v2.1/shadow/{clientId}` | Delete the classic shadow (no `name`) or a named shadow (`name` query parameter). | See Permission Resolution below. | `clientId` (route), `name` (query, optional). | 204. | 400, 401, 403, 404, 500. |
| `GET` | `iot/v2.1/shadow/list/{clientId}` | List the names of all named shadows registered for a thing, paginated. | Read on Groups, or Publish on Topics for IAM-origin groups. | `clientId` (route), `nextToken` (query, optional), `pageSize` (query, default 20). | 200 with the shadow name list and a `nextToken` bookmark. | 400, 401, 403, 404, 500. |

### Azure Device Twin Endpoints

| Method | Path | Purpose | Authorization | Key Inputs | Success | Key Error Statuses |
| --- | --- | --- | --- | --- | --- | --- |
| `PUT` | `iot/v2.1/devices/{deviceId}/device_twin` | Update the twin's desired properties. | Publish on Topics (IAM-origin group) or Update on Devices (Profiles-origin group). | `deviceId` (route), `Desired` properties (body). | 200 with the twin's `Desired` and `Reported` sections. | 400 (missing/invalid `Desired`, device not on a supported Azure region), 403, 404, 405 (device's region doesn't support Azure), 409, 500. |
| `GET` | `iot/v2.1/devices/{deviceId}/device_twin` | Read the current twin document. | Publish on Topics (IAM-origin group) or Read on Devices (Profiles-origin group). | `deviceId` (route). | 200 with the twin's `Desired` and `Reported` sections. | 400, 403, 404, 405, 500. |
| `DELETE` | `iot/v2.1/devices/{deviceId}/device_twin` | **Discovery note (VC):** Resets the twin's desired properties to an empty document (an Azure twin "replace" with no desired payload), using an optimistic-concurrency `ETag` read-then-replace. This is **not a published platform capability** — verify behavior in test before relying on it as a true delete. | Publish on Topics (IAM-origin group) or Delete on Devices (Profiles-origin group). | `deviceId` (route). | 204. | 400, 403, 404, 405, 500. |

### Reserved Shadow Permission Resolution (AWS)

The Control Plane API resolves the authorization action/permission for shadow get/update/delete dynamically, based on the group's IAM-or-Profiles origin and whether `name` is a reserved platform shadow name:

| Group Origin | Requested Shadow Name | Resolved Action/Permission |
| --- | --- | --- |
| IAM | `platform-license-notification` | **Assign** on **Licenses** (checked against the IoT application, allowing cross-account writes by the license-events service admin). |
| IAM | `platform-device-block` | **NotifyStatus** on **Devices** (checked against the IoT application, allowing cross-account writes by the device-block consumer admin). |
| IAM | Any other shadow (classic or named) | **Publish** on **Topics** (checked against the device's group(s)). |
| Profiles | Any shadow | The originally-requested action (`Read`, `Update`, or `Delete`) on **Groups**. No reserved-shadow fallback on Profiles-origin groups. |

On `GET`, the API first attempts the IAM Publish/Topics check; if that is denied and the shadow name is one of the two reserved names, it retries once with the matching Licenses/Assign or Devices/NotifyStatus fallback before failing with 403. See [Resource Authorization (F03)](./feature-resource-authorization.md) for the full decision order and privileged-caller rules this depends on.

## Device State Management Business Rules, Validations, and State Transitions

### Shadow and Twin Validation Rules

| Rule | Scope | Outcome on Violation |
| --- | --- | --- |
| Shadow name: 1-64 characters, letters, digits, `:`, `_`, `-` only | Named-shadow get/update/delete | 400 |
| Classic-shadow operation (no `name`) on a device belonging to more than one group | Multi-group AWS devices only, update path | 400, "Classic Shadow operations are not allowed for devices associated with multiple groups. Use a named shadow." |
| Device must exist (resolved by client ID) | All shadow operations | 404 ("Device" not found) |
| Twin `Desired` must be present, non-empty, and valid JSON | Azure twin update | 400 |
| Device's region must be a configured, supported Azure region | Azure twin get/update/delete | 405 (treated as "not supported" rather than a plain validation error) |
| `platform-license-notification` document must deserialize against the platform license-notification schema with no unknown members, and its holder ID must case-insensitively match the target device's client ID | Reserved license shadow write | 400 ("License Shadow document is invalid" or "Invalid holderId; must match clientId") |
| `platform-device-block` document must deserialize against the platform device-block schema with no unknown members, and must carry a non-empty desired block value | Reserved device-block shadow write | 400 ("Device block Shadow document is invalid") |

### Reserved Platform Shadow Rules

| Reserved Shadow Name | Purpose | Schema Enforcement | Write Access |
| --- | --- | --- | --- |
| `platform-license-notification` | Carries a license event (event name, event ID, time, and holder data) down to the device as a named shadow. | Validated on write against the license-notification schema; holder ID must match the target device. The document sent to AWS IoT Core on write is trimmed to only the desired event name, event ID, and time (the full document is not forwarded to the shadow). | Restricted to IAM-origin groups' caller who is either authorized via Publish/Topics, or falls back to the privileged license-events service admin (Assign on Licenses against the IoT application). See [Platform License Event Notifications (F17)](./feature-platform-license-event-notifications.md). |
| `platform-device-block` | Carries a device block/unblock instruction down to the device as a named shadow. | Validated on write against the device-block schema; the desired block value must be present and non-blank. | Restricted to IAM-origin groups' caller who is either authorized via Publish/Topics, or falls back to the privileged device-block consumer admin (NotifyStatus on Devices against the IoT application). Belongs to **Device Block/Unblock Notification (F23)**, not yet documented in this Knowledge Base. |

Both reserved shadows use the ordinary named-shadow get/update/delete endpoints; there is no separate route. The reserved name itself is what triggers the schema check and the alternate authorization path.

### Shadow-Group Context for Multi-Group Devices (AWS)

- A device activated in more than one group (see [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md)) resolves **all** of its parent group IDs before a shadow request is authorized. Authorization is evaluated against the full group set, and the permission object passed to the authorization check includes every parent group plus the device.
- **Classic shadow** (no `name`) is only allowed when a configured multi-group feature flag is on **and** the device has more than one parent group resolved as a single group (i.e., a true single-group device, or the flag disabled). Once a device is associated with more than one group and the flag is active, classic-shadow update is blocked and the caller must use a named shadow instead.
- **Named shadows and the list endpoint** carry no such restriction — they work the same whether the device is in one group or several.
- A device with **no** resolved parent group fails shadow requests with "DeviceGroup not found" before any cloud call is attempted.

### Device Twin State Transitions (Azure)

| Operation | Effect | Notes |
| --- | --- | --- |
| Get | Returns the current `Desired` and `Reported` sections unchanged. | No side effects. |
| Update | Reads the current twin's `ETag`, then replaces the `Desired` section with the caller's payload using that `ETag` as an optimistic-concurrency precondition. | The device record's `UpdatedUtc`/`UpdatedBy` are also refreshed. |
| Delete (VC) | Reads the current twin's `ETag`, then replaces the whole twin with an empty twin (no `Desired` properties) using that `ETag`. | This clears desired properties rather than removing the twin resource from Azure IoT Hub (Azure IoT Hub ties a twin's lifecycle to the device identity itself). Confirm actual device-facing and reported-property behavior in test, since this contract is undocumented in platform docs. |

## Device State Management Data and Persistence Behavior

- **AWS shadows** are not stored in any Trimble IoT Platform database table. The classic and named shadow documents live entirely in the AWS IoT Device Shadow service, addressed by thing name and (for named shadows) shadow name, in the region the owning device record points to.
- **Azure device twins** are not stored in a Trimble IoT Platform database table either. The twin document lives in Azure IoT Hub, addressed by device ID on the hub tied to the device's parent group.
- **Device record touched on twin writes:** Every Azure twin update and delete (but not get) refreshes the device's `UpdatedUtc` and `UpdatedBy` fields in the Core Resource Store (`iotcore`) after the Azure call succeeds. A failure to persist that refresh after a successful Azure write surfaces as a server error even though the twin itself was already changed — a possible point of drift between Azure and the Core Resource Store.
- **No local shadow/twin audit trail:** Neither shadow writes nor twin writes leave a queryable record of prior state inside the platform's own stores; only the current AWS/Azure-side document is retrievable through get.
- **Region/zone routing for shadows (regression hotspot):** Shadow operations resolve the AWS IoT Data Plane client to call based on the owning device's region, through the same region/zone-key normalization logic used across region-dispatched services (device activation, MQTT authorization, and others). A past regression in that normalization logic caused the wrong regional client to be selected for some zone-key spellings; it has since been fixed, but because several services (including shadow routing) share the same normalization code path, this is a worthwhile regression check whenever regional configuration changes: verify that a shadow get/update/delete for a device in each supported AWS region resolves to that region's endpoint and data, not another region's.

## Device State Management End-to-End Workflows

### AWS Shadow Update Workflow

1. The caller sends `PUT iot/v2.1/shadow/{clientId}` with an optional `name` and a JSON body.
2. The API resolves the device's parent group(s). A device with no resolved group fails with "not found."
3. The API resolves the authorization action/permission using the reserved-shadow and IAM/Profiles rules above, then checks authorization against the device and its group(s) ([Resource Authorization (F03)](./feature-resource-authorization.md)).
4. If no `name` is given (classic shadow) and the device has more than one parent group with the multi-group flag active, the request fails validation (400) before any further processing.
5. If `name` is one of the two reserved platform shadow names, the document is validated against that shadow's schema (and, for the license shadow, the holder ID is checked against the device).
6. The API looks up the device record to get its region, resolves the AWS IoT Data Plane client for that region, and sends an `UpdateThingShadow` request. For the license shadow, the document sent to the device is trimmed to only the desired event name, ID, and time.
7. The caller receives 201 with the AWS response (including the new shadow version).
8. **Asynchronously and independently of this request:** AWS IoT Core's own shadow system topics fire on the change; the System Topic Message Processor (outside this request's control) enriches and fans those events out to the owning group's lifecycle delivery endpoint. See [System Event and Error Notifications (F14)](./feature-system-event-error-notifications.md) and [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).

### AWS Shadow Get/Delete/List Workflows

1. Same device/group resolution and authorization-resolution steps as update (with the GET-specific 403-then-reserved-shadow-fallback retry described in API Contracts above).
2. Get and delete call the AWS IoT Data Plane with the resolved region's client; list calls `ListNamedShadowsForThing` with the caller's `nextToken`/`pageSize`.
3. Delete returns 204; get returns 200 with the shadow document; list returns 200 with the shadow name array and a `nextToken` bookmark (default page size 20 when the caller omits it).

### Platform License Notification Shadow Write Workflow (F12/F17 Touchpoint)

1. A license event arrives at the **License Events Processor** from the Trimble Event Service (full detail in [Platform License Event Notifications (F17)](./feature-platform-license-event-notifications.md)).
2. For an AWS-cloud device, the processor calls this feature's shadow update endpoint (`PUT iot/v2.1/shadow/{clientId}?name=platform-license-notification`) using its own privileged service identity, carrying the full license event payload as the shadow document.
3. This feature's reserved-shadow permission resolution authorizes the call (Assign on Licenses against the IoT application, since the processor is the license-events service admin), validates the document's schema and holder ID, trims it to the desired event name/ID/time, and writes it to the device's AWS shadow.
4. For an Azure-cloud device, the processor instead uses the outbound-message API (not this feature); device twins are not used for license notifications.

### Platform Device-Block Shadow Write Workflow (F12/F23 Touchpoint)

1. A device-block/unblock decision is produced by the device-block consumer (full detail belongs to **Device Block/Unblock Notification (F23)**, not yet documented).
2. The consumer calls this feature's shadow update endpoint with `name=platform-device-block`, using its own privileged service identity.
3. This feature's reserved-shadow permission resolution authorizes the call (NotifyStatus on Devices against the IoT application, since the caller is the device-block consumer admin), validates the document's schema, and writes it to the device's AWS shadow.

### Azure Device Twin Update/Get/Delete Workflow

1. The caller sends a request to `iot/v2.1/devices/{deviceId}/device_twin` (PUT/GET/DELETE).
2. The API loads the device record and its first resolved parent group, checks the device's region is a supported Azure region (405 if not), and resolves the group's IoT Hub endpoint.
3. **Update:** validates the `Desired` payload is present and valid JSON, reads the twin's current `ETag` from Azure, then replaces the desired properties using that `ETag`; saves the device's `UpdatedUtc`/`UpdatedBy`.
4. **Get:** reads and returns the twin's `Desired`/`Reported` sections with no further side effects.
5. **Delete (VC):** reads the twin's current `ETag`, then replaces the whole twin with an empty twin using that `ETag`; saves the device's `UpdatedUtc`/`UpdatedBy`.
6. The caller receives 200 (get/update) or 204 (delete).

## Device State Management Error Handling and Edge Cases

- **Device not found:** Every AWS shadow operation and Azure twin operation resolves the device first; a missing device returns 404 before any cloud call is made.
- **No parent group:** A device with no resolved parent group fails validation before authorization or the cloud call runs.
- **Classic shadow on a multi-group device:** Rejected with a dedicated validation message directing the caller to use a named shadow instead.
- **Reserved-shadow schema violations:** A `platform-license-notification` or `platform-device-block` document that fails to deserialize against its expected schema, or that fails the holder-ID/desired-block-value checks, is rejected with a validation error naming the specific reserved shadow — this happens before any AWS call.
- **Reserved-shadow authorization fallback:** On GET, a caller denied the primary Publish/Topics check is retried once against the matching reserved-shadow fallback permission (Licenses/Assign or Devices/NotifyStatus) before the request ultimately fails with 403. Update and delete resolve the permission up front rather than retrying.
- **AWS/Azure cloud errors:** Both AWS Device Shadow errors and Azure IoT Hub errors (including a non-matching `ETag` on twin update/delete) are surfaced to the caller as the equivalent HTTP status rather than always failing as a generic server error.
- **Azure region mismatch:** A twin request for a device whose region is not configured as a supported Azure region returns 405 ("not supported"), distinct from a plain validation 400.
- **DR behavior:** `shadow` and `device_twin` are both allowlisted live-messaging paths during disaster recovery; reads and writes to these paths continue to work in Core DR mode and in healthy regions during Message-Flow DR mode, unlike provisioning/configuration writes. See [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md).
- **Known accepted platform quirk — twin delete is undocumented (VC):** The Azure device twin delete endpoint exists and functions in code (resets desired properties via an ETag-guarded replace) but is not covered by the platform's published documentation. Treat its reported-property and device-facing side effects as unverified until explicitly tested; do not assume it behaves like a full twin resource removal.

## Device State Management QA Considerations

### Device State Management Positive Scenarios

- Update, get, and delete a classic shadow and a named shadow for a single-group AWS device; verify the returned shadow version and document on get.
- List named shadows for a thing with more than one named shadow; verify pagination with `nextToken` and a custom `pageSize`.
- Write a valid `platform-license-notification` document as the license-events service admin; verify the device-facing shadow payload is trimmed to only event name, ID, and time.
- Write a valid `platform-device-block` document as the device-block consumer admin; verify the write succeeds even though the caller holds no group-level permission.
- Update, get, and delete an Azure device twin; verify the `ETag` precondition is honored (a stale `ETag` from a concurrent update is rejected, not silently overwritten).

### Device State Management Negative Scenarios

- Classic-shadow update on an AWS device activated in two groups (with the multi-group flag on): expect the dedicated validation error, not a generic 400.
- A named-shadow name over 64 characters, or containing characters outside letters/digits/`:`/`_`/`-`.
- A `platform-license-notification` document with an unknown field, a missing required field, or a holder ID that doesn't match the target device's client ID.
- A `platform-device-block` document with a missing or blank desired block value.
- A caller with only group-level Read/Groups permission (Profiles-origin) attempting to write a reserved shadow with the wrong resolved action.
- A caller without Publish/Topics and without the license or device-block service-admin identity attempting to write either reserved shadow (IAM-origin): expect 403, not a fallback success.
- An Azure twin request for a device whose group's region isn't a supported Azure region: expect 405, not 400.
- An Azure twin update with an empty or non-JSON `Desired` payload.
- A shadow or twin request for a `clientId`/`deviceId` that doesn't resolve to any device record, or that resolves to a device with no parent group relation.

### Device State Management Boundary Scenarios

- Shadow name length at 1, 64, and 65 characters.
- Named-shadow list `pageSize` at 0 (should fall back to the default of 20), 1, and a large value.
- A device transitioning from one group to two groups (multi-group activation) while a classic shadow already exists: verify subsequent classic-shadow calls are blocked and existing named shadows remain usable.
- Concurrent Azure twin updates racing on the same `ETag`: verify the loser gets an `ETag`-mismatch error rather than a silent overwrite.

### Device State Management Integration and Asynchronous Scenarios

- Trigger a `platform-license-notification` write from the License Events Processor end-to-end and confirm the device's AWS shadow reflects the trimmed document (full license-side verification belongs to [Platform License Event Notifications (F17)](./feature-platform-license-event-notifications.md)).
- Trigger a `platform-device-block` write from the device-block consumer end-to-end and confirm the device's AWS shadow reflects the block/unblock state (full consumer-side verification belongs to **Device Block/Unblock Notification (F23)**, not yet documented).
- Update a shadow and verify the System Topic Message Processor fans the resulting AWS shadow system-topic event out to the owning group's configured delivery endpoint (SQS queue or MQTT topic); for a multi-group device, verify fan-out to every associated group. See [System Event and Error Notifications (F14)](./feature-system-event-error-notifications.md).
- Exercise shadow get/update/delete during Core DR and during Message-Flow DR for an affected region, and confirm these allowlisted paths keep working while provisioning writes are blocked.

### Device State Management Regression Hotspots

- **Region/zone shadow routing:** shadow operations route to an AWS IoT Data Plane client selected by the device's region through shared region/zone-key normalization logic also used by other region-dispatched services; a past regression in that normalization logic misrouted DynamoDB/regional-client selection, including for shadows. Verify shadow get/update/delete against devices in every supported AWS region resolve to the correct regional client and data whenever regional configuration or this shared normalization logic changes.
- The classic-shadow-vs-multi-group restriction depends on the multi-group feature flag and the device's resolved group count; a regression here either wrongly blocks single-group devices or wrongly allows classic-shadow writes on multi-group devices.
- The reserved-shadow permission map (Publish/Topics → Assign/Licenses or NotifyStatus/Devices fallback) is a narrow, easily-broken path shared with [Resource Authorization (F03)](./feature-resource-authorization.md); a change to either feature's permission mapping can silently break license or device-block delivery.
- Azure device twin delete is an undocumented (VC) contract; any change to its replace-with-empty-twin behavior should be re-verified against actual device-facing reported-property and desired-property state, not assumed from the HTTP contract alone.
- The device record's `UpdatedUtc`/`UpdatedBy` refresh after a twin write is a second, non-atomic persistence step after the Azure call succeeds; a failure here can leave Azure and the Core Resource Store out of sync.

## Related Knowledge Base Documents

- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md)
- [Resource Authorization and IAM Migration (F03)](./feature-resource-authorization.md)
- [Platform License Event Notifications (F17)](./feature-platform-license-event-notifications.md)
- [System Event and Error Notifications (F14)](./feature-system-event-error-notifications.md)
- [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md)
