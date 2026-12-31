---
id: service-system-topic-message-processor
title: Trimble IoT System Topic Message Processor Service Integration Contract
category: service
domain: iot
services:
  - System Topic Message Processor
status: draft
last_updated: 2026-12-30
tags:
  - system-topic-message-processor
  - aws-iot-core
  - lifecycle
  - presence
  - subscription
  - shadow
  - multi-group
  - fan-out
  - sqs
  - mqtt-topics
  - aws
---

# Trimble IoT System Topic Message Processor Service Integration Contract

## System Topic Message Processor Service Overview and Ownership

The System Topic Message Processor is an **AWS Lambda function**, deployed under the function name `SystemTopicMessageProcessor`. It lives in the `iot-bg-services` repository alongside the other IoT background processors. It exposes three separate entry points on the same deployed function — one each for connection/presence events, device-shadow events, and subscription/unsubscription events — all backed by the same underlying enrichment-and-fan-out logic.

This service has one owning feature and one supported feature:

- [System Event and Error Notifications (F14)](../features/feature-system-event-error-notifications.md) — the primary owning feature. The System Topic Message Processor is the component that re-delivers AWS IoT Core's own connect/disconnect (presence), subscribe/unsubscribe (subscription), and device-create/device-delete lifecycle events to each owning Device Group's lifecycle channel, and device shadow update events to each owning Device Group's shadow channel.
- [Device State Management (F12)](../features/feature-device-state-management.md) — a supported feature. This processor is not part of F12's shadow read/write request path (that path is owned by the IoT Control Plane API); it separately and asynchronously observes the shadow system-topic events that result from any shadow change — whether made through the Control Plane API or directly by a device — and fans those change notifications out to the owning group(s)' shadow channel so consuming applications can observe shadow activity without polling.

In plain terms, this service is the bridge between AWS IoT Core's own reserved system topics and the Trimble IoT Platform's per-Device-Group notification channels. AWS IoT Core itself has no concept of a Trimble Device Group; this processor is what resolves "which group(s) own this device" and "where should this group's notifications go" for every connection, subscription, and shadow event AWS IoT Core raises, then delivers the enriched event accordingly.

## System Topic Message Processor Trigger Contract

- **Trigger source:** AWS IoT Rules configured against AWS IoT Core's reserved system topics — the device connection and disconnection presence topics, the device subscribe/unsubscribe topics, and the classic- and named-shadow update topics. Each of the processor's three entry points (connection, shadow, subscription) is wired to its own IoT Rule(s) on the corresponding system topic family. `[Requires Clarification: the exact IoT Rule names and the precise AWS IoT Core reserved-topic SQL filters bound to each entry point are defined in infrastructure-as-code outside the application repository and were not available for direct inspection]`.
- **Delivery model:** Single-record, synchronous, push-style invocation. AWS IoT Rules invoke the Lambda directly per matching system-topic message; there is no intermediate queue or stream between AWS IoT Core and this processor, no batching, and no partial-batch-failure reporting (each invocation is one event). Device-create and device-delete lifecycle notifications are delivered through the same connection/subscription lifecycle entry point as presence and subscription events, not through a separate entry point.
- **Ordering and reliability:** Because the trigger is an IoT Rule invoking a Lambda directly (not a FIFO or standard queue), there is no message-group ordering guarantee across events for the same device, and the retry/backoff behavior AWS IoT Core applies to a failed Rule-triggered Lambda invocation is governed by the Rule's own externally configured retry behavior rather than by any logic in this processor. `[Requires Clarification: the configured retry count, backoff policy, and error-action behavior for the IoT Rules that invoke this processor are infrastructure-level settings not present in the application repository]`.
- **Expected payload shape (functional):** Every invocation carries a common enriched event envelope regardless of entry point, with the following functionally significant fields:
  - The originating system topic.
  - A received-timestamp and a trace identifier used for log correlation.
  - The device's AWS IoT Core client (thing) identifier.
  - An event-type classifier (for example, connected, disconnected, created, deleted, or a shadow-update indicator).
  - The event's own message body — for presence/subscription events, AWS IoT Core's system-event payload; for device-create/device-delete lifecycle events, a payload that itself carries the owning group's identifier; for shadow events, the shadow document/delta content from the shadow update.

## System Topic Message Processor Upstream Dependencies

- **AWS IoT Core** is the sole producer of every trigger this processor consumes. It raises a presence event whenever a device connects or disconnects (including abnormal, connection-loss disconnects), a subscription event whenever a device or application subscribes to or unsubscribes from an MQTT topic, and a shadow event whenever a classic or named device shadow is created, updated, or deleted — regardless of whether that shadow change was made through the IoT Control Plane API's shadow endpoints (see [Device State Management (F12)](../features/feature-device-state-management.md)) or directly by the device itself over MQTT.
- **Device-create and device-delete lifecycle events** originate from device activation/deactivation into a Device Group (see [Device Activation and Lifecycle (F02)](../features/feature-device-activation-lifecycle.md)) rather than from AWS IoT Core's own reserved system topics; they carry the owning group's identifier directly in their payload.
- **Preconditions for the trigger to arrive at all:**
  - The device must actually be connected to, or actively exchanging shadow/subscription traffic with, AWS IoT Core; this processor has no polling or scheduled path, so if AWS IoT Core never raises the underlying system event, this processor never runs.
  - The IoT Rule(s) bound to the relevant system topic must be active and correctly scoped; a disabled or misconfigured Rule means the event is never delivered to this processor, independent of anything this processor's own logic does.
  - For connection, subscription, and shadow events, the device's AWS IoT Core thing record must carry a resolvable platform device identifier (read from the thing's attributes) for this processor's downstream group resolution to succeed; this is a precondition evaluated inside the processor's own processing steps (see below), not a precondition on the trigger arriving.

## System Topic Message Processor Processing Steps

The processor runs a common sequence for presence, subscription, and shadow events, with device-create/device-delete events taking a shortened path that skips device-to-group relation resolution.

**Presence (connect/disconnect) and subscription events:**

1. Validate that the inbound event carries a device client identifier and an event-type classifier; a missing value is logged as a warning, but processing continues rather than stopping immediately on this check alone.
2. Look up the device's platform device identifier from its AWS IoT Core thing attributes. If no identifier can be resolved, the invocation fails outright (see Failure, Retry, and Dead-Letter Behavior).
3. For a connect event, record the device's connected timestamp; for a disconnect event, record the device's disconnected timestamp. Subscription events do not update a connection timestamp.
4. Resolve the device's owning Device Group(s) from the device-to-group relation(s): when the platform-wide multi-group delivery feature flag is off, only the device's single, first-resolved group is used; when the flag is on, every group the device currently belongs to is resolved.
5. Parse the event's message body once for the fan-out loop that follows.
6. For each resolved group, read that group's delivery endpoint type (SQS queue or MQTT topic) and deliver the enriched event to that group's lifecycle channel.
7. Log a structured summary of the processed event, including the event type, the resolved group identifier(s) (as a combined list when more than one group was targeted), and timing fields.

**Device-create and device-delete lifecycle events:**

1. Read the owning group identifier directly from the event's own payload rather than from a device-to-group relation lookup, because at the moment a device-create or device-delete event fires, the device's relation record may not yet (create) or no longer (delete) be in place.
2. Look up that one group's delivery endpoint type.
3. Deliver the event to that single group's lifecycle channel, regardless of the state of the multi-group delivery feature flag; this branch is not subject to the flag.

**Shadow events:**

1. Validate that the inbound event carries a device client identifier, an event-type classifier, and a non-null message body; a missing message body fails the invocation outright.
2. Look up the device's platform device identifier from its AWS IoT Core thing attributes. If no identifier can be resolved, the invocation fails outright.
3. Resolve the device's owning Device Group(s) using the same device-to-group relation lookup and the same platform-wide multi-group delivery feature flag used by presence and subscription events.
4. Parse the event's message body once for the fan-out loop that follows.
5. For each resolved group, read that group's delivery endpoint type and deliver the event to that group's shadow channel, independent of how that same group's lifecycle channel is configured — a group can be an SQS-delivery group for lifecycle events and still resolve independently for shadow delivery (in practice both lifecycle and shadow delivery share the same group-level endpoint-type setting, but the two deliveries are evaluated and sent as entirely separate operations).
6. Log a structured summary of the processed shadow event, including the resolved group identifier(s) and timing fields.

**Branching logic tied to feature flags:**

- The only functionally significant branch in this processor's logic is the platform-wide multi-group delivery feature flag, which governs whether presence, subscription, and shadow events fan out to every owning group or only the device's first-resolved group. This flag is read fresh on every invocation rather than cached at the process level, so a flag change takes effect on the very next invocation. See [Multi-Region, Multi-Group, and DR Behavior](#system-topic-message-processor-multi-region-multi-group-and-dr-behavior) below.
- There is no cloud-provider or region branch inside this processor's own logic: it is an AWS-only component, and the AWS region it operates in is fixed by its own deployment configuration rather than varying per invocation.

## System Topic Message Processor Downstream Outputs and Side Effects

- **Device connection timestamps (lifecycle entry point only):** processing a connect event writes the device's connected timestamp, and processing a disconnect event writes the device's disconnected timestamp, to the device's record in the platform's core device store. These are the only durable, platform-owned data writes this processor performs; subscription, shadow, and device-create/device-delete events do not write any connection timestamp.
- **No independent persistence of the notification content:** this processor does not write the fanned-out event or shadow notification itself to any store of record. The notification exists only as the message placed on a group's queue or published to a group's MQTT topic.
- **Messages/events emitted and their consumers:**
  - **Lifecycle channel:** presence events (connect/disconnect), subscription events (subscribe/unsubscribe), and device-create/device-delete lifecycle events are all delivered to the same per-group lifecycle channel — either the group's lifecycle SQS queue or its lifecycle MQTT topic, depending on the group's configured delivery endpoint type. Consuming applications and platform services registered against that group's lifecycle channel receive these notifications.
  - **Shadow channel:** shadow update events (classic and named shadows) are delivered to the per-group shadow channel — either the group's shadow SQS queue or its shadow MQTT topic — independent of the lifecycle channel delivery for the same group.
  - In both cases, when a multi-group device's event fans out to several groups, each target group's own delivery endpoint type is evaluated independently, so the same event can be delivered to one group over its SQS queue and to another group over its MQTT topic in the same fan-out pass.

## System Topic Message Processor Failure, Retry, and Dead-Letter Behavior

- **Unresolvable device identifier (connection/subscription/shadow events):** if the device's AWS IoT Core thing attributes cannot be used to resolve its platform device identifier, the invocation throws and fails outright, rather than being silently dropped. This is a processing-level failure that a QA engineer should expect to surface as a Lambda invocation error, not a quietly skipped event.
- **No owning group found (connection/subscription/shadow events):** if the device-to-group relation lookup resolves no group at all for the device, the invocation fails outright (the underlying relation-resolution logic raises a not-found-style failure), rather than delivering nothing and completing successfully.
- **Group record found but missing a per-channel queue or topic:** when a target group's lifecycle SQS queue, shadow SQS queue, or MQTT delivery cannot be completed (the named queue does not exist, or the MQTT publish does not return a success status), delivery for that specific group is logged and skipped; it does not fail the invocation, and it does not block delivery to any other resolved group in the same fan-out. This is a silent-failure mode from the perspective of the affected group: there is no alertable signal beyond the log entry, so a QA engineer verifying multi-group fan-out should check logs (or the absence of an expected message) per group rather than relying on the invocation's overall success/failure status.
- **Downstream delivery exception (SQS send failure):** if sending a message to a resolved group's SQS queue itself throws (as opposed to the queue simply not existing), the exception propagates and fails the invocation.
- **No dedicated dead-letter queue:** this processor's SQS and MQTT deliveries do not route a failed delivery to an application-level dead-letter queue or table. A delivery exception surfaces as a failed Lambda invocation for that event; there is no secondary dead-letter destination to inspect beyond the Lambda's own invocation error and CloudWatch Logs record for that invocation. See [System Event and Error Notifications (F14)](../features/feature-system-event-error-notifications.md) for the platform-level framing of this behavior.
- **No self-healing, suppression, or reconciliation logic:** unlike some other background processors in the platform catalog, this processor does not attempt to detect or suppress false-positive failures, and it does not retry a failed delivery internally; any retry of the underlying invocation is governed entirely by the invoking IoT Rule's own externally configured retry behavior. `[Requires Clarification: the IoT Rule's configured retry count/backoff and whether a failed invocation is redriven automatically, since this is infrastructure configuration outside the application repository]`.
- **Poison-message / partial-batch behavior:** not applicable. Each invocation processes exactly one event; there is no batch of records to partially succeed or fail within a single invocation.
- **Malformed message body:** if the event's message body cannot be parsed as structured content, parsing fails and the invocation fails outright rather than being delivered as a raw or partially-processed payload.

## System Topic Message Processor Idempotency and Ordering

- **Reprocessing safety:** re-invoking this processor for the same underlying system-topic event is not fully safe for the connection-timestamp side effect — reprocessing a connect or disconnect event overwrites the device's connected/disconnected timestamp with the same value again, which is benign — but it is not safe for the downstream notification itself: because delivery to a group's SQS queue or MQTT topic has no deduplication step, a duplicate invocation produces a duplicate notification on the group's channel. Consuming applications must tolerate at-least-once delivery and duplicate notifications rather than assuming each notification is unique.
- **Device-create/device-delete events** read their target group directly from the event payload on every invocation, so reprocessing one of these events is idempotent with respect to which group it targets (the same group is always resolved), even though it can still produce a duplicate delivered message.
- **Ordering:** message order across presence, subscription, and shadow events for the same device is not guaranteed. This processor does not set a FIFO message-group attribute on its SQS deliveries, and the MQTT publish path carries no sequencing guarantee either. A rapid connect/disconnect/shadow-update sequence for the same device can arrive at a consuming application out of order. Consuming applications that depend on strict event ordering must reconcile order themselves (for example, using the event's own received-timestamp field) rather than relying on delivery order.

## System Topic Message Processor State Owned and Observable

- **Fields owned:** this processor is the sole writer of the device's connected and disconnected timestamp fields in the platform's core device store; no other service updates these two fields as part of normal lifecycle processing. It owns no other durable field, table, or collection — it does not own the device-to-group relation, the Device Group's delivery endpoint configuration, or any shadow document (AWS IoT Core's Device Shadow service, not this processor, is the system of record for shadow content; see [Device State Management (F12)](../features/feature-device-state-management.md)).
- **How a QA engineer can verify success or failure without source access:**
  - Check the device's connected/disconnected timestamp fields on its core device record after a connect/disconnect test, to confirm the presence fan-out ran and updated state as expected.
  - Check the target group's lifecycle SQS queue (message present, queue depth) or subscribe to its lifecycle MQTT topic to confirm a presence, subscription, or device-create/device-delete notification was delivered.
  - Check the target group's shadow SQS queue or shadow MQTT topic to confirm a shadow-update notification was delivered, independent of the lifecycle channel check above.
  - Check this Lambda's CloudWatch Logs for the trace identifier and group identifier fields logged per invocation, which show which group(s) were targeted and whether a per-group delivery was skipped (queue/topic not found) versus the invocation failing outright (unresolvable device, no owning group, delivery exception).
  - Because there is no dead-letter destination, the absence of an expected message on a group's channel — with no corresponding invocation-level error — should be followed up by checking the invocation logs for a per-group "queue/topic not found" entry rather than assuming a hard failure occurred.

## System Topic Message Processor Multi-Region, Multi-Group, and DR Behavior

- **Multi-group fan-out is central to this service.** A single, platform-wide feature flag — read fresh on every invocation rather than cached — governs whether a multi-group device's presence, subscription, and shadow events reach every Device Group it belongs to, or only its single, first-resolved group:
  | Multi-group delivery flag | Device in one group | Device in several groups |
  | --- | --- | --- |
  | Off | Delivered to that one group. | Delivered to only the device's first-resolved group; the device's other groups receive nothing for that event. |
  | On | Delivered to that one group. | Delivered to **every** group the device currently belongs to. |
  - This behavior applies identically to presence (connect/disconnect), subscription (subscribe/unsubscribe), and shadow events — the same device-to-group relation resolution and the same flag check govern all three.
  - **Device-create and device-delete lifecycle events are the one exception:** they always resolve and deliver to the single group named in the event's own payload, regardless of the multi-group delivery flag's current value, because these two event types bypass the relation lookup entirely.
  - Because the flag is read live on every invocation (not cached for the life of a warm execution environment), a flag toggle between two events for the same multi-group device can produce different fan-out behavior for each event — this is expected behavior, not a defect, and is a specific scenario worth testing deliberately.
  - When a multi-group event fans out to several groups, each target group's delivery endpoint type (SQS or MQTT topic) is evaluated independently per group, so a single fan-out pass can simultaneously deliver to one group's SQS queue and another group's MQTT topic.
- **Multi-region behavior:** this processor's AWS region is fixed by its own deployment configuration (region and DynamoDB region are set independently in configuration, allowing the device-state table to be read from a different region than the Lambda itself runs in, if configured that way). There is no cross-region fan-out, replication, or region-selection branch inside the processor's own logic; it operates against the single region's AWS IoT Core instance and device/relation stores it is deployed against.
- **Disaster recovery behavior:** no DR-mode-specific or Replication-Mode-aware branching exists in this processor's logic. It has no synchronous write path that Core DR write-blocking would need to guard, and it continues to process whatever system-topic events AWS IoT Core raises in its own region. However, like the rest of [System Event and Error Notifications (F14)](../features/feature-system-event-error-notifications.md), its ability to resolve a device's owning group(s) depends on device-to-group relation and Device Group metadata that DR-blocked write operations would otherwise produce or change; see [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md). `[Requires Clarification: whether this processor is expected to pause, redirect, or otherwise change behavior during an active DR failover for its own region, since no such branching is implemented in its code]`.

## System Topic Message Processor Related Knowledge Base Documents

- [System Event and Error Notifications (F14)](../features/feature-system-event-error-notifications.md)
- [Device State Management (F12)](../features/feature-device-state-management.md)
- [Device Group Lifecycle (F01)](../features/feature-device-group-lifecycle.md)
- [Device Activation and Lifecycle (F02)](../features/feature-device-activation-lifecycle.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [Background Service Knowledge Index](./README.md)
