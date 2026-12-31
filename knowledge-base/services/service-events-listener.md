---
id: service-events-listener
title: Events Listener — Legacy Profiles Deletion Event Integration Contract
category: service
domain: iot
services:
  - Events Listener
status: draft
last_updated: "2026-12-31"
tags:
  - events-listener
  - profiles
  - legacy
  - device-deletion
  - trimble-event-service
  - websocket
  - f25
---

# Events Listener — Legacy Profiles Deletion Event Integration Contract

## 1. Service Overview and Ownership

**Events Listener** is a long-running worker (a continuously running hosted process, not a request/response web API and not an AWS Lambda or Azure Function) that lives in the `iot` repository — the same repository as the synchronous IoT Control Plane API — rather than in the `iot-bg-services` background-processor repository. It is cataloged in the [IoT Services and Components Catalog](../foundation/services-and-components.md) under **Control-Plane Deployable Services** rather than under the background-services-by-functional-area tables, because it ships and deploys alongside the control-plane codebase. It is nonetheless documented using the Standard Background Service Document Template per the services deep-dive backlog in the [Background Service Knowledge Index](./README.md), because its trigger, failure, and idempotency behavior is exactly the kind of integration contract that template is designed to capture.

**Owning feature:** **F25 Legacy Profiles Deletion Cleanup**. As of this writing, F25 has **no published feature document** in the [Feature Knowledge Index](../features/README.md) — it appears only as a P2 backlog entry in the [NexQA IoT Feature Discovery and Prioritization Plan](../../plans/iot-feature-inventory-plan.md). Until that feature document is written, this service document is the only place this capability is described in the Knowledge Base. In brief, F25 covers the intake of legacy Trimble Profiles deletion events and the resulting deletion of the corresponding IoT device record, on either the current device path or the legacy device path, so that deleting a Profile upstream does not leave an orphaned IoT device resource behind. This section should be replaced with a link to the F25 feature document once one is published.

**Plain-language purpose:** Events Listener keeps IoT device records in sync with the legacy Trimble Profiles system by watching for Profile deletion notifications and deleting the matching IoT device (current or legacy) whenever one is found, so that removing a Profile does not strand an orphaned IoT device.

## 2. Trigger Contract

Events Listener does not use a queue, stream, or scheduled trigger. It holds a **continuous subscription** to the [Trimble Event Service](../foundation/platform-dependencies.md) over a WebSocket connection, using a consumer workflow scoped to a single event namespace, event name, and event version representing legacy Profiles events. The service repeatedly polls this subscription on a fixed short interval for as long as the process is running; this polling loop is the functional equivalent of "always listening" from a QA perspective — there is no idle/wake cycle a tester needs to account for, only connect/disconnect state.

- **Delivery model:** Push-style delivery over the open WebSocket connection, surfaced to the service as a batch of response messages per poll. Each batch can contain more than one event; events in a batch are processed one at a time, in the order delivered.
- **Ordering guarantees:** No ordering guarantee beyond "as delivered by the Trimble Event Service" is enforced by Events Listener itself; see [Section 7](#7-idempotency-and-ordering).
- **Expected payload shape (functional terms):** Each event carries an event type and an event data payload. Events Listener only acts on events whose type indicates a **deletion**; any other event type on the same subscription is logged and skipped with no side effect. For a deletion event, the payload must carry a resource identifier (a Trimble Resource Name) from which Events Listener extracts the underlying device identifier. If that identifier cannot be parsed as a valid device identifier, the event is logged as invalid and skipped with no side effect.

## 3. Upstream Dependencies

- **Producer:** The legacy Trimble Profiles system publishes a deletion notification to the Trimble Event Service whenever a Profile (device) is deleted. Events Listener is a pure consumer of this event; it does not call back into Profiles and has no way to request a replay of a missed event on its own.
- **Preconditions for the trigger to arrive at all:**
  - The deletion must originate from the **legacy Profiles** system. Deletions that occur entirely within modern Trimble IAM (the Profiles successor) are outside this event channel; see the [IoT Platform Dependencies](../foundation/platform-dependencies.md) document for the Profiles-to-IAM transition context.
  - Events Listener's WebSocket subscription to the Trimble Event Service must be connected. If the connection is down, events published during the outage are not received by this instance; whether the Trimble Event Service's retention window allows a reconnecting consumer to catch up on events published while disconnected is `[Requires Clarification: Trimble Event Service redelivery/replay behavior on reconnect after an outage]`.
  - For the deletion to actually result in an IoT-side delete call, the IoT device record referenced by the event's resource identifier must already exist in the IoT Core Resource Store with a recognized resource type (current device or legacy device). If no matching record exists, or the record has no resource type recorded, Events Listener treats this as a no-op (logged as an invalid resource, not as an error).

## 4. Processing Steps

On a successful run, for each event received that is a deletion event with a parseable device identifier:

1. Look up the device identifier in the IoT Core Resource Store to determine whether it is known to IoT at all, and if so, which resource type it was registered under (current device or legacy device).
2. If no record is found, or the record has no resource type, log the event as an invalid/unrecognized resource and take no further action. This is the expected, non-error outcome for Profiles deletions that do not correspond to any IoT device.
3. If a record is found, obtain a service-to-service access token from the Trimble Identity service using Events Listener's own client credentials (not an end-user or application token). This corresponds to the "events-listener admin" privileged service identity referenced in the IoT authorization model.
4. Reuse a previously obtained access token if it has not yet expired, rather than requesting a new one for every event; otherwise request and cache a fresh token.
5. Branch on the device's recorded resource type:
   - If the device is a **current (modern) IoT device**, call the IoT Control Plane's standard device-delete operation for that device identifier.
   - If the device is a **legacy IoT device**, call the IoT Control Plane's legacy device-delete operation for that device identifier instead.
   - If the resource type is neither of these two recognized values, log the event as an invalid resource and take no further action.
6. Treat only an HTTP "No Content" success response from the delete call as a confirmed deletion. Any other response status is logged as a delete failure (with the status and response body captured for diagnostics), but is not automatically retried by Events Listener itself.

There is no cloud-provider or region branching inside Events Listener's own processing logic; the branching that exists is purely current-device-path versus legacy-device-path, determined by what was already recorded for that device in the Core Resource Store (not by anything in the event payload itself). Whether the downstream current-device-delete and legacy-device-delete operations themselves branch internally by cloud provider (AWS versus Azure) is governed by the owning feature's device-deletion business rules, not by Events Listener, and should be documented in the F25 feature document once it exists.

## 5. Downstream Outputs and Side Effects

- Events Listener does not write to the IoT Core Resource Store, or any other store, directly. It only **reads** the Core Resource Store to resolve a device's resource type, then calls the IoT Control Plane API's device-delete or legacy-device-delete operation to perform the actual deletion. All authoritative state changes (device record removal, associated cleanup such as certificates, policies, or group associations) are owned and performed by the IoT Control Plane API's device-deletion logic, not by Events Listener itself.
- Events Listener emits no further downstream messages, events, or notifications of its own; it is a terminal consumer of the Profiles deletion event for this flow; it does not re-publish an "IoT device deleted" event for other consumers. `[Requires Clarification: whether any other service or platform consumer expects a follow-on notification once Events Listener completes a deletion]`.
- Events Listener produces structured log entries (including the device identifier, response status, and response body on failure) as its only observable artifact beyond the delete call itself.

## 6. Failure, Retry, and Dead-Letter Behavior

- **Non-204 response from the delete call:** Logged as an error with the response status and body; Events Listener does **not** retry this specific event and continues... but see the next point for an important caveat about what "continues" means in practice.
- **Unhandled exception while processing a single event** (for example, a network failure calling the Identity service or the IoT Control Plane API): the exception is logged, then re-raised out of the per-event handling code. Because this happens inside the loop that processes all events in the current batch, an exception on one event **stops processing of the remaining events in that same batch** — they are not attempted. Any events already consumed before the exception are not automatically reprocessed on reconnect; whether the Trimble Event Service's own acknowledgment model causes an unacknowledged batch to be redelivered is `[Requires Clarification: Trimble Event Service acknowledgment/redelivery contract for Events Listener's consumer workflow]`.
- **Connection-level failure on the WebSocket subscription itself:** Events Listener's underlying event-client library is configured with a fixed connection-retry count for re-establishing the subscription. If retries are exhausted, the error propagates out of the worker's main execution loop.
- **Process-level failure:** The hosting configuration is set so that an unhandled exception escaping the worker's main execution loop stops the entire host process (the whole container exits), not just the one failing operation. This means a sufficiently severe failure (for example, exhausted connection retries) takes down the entire Events Listener instance for that environment/region until it is restarted.
- **Container-level recovery:** Events Listener runs as a managed container service (see [Section 1](#1-service-overview-and-ownership) for runtime context) with a configured desired task count. A QA engineer should expect the underlying container orchestration to automatically replace/restart an exited Events Listener task to maintain the desired count, which is the de facto "restart policy" for this service; the exact restart delay and any backoff behavior beyond that is `[Requires Clarification: container orchestration restart backoff timing for an exited Events Listener task]`.
- **No application-level dead-letter queue:** Unlike several AWS Lambda background processors in this platform, Events Listener has no dead-letter queue or dead-letter table of its own. A failed or skipped deletion is only discoverable through Events Listener's own logs (and, indirectly, by the IoT device record still existing in the Core Resource Store when it was expected to be gone).

## 7. Idempotency and Ordering

- **Idempotency:** Reprocessing the same Profiles deletion event again is safe. If the referenced device has already been deleted, the IoT Control Plane delete call returns a non-success status (the device is no longer found), which Events Listener logs as a failure but which has no further side effect — the device stays deleted either way. There is no database write performed directly by Events Listener that could be duplicated.
- **Ordering:** Events Listener does not enforce or rely on any particular delivery order across events. Each deletion event is independent (one device identifier per event), so out-of-order delivery across different devices has no correctness impact. Out-of-order delivery of two events for the *same* device identifier (for example, a stale duplicate delivered after a more recent one) has no additional risk beyond the first point above, because the end state (device deleted) is the same regardless of delivery order.

## 8. State Owned and Observable

- Events Listener owns no persistent store of its own. It reads the IoT Core Resource Store's resource-type field for a device identifier, and it is the only consumer of the Profiles deletion event for the purpose of triggering IoT-side cleanup, but the resulting device-record deletion is written and owned by the IoT Control Plane API's device-deletion logic, not by Events Listener.
- **How a QA engineer can verify success or failure without source access:**
  - Check whether the IoT device record for the affected device identifier still exists in the Core Resource Store after the Profile deletion — if it is gone, the deletion succeeded; if it is still present, something in the chain (event delivery, resource-type lookup, token retrieval, or the delete call itself) did not complete.
  - Check Events Listener's service logs for the device identifier: an "invalid resource" log line means the device was not recognized (never registered in IoT, or had no resource type recorded) and no delete was attempted; a logged non-success response status on the delete call means the delete call was made but was rejected or failed; a logged exception means processing of that event (and potentially the rest of that batch) was aborted.
  - There is no queue depth or dead-letter entry to check for this service, unlike most AWS Lambda background processors in this platform; log inspection is the only failure-visibility mechanism.

## 9. Multi-Region, Multi-Group, and DR Behavior

Events Listener is deployed per environment (for example, dev, qa, pt, stage, prod), each pointed at a single region and a single Trimble Event Service endpoint for that environment. Whether legacy Profiles deletion events for all IoT-supported AWS and Azure regions are delivered through this single per-environment subscription, or whether additional regional instances of Events Listener exist to cover other regions, is `[Requires Clarification: whether Events Listener runs one global/primary-region instance per environment or multiple regional instances, and how that maps to the multi-region device footprint described in the IoT Platform Dependencies document]`. No group-scoped or multi-group behavior applies to this service: it operates purely on device identifiers resolved from Profiles deletion events, independent of group membership. No disaster-recovery-specific behavior (replication-mode bypass, DR failover handling, or secondary-region fallback) was found in the inspected source for Events Listener; treat DR-mode behavior as not applicable unless a future feature document for F25 states otherwise.

## 10. Related Knowledge Base Documents

- [Feature Knowledge Index](../features/README.md) — F25 Legacy Profiles Deletion Cleanup has no published feature document yet; this service document is the primary source for Events Listener's integration contract until one is written.
- [NexQA IoT Feature Discovery and Prioritization Plan](../../plans/iot-feature-inventory-plan.md) — source of the F25 backlog entry and the P2 service deep-dive priority for Events Listener.
- [IoT Services and Components Catalog](../foundation/services-and-components.md) — one-line catalog entry for Events Listener under Control-Plane Deployable Services.
- [IoT Platform Dependencies and Integration Boundaries](../foundation/platform-dependencies.md) — Trimble Event Service, Trimble Identity, and legacy Profiles dependency context.
- [Background Service Knowledge Index](./README.md) — deep-dive backlog tracking this and other background service documents.
- [Trimble IoT Knowledge Base Index](../README.md)
