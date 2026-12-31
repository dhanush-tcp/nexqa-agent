---
id: feature-device-group-lifecycle
title: Trimble IoT Device Group Lifecycle and Delivery Topology
category: feature
domain: iot
services:
  - IoT Control Plane API
  - Rollback Handler
  - Disaster Resource Manager
status: draft
last_updated: 2026-12-05
tags:
  - device-group
  - group-activation
  - delivery-endpoint
  - sqs
  - mqtt-topics
  - azure-onboarding
  - iot-hub
  - rollback
  - disaster-recovery
  - aws
  - azure
---

# Trimble IoT Device Group Lifecycle and Delivery Topology

## Device Group Lifecycle Overview and Scope

A Device Group is the container that fixes where and how a set of devices lives in the Trimble IoT Platform. Activating a group in IoT takes a group that already exists in IAM (or legacy Profiles) and provisions its cloud resources. The group's region decides the cloud, and on AWS the caller also chooses how lifecycle, shadow and error events are delivered.

- **Cloud selection by region:** A region starting with `azure` (currently only `azure-us`) creates an Azure group. Every other supported region (`aws-us`, `aws-eu`, `aws-ap`) creates an AWS group. Unsupported or missing regions are rejected. See [IoT System Overview](../foundation/system-overview.md) for the region model.
- **In scope:** group activation (create), read, list, update (tags and description), delete with dependency guards, group connection endpoints (DR primary and secondary), Azure admin onboarding requests and status, internal all-groups listing, and on-failure rollback.
- **Out of scope (linked):** group open-policy management ([Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)), authorization rules ([Resource Authorization and IAM Migration](./feature-resource-authorization.md)), AWS rules ([AWS Message Routing Rules](./feature-aws-message-routing-rules.md)), Azure routes, consumer groups and access keys (P1 features, not yet documented), and legacy TCP/UDP groups.

## Device Group Lifecycle Actors and Dependencies

| Actor / Service / Feature | Role in Device Group Lifecycle | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Integrating application (caller) | Activates, reads, updates and deletes groups. The calling application becomes the group's owner. | Group lists only show groups owned by the calling application. |
| Onboarding administrator | Submits and polls Azure onboarding requests for a target application. | Azure groups cannot be activated without a pending onboarding request. |
| IAM / Profiles | Source of truth for the group identity. The group must exist (and not be deleted) before activation. | Activation fails with "group not found". |
| [Resource Authorization and IAM Migration](./feature-resource-authorization.md) | Checks group permissions on every group operation. | Requests are denied (HTTP 403). |
| IoT Control Plane API | Runs the synchronous group workflows. | No group operations possible. |
| AWS IoT Core / SQS | Thing group, group and shadow policies, and per-group SQS queues. | AWS activation fails and rollback is queued. |
| Azure IoT Hub / Event Hubs | Pre-provisioned hub that gets lifecycle, twin and storage routes added at activation. | Azure activation fails. The hub must be in the "Succeeded" provisioning state. |
| Rollback Handler | Runs the compensating steps when a create, update or delete fails part-way. See [Events and Async Workflows](../foundation/events-and-async-workflows.md). | Partially provisioned resources can be left behind. |
| Disaster Resource Manager | Replicates group create, update and delete to the paired DR region. | The DR region gets stale group metadata. |
| [Device Activation and Lifecycle](./feature-device-activation-lifecycle.md) | Depends on an activated group. A group's devices block its deletion. | — |
| [AWS Message Routing Rules](./feature-aws-message-routing-rules.md), [Firmware Management and OTA Updates](./feature-firmware-ota-updates.md) | Child resources of an AWS group that block its deletion. Rule SQS queues are returned by the group endpoints operation. | — |

## Device Group Lifecycle Functional Capabilities

- **Activate a group** (Synchronous; AWS and Azure). Returns HTTP 201 with the group, its broker endpoint and its delivery endpoints.
- **Choose the delivery endpoint type at activation** (Synchronous; AWS only). SQS (the default) or MQTT topics. Azure ignores the choice.
- **Get a group** (Synchronous; AWS and Azure).
- **List groups** (Synchronous; AWS and Azure). Returns the groups owned by the calling application, with page sizes from 1 to 100 (default 100) and bookmark paging.
- **Update a group's tags and description** (Synchronous; AWS and Azure). The name and region cannot be changed.
- **Delete a group** (Synchronous; AWS and Azure). Blocked while dependent resources exist.
- **Get group connection endpoints** (Synchronous; AWS SQS-delivery groups). Returns a primary and secondary (DR) URL for the lifecycle, shadow and error queues and for each rule's SQS queue.
- **Submit an Azure onboarding request** (Synchronous record, completed later by activation; Azure; admin only).
- **Get an Azure onboarding request's status** (Synchronous; Azure; admin only).
- **List all groups internally** (Synchronous; AWS and Azure). Pages through every modern and legacy group across all owners. For internal platform callers only.
- **Get or update the group open policy** (Synchronous; AWS only; Azure returns HTTP 405). Covered in [Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md).

## Device Group Lifecycle Business Rules, Limits, and State Transitions

### Device Group Activation Preconditions and Validations

| Rule | AWS | Azure |
| --- | --- | --- |
| Group exists in IAM (or Profiles), is not deleted, and (for Profiles) is a non-identity group | Required; missing groups return HTTP 404 | Required; missing groups return HTTP 400 |
| Group not already activated in IoT | Otherwise HTTP 409 "already activated" | Otherwise HTTP 409 |
| Name | The preferred name or the IAM/Profiles name; 1–128 characters from letters, digits, `:`, `_` and `-` | A preferred name is rejected (HTTP 400); the name always comes from the onboarding request's hub name |
| Name unique within the region (across modern and legacy groups) | Enforced (HTTP 409) | Not checked separately (the hub name is fixed by the onboarding request) |
| Onboarding request | Not used | Must exist (otherwise HTTP 405), belong to the calling application (otherwise HTTP 403), match the region (otherwise HTTP 400) and be `Pending` (otherwise HTTP 400) |
| IoT Hub state | Not applicable | The hub must exist and be in the "Succeeded" provisioning state (otherwise HTTP 400) |
| Tags | Optional; if given, 1–10 entries, values 1–50 characters from letters, digits and `_ . , : -` | Same |
| Description | Optional; must not be empty if given | Same |

Platform-KB recommends that, for groups created in **Profiles**, the caller check the Profiles request status and wait until it reports complete before activating in IoT. Otherwise activation can fail with an unexpected Forbidden error. The check does not apply to IAM-created groups. Platform-KB also recommends IAM over Profiles for new groups.

### Device Group Deletion Guards

| Blocking child resource | AWS | Azure |
| --- | --- | --- |
| Devices | Blocks (HTTP 409) | Blocks (HTTP 409) |
| Rules | Blocks | Not applicable |
| Routes | Not applicable | Blocks |
| Consumer groups | Blocks | Blocks |
| Custom functions | Blocks | Not applicable |
| Firmware and OTA update jobs | Block | Not applicable |

Guards count relation records, so an orphaned or missing relation can wrongly block or allow a delete. See the [Data Model](../foundation/data-model-and-persistence.md) note on count accuracy.

### Azure Onboarding Request States

| State | Set by | Meaning |
| --- | --- | --- |
| `Pending` | Admin submission | Hub details are recorded and the group can be activated. |
| `Completed` | Successful Azure group activation | Onboarding has been used up and cannot be reused or resubmitted. |
| `Failed` | Defined as a status value but never set by any code path found | `[Requires Clarification: whether Failed is set manually or by an external process]` |

- Only one onboarding request can exist per group ID. Resubmitting returns HTTP 409 "Group already onboarded".
- Required fields: the group ID, the target application ID (a non-empty GUID), the hub name, the Event Hub namespace name and endpoint, a supported region, and the lifecycle, twin and error Event Hub names.
- A caller who is not on the configured onboarding-admin list gets HTTP **401** (not 403) on both submit and status poll.

### Device Group Lifecycle States

A group is either **Not activated** (it exists only in IAM or Profiles) or **Activated** (it has an IoT record and cloud resources). Activation moves it from Not activated to Activated. Deletion moves it back only after all dependents are removed. There is no suspended or disabled state.

## Device Group Lifecycle End-to-End Workflows

### AWS Device Group Activation Workflow

1. The caller asks to activate a group with a group ID, an AWS region, an optional preferred name, a description, tags and a delivery endpoint type (SQS by default).
2. The IoT Control Plane API authorizes the caller, picks the AWS handler from the region, and runs the validations in the preconditions table above.
3. In order, the API creates the AWS thing group, creates the group policy, attaches it to the thing group, and attaches the shadow group policy. The open policy is on by default.
4. **SQS delivery:** the API creates three per-group queues for lifecycle, shadow and error events. **Topics delivery:** no queues are created. The lifecycle, shadow and error endpoints become the MQTT topics `iot-lifecycle-{groupId}`, `iot-shadow-{groupId}` and `iot-error-{groupId}`.
5. The API saves the group record, with the calling application as owner.
6. The caller gets HTTP 201 with the group, the regional broker endpoint and the delivery endpoints. All provisioning is complete at this point.
7. Later, without any caller action, the Disaster Resource Manager replicates the group to the paired DR region.
8. **On failure** at any step, the API returns an error and queues the compensating steps for the steps already done, in reverse order: delete the queues, detach and delete the policies, delete the thing group, delete the record. The Rollback Handler runs them asynchronously ([Events and Async Workflows](../foundation/events-and-async-workflows.md)).

### Azure Device Group Onboarding and Activation Workflow

1. The customer submits the Platform-KB onboarding form with the IAM group ID, hub name, application ID and region (`azure-us`).
2. Outside the API, operations provision the IoT Hub and Event Hubs `[Requires Clarification: who provisions the IoT Hub and Event Hubs, and the expected turnaround]`.
3. An onboarding admin submits an onboarding request for the target application. The request is stored as `Pending`.
4. The admin (not the customer) can poll the request's status.
5. The customer application activates the group with the group ID, `azure-us`, a description and tags, and no preferred name.
6. The IoT Control Plane API checks the IAM/Profiles group and the onboarding request rules, confirms the hub is in the "Succeeded" provisioning state, and confirms the group is not already activated.
7. The API updates the hub. It adds Event Hub endpoints for lifecycle, twin and storage, routes for lifecycle, connection-state, twin-change and telemetry sources, a group-ID enrichment on storage traffic, and the group's tags.
8. The API saves the group record, using the onboarding Event Hub names as the lifecycle, shadow (twin) and error endpoints and the hub host name as the broker endpoint. It then marks the onboarding request `Completed`.
9. The caller gets HTTP 201. All steps run synchronously.
10. **On failure**, an error is returned and a rollback message is queued. Every Azure compensation step is a no-op, though, so hub changes and a saved group record are **not** undone. See the Failure Handling section.

### Device Group Update Workflow

1. The caller sends new tags and/or a new description. Omitted fields keep their current values.
2. **AWS:** the API updates the thing group, then the record. A failure queues compensation that restores the previous values.
3. **Azure:** the API checks that the hub is still in the "Succeeded" state (otherwise HTTP 400), updates the hub's tags, then the record. There is no effective compensation.
4. The caller gets HTTP 200 with the updated group. The Disaster Resource Manager replicates the change to the DR region.

### Device Group Deletion Workflow

1. The caller asks to delete a group. A missing group returns HTTP 404.
2. The API checks the deletion guards. Any blocking child returns HTTP 409 "cannot be deleted, has associated …".
3. **AWS:** the API detaches the shadow and group policies, deletes the group policy, deletes the three SQS queues (SQS groups only), deletes the thing group, and deletes the record. A failure queues compensation that re-creates the removed parts.
4. **Azure:** the API deletes **only** the IoT group record. The IoT Hub, its routes and endpoints, and the `Completed` onboarding request all remain.
5. The caller gets HTTP 204. The Disaster Resource Manager propagates the delete to the DR region.

### Device Group Connection Endpoints Workflow

1. The caller asks for a group's endpoints.
2. Topics-delivery groups get HTTP 405 (not supported).
3. SQS groups get a map with a primary and a secondary URL for the lifecycle, shadow and error queues and for each rule's SQS queue. The URLs come from the region pairing of the group's zone.
4. During DR failover, consumers switch to the secondary URLs and get credentials through the access-keys feature ([Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)).

## Device Group Lifecycle Failure Handling, Rollback, and Disaster Recovery Behaviour

- **AWS rollback:** Create, update and delete each record a real compensating step per completed step. On failure the API returns the original error and the Rollback Handler cleans up asynchronously. Unfinished compensation goes to a rollback dead-letter queue. Compensation can be delayed, so cloud resources may still exist briefly after the error response.
- **Azure rollback gap:** Azure group create, update and delete use no-op compensation. Some failure outcomes:
  - The hub is updated but the record save fails. Routes and endpoints stay on the hub and the onboarding request stays `Pending`, so a retry is possible.
  - The record is saved but the onboarding status update fails. The group exists, the onboarding request stays `Pending`, and a retry returns HTTP 409 "already activated".
- **Azure re-activation after delete:** Delete leaves the onboarding request `Completed`. Re-activation then fails ("No pending onboarding request found"), and resubmitting the onboarding returns HTTP 409. `[Requires Clarification: supported procedure for re-activating a deleted Azure group]`
- **Replication mode:** When the DR region receives replicated writes, rollback is skipped ([Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)). AWS groups are replicated by calling the paired region's API; Azure group records are copied straight into the paired store.
- **DR write blocking:** Core DR blocks group create, update and delete, onboarding submission, and open-policy updates with HTTP 403 "Not allowed to perform this action in disaster mode". Message-flow DR blocks them only for the affected region. Group reads, lists, endpoints and onboarding status remain available.

## Device Group Lifecycle Runtime and Environment Behaviour

- **Completion model:** Every group operation finishes synchronously. The only asynchronous follow-ups are rollback (Rollback Handler) and DR replication (Disaster Resource Manager).
- **Delivery channels (AWS):** SQS groups deliver lifecycle, shadow and error events to per-group queues. Topics groups deliver them to per-group MQTT topics. Background services such as the System Topic Message Processor, Error Handler and Certificate Due Manager pick the channel from the group's delivery type. The type cannot be changed after activation.
- **Delivery channels (Azure):** Events are delivered to the lifecycle, twin and error Event Hubs named in the onboarding request.
- **Delivery semantics:** The downstream queues and streams are at-least-once with best-effort ordering ([Events and Async Workflows](../foundation/events-and-async-workflows.md)).
- **Caching:** Group origin (IAM or Profiles) is cached in memory. See [Resource Authorization and IAM Migration](./feature-resource-authorization.md).
- **Unknowns:** `[Requires Clarification: per-environment region pairing for DR endpoints]`, `[Requires Clarification: rollback retry count and delay in production]`, `[Requires Clarification: gateway request rate limits on group operations]`.

## Device Group Lifecycle QA Considerations

### Device Group Lifecycle Positive Scenarios

- Activate AWS groups with SQS delivery and with Topics delivery. Check that the queues exist (SQS) or none are created (Topics), and that the delivery endpoint values match.
- Activate an Azure group after a pending onboarding request. Check that the hub routes are added and the onboarding request becomes `Completed`.
- Update tags only, then description only. Check that the omitted fields are kept on both clouds.
- Delete an empty group on each cloud. Check HTTP 204, and that AWS resources are removed while Azure hub resources stay.
- Get endpoints for an SQS group that has an SQS rule. Check that primary and secondary URLs are returned for the queues and the rule.

### Device Group Lifecycle Negative Scenarios

- Activate a group that does not exist or is deleted in IAM/Profiles (AWS returns 404, Azure returns 400). Activate the same group twice (409). Reuse a group name in the same region (409).
- Give an Azure activation a preferred name (400), no onboarding request (405), a request owned by another application (403), a region mismatch (400), a `Completed` request (400), or a hub that is not in the "Succeeded" state (400).
- Submit or poll an onboarding request as a non-admin (401). Submit a duplicate onboarding request (409).
- Delete a group that still has a device, rule, consumer group, firmware or OTA job (AWS), or a route (Azure). Expect 409.
- Get endpoints for a Topics group (405). Request the open policy for an Azure group (405).

### Device Group Lifecycle Boundary Scenarios

- Group names of 128 and 129 characters. Tags with 0, 1, 10 and 11 entries. Tag values of 50 and 51 characters. An empty description.
- List page sizes of 0, 1, 100 and 101. Internal listing called without a page size, which defaults to an invalid 0.

### Device Group Lifecycle Integration and Asynchronous Scenarios

- Force a failure mid-way through AWS creation, for example on queue creation. Check that the Rollback Handler removes the thing group and policies and that no record is left.
- Force an Azure record-save failure after the hub update. Check that the leftover routes and a retry behave as documented.
- After create, update and delete, check that the DR region converges through the Disaster Resource Manager.
- Turn on Core DR and message-flow DR. Check the write-block matrix for group operations.
- For a Profiles-created group, activate before the Profiles request reports complete, to reproduce the documented Forbidden risk.

### Device Group Lifecycle Regression Hotspots

- The Azure no-op rollback, and re-activation being blocked after delete.
- Delete guards that depend on relation-count accuracy.
- Group listing scoped to the owning application only, so groups activated by other applications are invisible.
- The internal all-groups listing performs no token check ([Authentication and Authorization](../foundation/authentication-and-authorization.md)).

## Device Group Lifecycle Items Requiring Clarification

- `[Requires Clarification: whether the Failed onboarding status is set manually or by an external process]`
- `[Requires Clarification: who provisions the Azure IoT Hub and Event Hubs after the onboarding form, and the expected turnaround]`
- `[Requires Clarification: supported procedure for re-activating a deleted Azure group, given that the onboarding request stays Completed]`
- `[Requires Clarification: whether Azure hub routes and endpoints should be removed on group delete or after a failed activation]`
- `[Requires Clarification: behaviour of the group endpoints operation for Azure groups, which have no region pairing]`
- `[Requires Clarification: per-environment region pairing for DR endpoints]`
- `[Requires Clarification: rollback retry count and delay in production]`
- `[Requires Clarification: gateway request rate limits on group operations]`
- `[Requires Clarification: Platform-KB describes AWS Topics delivery as SNS topics, but code delivers to MQTT topics; confirm the documentation wording]`

## Related Knowledge Base Documents

- [IoT System Overview](../foundation/system-overview.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [IoT Authentication and Authorization](../foundation/authentication-and-authorization.md)
- [Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)
- [Resource Authorization and IAM Migration](./feature-resource-authorization.md)
- [Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)
- [AWS Message Routing Rules](./feature-aws-message-routing-rules.md)
- [Firmware Management and OTA Updates](./feature-firmware-ota-updates.md)
