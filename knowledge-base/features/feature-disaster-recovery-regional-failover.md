---
id: feature-disaster-recovery-regional-failover
title: Trimble IoT Disaster Recovery and Regional Failover (F18)
category: feature
domain: iot
services:
 - IoT Control Plane API
 - Disaster Resource Manager
status: draft
last_updated: 2026-12-28
tags:
 - disaster-recovery
 - dr
 - failover
 - failback
 - replication
 - regional-resilience
 - aws
 - azure
 - fifo-retry
---

# Trimble IoT Disaster Recovery and Regional Failover (F18)

## Disaster Recovery and Regional Failover Overview and Scope

Disaster Recovery (DR) and Regional Failover is the cross-cutting mechanism that keeps device messaging alive and keeps control-plane configuration resources available in a paired secondary region when a primary region becomes impaired. It has three cooperating parts:

1. **Write blocking** — the IoT Control Plane API refuses non-allowlisted write requests while a disaster condition is active, in one of two independent modes (platform-wide Core DR, or region-scoped Message-Flow DR). The mode definitions, the allowed-versus-blocked operation matrix, and the quota/limit context are the primary foundation topic and are documented in [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md); this document does not repeat that matrix and instead covers the mechanics the foundation document does not: replication edge cases, failback draining detail, and the replication retry queue.
2. **Cross-region resource replication** — the Disaster Resource Manager background processor continuously mirrors control-plane resource changes (device groups, devices, AWS rules, Azure routes, consumer groups, and their legacy equivalents) from the primary region's data store into the paired secondary region, so the secondary region already has the resources it needs before a failover is ever declared.
3. **Failover and failback** — consuming applications discover the secondary region's messaging endpoints and request region-specific credentials through existing Device Group APIs, and can keep draining the secondary region's queues for a period after the primary region is restored (failback), so no in-flight messages are lost.

- **Cloud scope:** AWS is the fully implemented replication path — the Disaster Resource Manager calls the IoT Control Plane API in the secondary region to actually recreate device groups, devices, rules, and consumer groups as live AWS cloud resources. For Azure, the equivalent record types (devices, device groups, routes, consumer groups) are mirrored directly into the secondary region's control-plane data store and relation store by the Disaster Resource Manager, but **whether this metadata mirroring also provisions a live secondary Azure IoT Hub, Event Hub, or route configuration could not be confirmed from the inspected repositories or official documentation** — see the open question in the [Error Handling and Edge Cases](#disaster-recovery-and-regional-failover-error-handling-and-edge-cases) section. Azure's confirmed, documented DR capability is the application-facing failover/failback endpoint and credential surface (the Endpoints API and the Access Keys API), which behaves the same way for both clouds.
- **Write-blocking scope:** Core DR and Message-Flow DR write blocking apply platform-wide, across both AWS and Azure requests, because the blocking check runs centrally in the IoT Control Plane API before a request reaches any cloud-specific logic.
- **Role in the platform:** This feature is the canonical place for DR mechanics that every other feature's own DR section points back to. [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) is the reference pattern: its own document states only that rule writes are blocked during DR and that rule changes are replicated to the paired region, then links here for how blocking and replication actually work.
- **Related and dependent features:** [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md) and [Device Activation Lifecycle (F02)](./feature-device-activation-lifecycle.md) own the two most fundamental resource types this feature replicates. [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) owns the rule resource type replicated here and follows this feature's blocking/replication pattern. [Application Message Consumption (F10)](./feature-application-message-consumption.md) is the primary consumer of the failover endpoints and secondary credentials this feature exposes. A separate resource migration and live-sync capability (referred to as F30) shares the same underlying replication processor in a distinct operating mode and is out of scope for this document.

## Disaster Recovery and Regional Failover Impacted Services and Components

| Service / Component | Role in Disaster Recovery and Regional Failover | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| IoT Control Plane API | Hosts the DR mode flags (Core DR, Message-Flow DR, Replication Mode), the request-blocking check on every write, the region-resolution logic that decides whether a specific resource's region is impacted under Message-Flow DR, and the Endpoints and Access Keys APIs applications use to fail over and fail back. | No DR mode enforcement; writes that should be blocked would succeed, or writes that should be allowed could be wrongly blocked. |
| Disaster Resource Manager | A background processor that watches every create, update, and delete against the primary region's control-plane resource store and replicates the change into the paired secondary region, calling the IoT Control Plane API in replication mode for AWS resources and writing directly to the secondary region's data and relation stores for Azure resources. Retries failed replications in-process, then routes exhausted failures to a replication retry queue. | The secondary region's resource inventory falls behind the primary region; a later failover finds missing or stale device groups, devices, rules, routes, or consumer groups. |
| [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md) | Owns the device group resource type, the group's region and delivery endpoint, and the Endpoints API surface that this feature's failover discovery relies on. | Without a replicated group record in the secondary region, dependent resources (devices, rules, routes, consumer groups) cannot be replicated either, because replication of some resource types depends on first resolving the parent group relation. |
| [Device Activation Lifecycle (F02)](./feature-device-activation-lifecycle.md) | Owns the device resource type replicated by this feature. | Devices created shortly before a failover may be missing from the secondary region if their replication had not completed or had failed. |
| [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) | Owns the AWS rule resource type replicated by this feature and follows this feature's write-blocking and replication pattern in its own document. | A rule not yet replicated means messages routed through that rule in the secondary region have nowhere to go until replication catches up. |
| [Application Message Consumption (F10)](./feature-application-message-consumption.md) | Consumes the secondary-region SQS endpoints and credentials this feature exposes during failover, and is the primary caller expected to drain secondary queues during post-failback draining. | Applications that do not switch to secondary credentials during a disaster miss messages that only the secondary region is receiving. |
| Resource Authorization | Normally checked on every write; bypassed for the internal account that performs replicated writes while in replication mode. | Not applicable to this feature's own behavior; relevant only as the mechanism being bypassed. |
| Rollback Handler | Normally compensates failed orchestrated writes; intentionally skipped for writes made while in replication mode. | A partially applied replicated write in the secondary region is not automatically rolled back; it is instead left for the replication retry path to re-attempt. |

## Disaster Recovery and Regional Failover API Contracts and Inputs

| Method & Path | Purpose | Auth / Authorization | Key Inputs | Success | Key Errors |
| --- | --- | --- | --- | --- | --- |
| `GET /iot/v2.1/groups/{groupId}/endpoints` | Returns the group's and its rules' queue endpoints for both the primary and secondary (DR) regions, so a consuming application can identify the currently active region and the paired DR endpoint. | Standard group-level read authorization. | Group identifier. | 200 with the endpoint set. | 403 if unauthorized; 404 if the group does not exist; a method-not-allowed error if the group's delivery endpoint does not support this capability (Topics-delivery groups). |
| `POST /iot/v2.1/access_keys` | Issues temporary cloud credentials scoped to a device group's queue, with an optional `mode` input (`primary` or `secondary`) to explicitly select which region's credentials to return. Omitting `mode` returns credentials for the currently active region. | Standard group-level read/consume authorization depending on whether the group is IAM-migrated. | Group identifier, access-key type, optional `mode`. | 200 with access key, secret key, session token, expiry, and a flag indicating whether the primary region is the currently active one. | 400 for an invalid `mode` value; 403 if unauthorized; 404 if the group does not exist; a method-not-allowed error for Topics-delivery groups (no queue credentials apply). |
| `GET /iot/v2.1/access_keys/{groupId}` | Legacy form of the Access Keys capability for existing customers; always returns credentials for the currently active region and omits the primary/secondary selector. | Same as above. | Group identifier, access-key type. | 200 with access key response (no primary/secondary selector field). | Same error set as above. |
| Any provisioning/configuration write (`groups`, `devices`, `rules`, `routes`, `ota_firmware`, `ota`, `custom_function`, consumer groups) | Not DR-specific endpoints themselves, but every one of them is evaluated by the DR write-blocking check described in the foundation document before it runs. | Normal per-endpoint authorization, evaluated only if the DR check allows the request through. | Normal per-endpoint inputs. | Normal per-endpoint success. | **403** ("Not allowed to perform this action in disaster mode") when Core DR is active, or when Message-Flow DR is active and the specific resource's region is one of the impacted regions. |

Cloud-specific note: the Endpoints and Access Keys APIs are only meaningful for groups whose delivery endpoint is a queue (AWS SQS or the Azure equivalent); groups configured for MQTT Topics delivery reject both calls, since there is no queue-based secondary endpoint to discover or authenticate against.

## Disaster Recovery and Regional Failover Business Rules, Validations, and State Transitions

### Disaster Recovery and Regional Failover Operating Modes and Scope Resolution

This feature layers two write-blocking modes and one write-behavior mode on top of normal API behavior. The mode definitions and the full allowed-versus-blocked operation matrix are documented once, in [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md); the table below only clarifies how each mode's **scope** is determined, since that determination is the part the foundation document does not detail.

| Mode | Scope Resolution |
| --- | --- |
| Core DR Mode | Platform-wide: a single configuration flag. When active, every non-allowlisted write is blocked regardless of which resource or region it targets. |
| Message-Flow DR Mode | Region-scoped: a configured list of impacted regions. For each incoming write, the platform resolves which region the targeted resource belongs to (from the request body for a create, or by looking up the existing resource for an update or delete) and blocks the write only if that resolved region is in the impacted list. Writes targeting a healthy region succeed normally even while Message-Flow DR is active for other regions. |
| Replication Mode | Not a blocking mode. A configuration flag that marks the IoT Control Plane API instance in the secondary region as the target of replicated writes from the Disaster Resource Manager. While active, incoming writes skip external resource-authorization checks and skip rollback compensation on failure (see [End-to-End Workflows and Asynchronous Events](#disaster-recovery-and-regional-failover-end-to-end-workflows-and-asynchronous-events)), and a create request is allowed to carry and reuse the primary region's resource identifier instead of generating a new one, so the replicated resource keeps the same identifier in both regions. |

**Region resolution edge case:** if the platform cannot resolve which region a targeted resource belongs to during Message-Flow DR evaluation (for example, the resource cannot be found, or an unexpected request shape prevents the lookup), the request is treated as blocked rather than allowed, returning the same 403 disaster-mode error. This means an ambiguous or malformed request fails safe (blocked) rather than failing open (allowed) during a regional disaster.

### Disaster Recovery and Regional Failover Replicated Resource Types

| Resource Type | Replicated for AWS | Replicated for Azure | Notes |
| --- | --- | --- | --- |
| Device Group (current and legacy) | Yes — recreated as a live cloud resource via the control-plane API in the secondary region. | Metadata record mirrored directly into the secondary region's data store. | Owned by [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md). |
| Device (current and legacy) | Yes — recreated via the control-plane API. | Metadata record mirrored directly into the secondary region's data store. | Owned by [Device Activation Lifecycle (F02)](./feature-device-activation-lifecycle.md). |
| AWS Rule (current and legacy) | Yes — recreated via the control-plane API; requires the rule's parent device group relation to already be resolvable in the secondary region. | Not applicable (Azure has no Rule resource type; it has Route instead). | Owned by [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md). |
| Route | Not applicable (AWS has no Route resource type; it has Rule instead). | Metadata record mirrored directly into the secondary region's data store, plus its relation to the parent device group. | Azure's routing equivalent to AWS rules; not documented in this batch. |
| Consumer Group (current and legacy) | Yes — recreated via the control-plane API. | Metadata record mirrored directly into the secondary region's data store, plus its relation to the parent device group and, for message-triggered consumer groups, its relation to the route. | |
| OTA firmware and OTA jobs | **Not replicated.** | **Not replicated.** | Consistent with the foundation document's statement that OTA is not supported during DR; the replication processor has no handling for these resource types at all. |

### Disaster Recovery and Regional Failover Replication Triggers

- Replication is driven by change events on the primary region's control-plane resource store: a create, an update, or a delete of any of the resource types above produces one replication attempt.
- Each event carries the full current (or, for a delete, the last known) state of the resource, which the processor maps into a cloud-specific create, update, or delete call or data-store write.
- An unsupported or unrecognized region on the source record, or a resource type the processor does not recognize, causes that event to be treated as a permanently failed replication (routed to the retry queue) without any retry attempt, since there is no code path capable of handling it.

## Disaster Recovery and Regional Failover Data and Persistence Behavior

- **Primary entities:** device groups, devices, rules, routes, and consumer groups each have one logical record per region. The secondary region holds its own copy of the same logical resource, created and kept current by replication rather than by the owning feature's own API.
- **Relation records:** parent-child relationships (device-to-group, rule-to-group, route-to-group, consumer-group-to-group, and consumer-group-to-route) are themselves replicated as separate relation records. For Azure resource types, the Disaster Resource Manager reads the relation from the primary region's relation store and writes a copy of it into the secondary region's relation store; for AWS resource types, equivalent relations are established as a side effect of the control-plane API call made in the secondary region.
- **Relation replication race condition (edge case not covered by the foundation document):** replicating an Azure relation requires first querying the primary region's relation store for the resource's parent. This query is retried a bounded number of times with a backoff delay to tolerate normal eventual-consistency lag between a resource being created and its relation becoming queryable. If the parent relation still cannot be found after those retries, the relation replication is **silently skipped** (logged, not failed) rather than retried further or escalated to the retry queue. A device, route, or consumer group created and replicated in a very tight race with its parent group can therefore end up present in the secondary region's resource store without its parent relation, which would make it undiscoverable through parent-scoped lookups in the secondary region until some later event repairs the relation.
- **Shared resource identifiers:** because replication mode allows a create request to reuse the primary region's resource identifier, a resource's identifier is identical in both regions, which is what lets an application reference the same logical resource consistently whether it is talking to the primary or the secondary region.
- **Credential caching:** access keys issued for the currently active region are cached on the device group's record with their expiry, and are reused across requests until shortly before they expire; access keys explicitly requested for the non-active region are returned but are not cached, since caching is only meaningful for the active region's credentials.
- **No historical event replication:** events and messages recorded before a disaster are not replicated to or retrievable from the secondary region, consistent with the foundation document's statement on historical event harvesting.

## Disaster Recovery and Regional Failover End-to-End Workflows and Asynchronous Events

### Disaster Recovery and Regional Failover Replication Workflow

1. A create, update, or delete against a device group, device, rule, route, or consumer group commits in the primary region's control-plane resource store.
2. The Disaster Resource Manager receives the corresponding change event, resolves the resource's region and resource type, and generates an access token to act on the owning application's behalf.
3. For an AWS resource type, the processor issues the equivalent create, update, or delete call to the IoT Control Plane API in the secondary region, with that API running in replication mode. For a rule, the processor first resolves the rule's parent device group relation; if that relation cannot be resolved, the replication attempt fails immediately without calling the API.
4. For an Azure resource type, the processor writes (or deletes) the resource record directly into the secondary region's data store, and separately replicates or deletes the resource's parent relation (device-to-group, route-to-group, or consumer-group-to-group/route), subject to the relation race condition described above.
5. The API call or data-store write in the secondary region is retried in-process a configured number of times with a fixed delay between attempts if it fails.
6. If every in-process retry attempt fails, the event is recorded as a failed event and, once all events in the current processing batch have been evaluated, every failed event in that batch is published in a single batch to a FIFO replication retry queue, grouped by the identifier of the processing batch that produced them. The receiving application in the secondary region, when it writes a replicated resource via the control-plane API, skips rollback compensation on failure (see the Core DR foundation document's business-rule description of replication mode); a failed replicated write is therefore left as-is rather than unwound, and recovery relies on the retry queue rather than automatic compensation.
7. **FIFO ordering guarantee:** events that originate from the same processing batch are grouped together on the retry queue, which preserves relative ordering within that batch, but the queue does not guarantee ordering across separate batches or across the create/update/delete sequence for a given resource if those operations were split across different processing runs. A delete that fails and lands on the retry queue is not guaranteed to be reprocessed before a later create for the same resource identifier.
8. **No automated re-drain observed:** the inspected repositories contain the code that publishes failed replication events to the FIFO retry queue, but no automated consumer that reads from that queue and re-attempts the replication was found in either repository. Treat draining and reprocessing this queue as an operational/manual action unless a consuming process is confirmed elsewhere.

### Disaster Recovery and Regional Failover Failover and Post-Failback Draining Workflow

| Step | Actor | Action |
| --- | --- | --- |
| 1 | Operations | Declares a disaster, which activates Core DR mode (platform-wide) or Message-Flow DR mode (for the impacted regions) and, independently, directs traffic for the affected region(s) toward the secondary region's endpoints. |
| 2 | Consuming application | Calls the group's Endpoints API to identify the endpoint pair for the group and its rules, and recognizes which region is currently active. |
| 3 | Consuming application | Calls the Access Keys API without an explicit `mode`, receiving credentials for the now-active (secondary) region, and begins consuming from the secondary region's queues. |
| 4 | Operations | Once the primary region recovers, deactivates Core DR or removes the region from the Message-Flow DR impacted list, and redirects traffic back to the primary region. |
| 5 | Consuming application | Resumes consuming from the primary region using default (no `mode`) Access Keys calls. |
| 6 | Consuming application | Separately calls the Access Keys API with `mode=secondary` to obtain credentials still valid for the secondary region, and continues draining any messages left in the secondary region's queues until they are exhausted. This explicit secondary-mode drain is the mechanism that prevents messages from being stranded in the secondary region after failback. |

## Disaster Recovery and Regional Failover Error Handling and Edge Cases

- **Core DR and Message-Flow DR blocked writes:** return 403 ("Not allowed to perform this action in disaster mode"); the full allowed-versus-blocked matrix is in the foundation document.
- **Unresolvable region during Message-Flow DR evaluation:** treated as blocked (403), not allowed, as described above — a fail-safe rather than fail-open behavior.
- **Invalid `mode` on the Access Keys API:** returns a validation error (400) naming the allowed values (`primary`, `secondary`).
- **Topics-delivery groups:** both the Endpoints API and the Access Keys API reject calls for a group configured for MQTT Topics delivery, since there is no queue-based secondary endpoint or queue credential to return for that group.
- **Relation race condition during Azure replication:** as described above, a parent relation that is not yet queryable after the bounded retry window causes that specific relation replication to be silently skipped rather than retried indefinitely or escalated, which is a known gap in replication completeness rather than a reported failure.
- **Replication of an unrecognized resource type or an unsupported region:** fails immediately without any retry attempt and is routed straight to the retry queue.
- **Rollback skipped in replication mode:** a replicated write that fails partway through its orchestrated steps on the secondary region's control-plane API is not automatically compensated; recovery depends on the replication retry path, not the normal Rollback Handler.
- **OTA and firmware resources:** never replicated and never available for provisioning during DR; this is accepted platform behavior, not a defect.
- **No historical event replication or retrieval:** events published before the disaster are not available in the secondary region.
- **Open question — scope of Azure resource replication:** the Disaster Resource Manager unambiguously writes Azure device, device group, route, and consumer-group records directly into the secondary region's control-plane data store and relation store on every create, update, and delete. What could **not** be confirmed from the inspected repositories, architecture decision records, or the available official platform documentation is whether this metadata-level replication also results in a live, functioning secondary-region Azure IoT Hub, Event Hub, or route configuration that a device or application could actually connect to and use during a failover, the way AWS replication provably does by calling the control-plane API to recreate real AWS cloud resources. This is flagged as an open question rather than asserted either way, and should be confirmed with the owning team before being treated as verified platform behavior.
- **Open question — IAM and TID regional failover:** this document's scope is the IoT platform's own DR behavior. Whether IAM and TID (the services IoT depends on for identity, authorization, and device registration) have their own regional failover behavior that could affect IoT's DR posture was not found in the inspected sources and is not addressed here.

## Disaster Recovery and Regional Failover QA Considerations

### Disaster Recovery and Regional Failover Positive Scenarios

- With Core DR active, verify every allowlisted messaging write (`topics`, `shadow`, `outbound_messages`, `direct_methods`, `device_twin`) and every `GET` endpoint still succeeds.
- With Message-Flow DR active for one region only, verify writes targeting an unaffected region succeed normally while writes targeting the impacted region are blocked.
- Create, update, and delete a device group, a device, an AWS rule, and a consumer group, then verify each change is reflected in the secondary region's resource record within the expected propagation time.
- Call the Endpoints API and the default (no `mode`) Access Keys API during normal operation and verify the returned endpoint/credentials correspond to the primary region.
- Simulate failover by activating DR, then verify the Access Keys API without `mode` now returns secondary-region credentials, and that messages can be consumed from the secondary region's queue.
- After simulated failback, call the Access Keys API with `mode=secondary` and verify any messages left in the secondary queue can still be drained.

### Disaster Recovery and Regional Failover Negative Scenarios

- Attempt a provisioning or configuration write (group create, device activation, rule create, OTA job create) while Core DR is active and verify a 403 disaster-mode error.
- Attempt the same writes targeting only the impacted region(s) under Message-Flow DR, and verify unaffected-region writes still succeed.
- Call the Access Keys API with an invalid `mode` value and verify a validation error naming the allowed values.
- Call the Endpoints API and the Access Keys API against a Topics-delivery group and verify both are rejected.
- Force a replication target region to be temporarily unreachable and verify the event exhausts its in-process retries and is published to the retry queue grouped by its processing batch.

### Disaster Recovery and Regional Failover Boundary Scenarios

- Create a resource and immediately delete it (or create a child resource and its parent in near-simultaneous events) to probe the relation replication race condition described above; verify whether the secondary region ends up with an orphaned record lacking its parent relation.
- Toggle Core DR and Message-Flow DR on and off in quick succession and verify writes in flight resolve to a consistent allow/block decision rather than an inconsistent one.
- Drain the secondary queue to empty after failback and verify no further messages appear there once draining is confirmed complete.

### Disaster Recovery and Regional Failover Integration Scenarios

- Verify that a rule replicated through [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) depends on its parent device group ([F01](./feature-device-group-lifecycle.md)) already being replicated, and confirm the behavior when the rule's replication event arrives before its group's.
- Verify that [Application Message Consumption (F10)](./feature-application-message-consumption.md) consumers correctly switch endpoints and credentials end-to-end during a simulated failover and failback, without manual intervention beyond the documented API calls.
- Confirm with the owning team whether Azure secondary-region resources are live and connectable during a failover, to resolve the open question on Azure replication scope.

### Disaster Recovery and Regional Failover Regression Hotspots

- The relation replication race condition on Azure resource types, which fails silently (log-only) rather than retrying or escalating.
- Rollback compensation being intentionally skipped in replication mode, which can leave a partially applied replicated write in the secondary region if later retries also fail.
- The retry queue's batch-scoped FIFO ordering, which does not guarantee cross-batch or cross-operation-type ordering for the same resource.
- OTA and firmware resources being entirely outside the replication processor's resource-type handling.

## Related Knowledge Base Documents

- [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md)
- [Device Activation Lifecycle (F02)](./feature-device-activation-lifecycle.md)
- [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md)
- [Application Message Consumption (F10)](./feature-application-message-consumption.md)
