---
id: feature-system-event-error-notifications
title: Trimble IoT System Event and Error Notifications (F14)
category: feature
domain: messaging
services:
 - System Topic Message Processor
 - Error Handler
status: draft
last_updated: 2026-12-28
tags:
 - system-events
 - presence
 - shadow
 - subscription
 - error-handling
 - multi-group
 - fan-out
 - sqs
 - mqtt-topics
 - aws
---

# Trimble IoT System Event and Error Notifications (F14)

## System Event and Error Notifications Overview and Scope

AWS IoT Core raises its own reserved system events whenever a device connects, disconnects, subscribes, unsubscribes, or updates its device shadow, and it logs rule-execution and connectivity errors separately. The Trimble IoT Platform listens to these AWS-generated signals and re-delivers them to the owning Device Group's consumers as structured notifications, instead of requiring applications to query AWS IoT Core directly. This feature covers four related notification fan-outs:

- **Connect/disconnect (presence) event fan-out:** device connection and disconnection events.
- **Shadow event fan-out:** device shadow (classic and named shadow) update events.
- **Subscription event fan-out:** device subscribe and unsubscribe events, delivered on the same lifecycle channel as presence events.
- **IoT error-log notifications:** AWS IoT Core rule-execution and connectivity error logs, re-delivered to the owning group(s) as structured error events.

Every one of these fan-outs can deliver to more than one Device Group when the device belongs to more than one group (Multi-Group mode). All four fan-outs deliver to the same per-group channel pair established at [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md) activation: a group's lifecycle, shadow, and error SQS queues for SQS-delivery groups, or the group's lifecycle, shadow, and error MQTT topics for Topics-delivery groups.

- **Cloud scope:** AWS only. AWS IoT Core system topics, device shadow, and CloudWatch Logs error subscriptions have no equivalent in this feature's processors on Azure; Azure's own lifecycle, twin, and error Event Hub delivery is activation-time hub routing owned by [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md), not by the AWS-only processors described here.
- **In scope:** presence (connect/disconnect) fan-out, shadow update fan-out, subscription/unsubscription fan-out, device-create and device-delete lifecycle fan-out, and IoT error-log fan-out, including multi-group routing for each.
- **Out of scope (linked):** device shadow CRUD operations themselves — reading, updating, or deleting a shadow document — are owned by [Device State Management (F12)](./feature-device-state-management.md); this document covers only the event that results from a shadow change being fanned out to group consumers. AWS message routing rules and their own per-rule error queue are covered by [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md). Certificate expiry notifications are a separate background processor described in [IoT Services and Components Catalog](../foundation/services-and-components.md). Telemetry validation and Last-Known-State processing are covered in [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).

## System Event and Error Notifications Impacted Services and Components

| Actor / Service / Feature | Role in System Event and Error Notifications | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| AWS IoT Core | Raises the underlying presence, subscription, and shadow system events on its reserved topics, and writes rule-execution and connectivity errors to its log group. | No system events or error logs are produced; this feature has nothing to process. |
| [System Topic Message Processor](../foundation/services-and-components.md) | AWS Lambda triggered by AWS IoT Rules on the connection, subscription, and shadow system topics. Resolves the owning group(s) for the event and fans it out to each group's lifecycle or shadow channel. See [Services and Components Catalog](../foundation/services-and-components.md) for its full trigger and routing contract. | Presence, subscription, and shadow events stop reaching group consumers; devices still connect and update shadows normally. |
| [Error Handler](../foundation/services-and-components.md) | AWS Lambda (Python) triggered by a CloudWatch Logs subscription filter on AWS IoT Core's error log group. Resolves the owning group(s) for the failing device and fans the error out to each group's error channel. See [Services and Components Catalog](../foundation/services-and-components.md). | IoT error-log notifications stop reaching group consumers; the underlying AWS error condition itself is unaffected. |
| [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md) | Owns the Device Group record, its delivery endpoint type (SQS or Topics), and the per-group lifecycle, shadow, and error queue or topic names that both processors read and deliver to. | A group with no delivery endpoint on record, or a deleted per-group queue, causes delivery to silently fail for that group. |
| [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md) | Owns the device-to-group relation(s) that both processors use to resolve which group(s) own a given device (one relation per group in Multi-Group mode). An activated device must exist and be related to a group before its events can be routed anywhere. | An unresolvable device (no relation record, or the relation has not yet propagated) causes the event or error to be dropped for that device. |
| Resource Relations Store (`iot_relations` / `iotrelations`) | Backs the device-to-group lookup both processors query to resolve the owning group(s). | A missing or stale relation misroutes or drops events for that device. |
| Core Resource Store (`iotcore`) | Stores each Device Group's delivery endpoint type and per-group queue/topic metadata, and (for presence events) the device's last-connected and last-disconnected timestamps. | Stale or missing group metadata causes delivery to the wrong channel or no channel. |
| Multi-Group delivery feature flag | Platform-wide configuration flag read by both processors. When on, an event or error can fan out to every group a device belongs to; when off, only the device's first resolved group is used. | With the flag off, a multi-group device's events and errors reach only one of its groups, even though it is active in several. |
| [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) | A separate, per-rule error queue exists for failed rule-action deliveries (telemetry routing failures); this is a different error channel from the per-group error queue/topic this feature delivers IoT error-log notifications to. | Not applicable to this feature; mentioned only to avoid confusing the two error channels. |

## System Event and Error Notifications API Contracts and Inputs

This feature has no public HTTP API surface. Both processors are background consumers of AWS-generated signals, not callable endpoints:

| Trigger | Source | Consuming Processor | Notes |
| --- | --- | --- | --- |
| AWS IoT Rule on the device connection system topic | AWS IoT Core presence event | System Topic Message Processor | Fires on every successful connect. |
| AWS IoT Rule on the device disconnection system topic | AWS IoT Core presence event | System Topic Message Processor | Fires on disconnect, including abnormal/connection-loss disconnects. |
| AWS IoT Rule on the device subscription/unsubscription system topic | AWS IoT Core subscription event | System Topic Message Processor | Delivered on the same lifecycle channel as presence events. |
| AWS IoT Rule on the device shadow update topics | AWS IoT Core shadow event | System Topic Message Processor | Covers both classic (unnamed) and named shadow updates. |
| CloudWatch Logs subscription filter on the AWS IoT Core error log group | AWS IoT Core rule-execution and connectivity error logs | Error Handler | A gzip/base64-encoded log batch that can contain multiple error log entries per invocation. |

Device-create and device-delete lifecycle events are also delivered on the same lifecycle channel as presence/subscription events, but — unlike presence, subscription, and shadow events — they resolve the owning group directly from the event's own payload rather than from the device-to-group relation lookup, since the device record may not yet (create) or no longer (delete) carry an active relation at the moment the event fires.

## System Event and Error Notifications Business Rules, Validations, and State Transitions

### System Event and Error Notifications Preconditions

| Rule | Verified Behavior |
| --- | --- |
| Device must be resolvable to a group | For presence, subscription, and shadow events, the processor looks up the device's AWS IoT thing attributes to get its platform device identifier, then queries the device-to-group relation(s) for that identifier. If no relation is found, the event is dropped for that device (an error is logged; the event is not held or retried from this layer). |
| Device-create / device-delete events resolve the group from the event payload | These two lifecycle event types carry their own group identifier in the event body and look up only that group's delivery endpoint, bypassing the relation lookup used by all other event types. |
| Error-log events require a resolvable trace identifier | An incoming error log entry without a trace identifier is skipped entirely, unless its event type is on a configured fallback list, in which case a new trace identifier is generated for it. |
| Error-log events require a resolvable client/device identifier | The error handler derives the device's client identifier from the error log entry directly, or — when the log entry is a shadow-related error without an explicit client identifier — from the shadow topic's path segment. An identifier shorter than a device identifier's expected length, or one that cannot be found as a registered device, causes the error to be dropped for that message. |
| Error-log events require the device to resolve to a device record and at least one owning group | An unresolvable device, or a device with no device-to-group relation, causes the error log entry to be dropped (logged, not queued for retry). |
| Internal rule-execution errors are filtered out | Error log entries classified as rule-execution failures against the platform's own storage/database delivery actions are intentionally skipped; they are not customer-facing errors and are handled separately (see [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) for that different error channel). |
| Group must have a valid delivery endpoint and, for error events, a recorded error channel | A Device Group record with no delivery endpoint, or (for error-log notifications) no recorded error channel, causes delivery to be skipped for that group with a logged message; it does not fail the overall event or error processing for other resolved groups. |

### System Event and Error Notifications Multi-Group Fan-Out Rules

| Condition | Presence / Subscription / Shadow Fan-Out | IoT Error-Log Fan-Out |
| --- | --- | --- |
| Multi-Group delivery flag off | Delivered to the device's single, first-resolved owning group only. | Delivered to the device's single, first-resolved owning group only. |
| Multi-Group delivery flag on, device in one group | Delivered to that one group. | Delivered to that one group. |
| Multi-Group delivery flag on, device in several groups | Delivered to **every** group the device currently belongs to. | If the error's own MQTT topic path contains a segment matching one of the device's owning group identifiers, delivery narrows to that one group; otherwise the error fans out to **every** owning group. |
| Device-create / device-delete events | Always delivered only to the single group named in the event payload, regardless of the Multi-Group flag. | Not applicable (these are not error-log events). |

The Multi-Group fan-out behavior is **not configurable per group**; it is governed by a single platform-wide flag that both processors read. A group cannot opt in or out of multi-group fan-out individually. The per-group delivery endpoint type (SQS or Topics) and error channel, by contrast, are set once at group activation and inherited automatically by every fan-out this feature performs; there is no separate per-group toggle to enable or disable these notifications once the group is activated.

### System Event and Error Notifications Delivery Channel Resolution

| Group Delivery Endpoint (set at [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md) activation) | Presence / Subscription Delivery | Shadow Delivery | Error Delivery |
| --- | --- | --- | --- |
| SQS | Per-group lifecycle SQS queue | Per-group shadow SQS queue | Per-group error SQS queue |
| Topics | Per-group lifecycle MQTT topic | Per-group shadow MQTT topic | Per-group error MQTT topic |

When a multi-group device fans out to several groups, each target group's own delivery endpoint type is evaluated independently, so the same event can be delivered to one group over SQS and to another group over an MQTT topic in the same fan-out pass.

## System Event and Error Notifications Data and Persistence Behavior

- **No independent persistence of the notification itself:** Neither processor writes the fanned-out event or error to a store of record; the notification exists only as a message placed on the group's queue or published to the group's topic. The regional events store (`iotevents`) used for telemetry harvesting is not populated by this feature; see [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) and [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md) for the harvested-event path, which is separate.
- **Device connection timestamps:** Processing a connect event updates the device's last-connected timestamp on its Core Resource Store record; processing a disconnect event updates its last-disconnected timestamp. These are the only durable, platform-owned side effects of the presence fan-out.
- **Reads of Device Group metadata:** Both processors read the Device Group's delivery endpoint type and, for error events, the group's recorded error channel from the Core Resource Store at delivery time, so a group's delivery configuration change takes effect on the next event without any processor-side cache invalidation step.
- **Reads of the device-to-group relation:** Both processors read from the Resource Relations Store at event-processing time rather than caching it, so relation changes (a device joining or leaving a group) take effect on the device's next event.
- **Eventual consistency risk:** Device activation and the device-to-group relation are written as separate operations (see [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)). An event or error log entry that arrives for a newly activated device before its relation has propagated is dropped rather than retried, because neither processor queues unresolved events for later re-resolution.

## System Event and Error Notifications End-to-End Workflows and Asynchronous Events

### Presence (Connect/Disconnect) Fan-Out Workflow

1. A device connects to or disconnects from AWS IoT Core over MQTT.
2. AWS IoT Core raises the corresponding presence system event on its reserved connection/disconnection topic.
3. An AWS IoT Rule invokes the System Topic Message Processor with the enriched event.
4. The processor looks up the device's platform identifier from its AWS IoT thing attributes, then records the connected or disconnected timestamp on the device's Core Resource Store record.
5. The processor resolves the device's owning group(s) from the device-to-group relation(s): a single group when the Multi-Group flag is off, or every owning group when it is on.
6. For each resolved group, the processor reads that group's delivery endpoint type and delivers the event to the group's lifecycle SQS queue or lifecycle MQTT topic.
7. If a target group's lifecycle SQS queue cannot be found, delivery for that group is skipped and logged; other resolved groups in the same fan-out are unaffected.

### Subscription (Subscribe/Unsubscribe) Fan-Out Workflow

1. A device or application subscribes to or unsubscribes from an MQTT topic on AWS IoT Core.
2. AWS IoT Core raises the corresponding subscription system event.
3. An AWS IoT Rule invokes the same System Topic Message Processor entry point used for presence events.
4. The processor resolves the owning group(s) using the same device-to-group relation lookup and Multi-Group rule as presence events, and delivers the event to each resolved group's lifecycle channel (SQS queue or MQTT topic) alongside presence and lifecycle events.

### Shadow Event Fan-Out Workflow

1. A device or application changes a device's classic or named shadow (see [Device State Management (F12)](./feature-device-state-management.md) for the shadow CRUD operations themselves).
2. AWS IoT Core raises a shadow system event reflecting the update.
3. An AWS IoT Rule invokes the System Topic Message Processor's shadow handling path.
4. The processor resolves the device's platform identifier and its owning group(s), using the same relation lookup and Multi-Group rule as presence and subscription events.
5. For each resolved group, the processor delivers the shadow event to that group's shadow SQS queue or shadow MQTT topic, independent of how the presence/lifecycle channel for the same group is configured.

### Device Create/Delete Lifecycle Fan-Out Workflow

1. A device is activated into, or removed from, a Device Group (see [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md)).
2. The resulting create or delete lifecycle event carries the owning group's identifier directly in its payload.
3. The System Topic Message Processor reads the group identifier from the event payload (not from a relation lookup) and resolves that one group's delivery endpoint.
4. The event is delivered to that single group's lifecycle SQS queue or lifecycle MQTT topic, regardless of the Multi-Group delivery flag.

### IoT Error-Log Notification Fan-Out Workflow

1. AWS IoT Core logs a rule-execution or device-connectivity error to its error log group.
2. A CloudWatch Logs subscription filter delivers a batch of log entries (gzip/base64-encoded) to the Error Handler.
3. For each log entry in the batch, the handler resolves a trace identifier (generating one for a configured set of fallback event types if none is present) and skips the entry entirely if no trace identifier can be resolved.
4. The handler skips entries that are internal rule-execution failures against the platform's own default routing actions, since those are handled through the separate error path described in [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md).
5. The handler derives the failing device's client identifier (directly from the log entry, or from the shadow topic path for shadow-related errors) and looks up the device record; an identifier that cannot be resolved to a registered device causes the entry to be dropped.
6. The handler looks up the device's owning group(s) from the device-to-group relation(s).
7. The handler selects the target group(s) using the Multi-Group fan-out rule: a single group when the device has only one, every owning group when Multi-Group delivery is on and no group-scoped topic segment is found, or the one group whose identifier appears in the error's own topic path when Multi-Group delivery is on and the topic is group-scoped.
8. For each target group, the handler reads that group's recorded error channel and delivery endpoint type and delivers a structured error notification to the group's error SQS queue or error MQTT topic.
9. If a target group's error channel is missing, delivery for that group is skipped and logged.

### Asynchronous Delivery, Retry, and Ordering Behavior

- **Trigger reliability:** The AWS IoT Rules that invoke the System Topic Message Processor, and the CloudWatch Logs subscription filter that invokes the Error Handler, are externally configured; their own retry behavior on a failed Lambda invocation is not verified by this feature's processor code.
- **Delivery semantics:** Delivery to a per-group SQS queue or MQTT topic is at-least-once with best-effort ordering, consistent with the platform-wide model described in [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md). Neither processor sets a FIFO message group, so strict ordering across presence, subscription, shadow, or error events for the same device is not guaranteed.
- **No dedicated dead-letter queue:** Neither the System Topic Message Processor's per-group SQS delivery nor the Error Handler's per-group delivery routes a failed delivery to an application-level dead-letter queue. A delivery exception during the System Topic Message Processor's SQS send surfaces as a processing failure for that invocation; the Error Handler instead catches its outer processing exception and logs it, which can let a CloudWatch Logs batch appear successfully acknowledged even when one or more entries in it failed to process.
- **Per-group queue absence is silent:** For both processors, a target group whose lifecycle, shadow, or error SQS queue cannot be found by name is logged and skipped rather than failing the whole fan-out; this can hide a silently broken notification channel for one group while other groups in the same fan-out continue to receive their events.

## System Event and Error Notifications Error Handling and Edge Cases

- **Unresolvable device on a presence, subscription, or shadow event:** If the device's AWS IoT thing attributes cannot be used to resolve its platform identifier, the processor treats this as a failure for that invocation rather than silently dropping the event.
- **No owning group found:** If the device-to-group relation lookup returns no group for a presence, subscription, or shadow event, the event is not delivered anywhere; this is logged but does not raise a processing-level error.
- **Group record found but missing delivery metadata:** If a resolved group's record has no delivery endpoint or (for errors) no error channel, delivery to that specific group is skipped and logged; it does not block delivery to any other resolved group in the same fan-out.
- **Error log entry with no trace identifier and no fallback event type:** The entry is dropped and logged as missing its trace identifier; most error log shapes require an explicit trace identifier to be processed at all.
- **Error log entry with an unresolvable or too-short client identifier:** The entry is dropped; this can happen for shadow-related errors where the client identifier must be derived from the shadow's MQTT topic path.
- **Internal rule-execution errors:** Errors generated by the platform's own default storage/delivery rule actions are intentionally filtered out of this fan-out, since they belong to the separate per-rule error-queue mechanism described in [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md).
- **Multi-Group flag toggled mid-operation:** Because the flag is read live rather than cached per event, a device that is a member of several groups can have some of its events fan out to all groups and others fan out to only one group if the flag changes between invocations; this is a known behavior, not a defect, but it is relevant to test.
- **Partial-batch error log failures:** Because the Error Handler's outer exception handling is a single catch around the entire decoded CloudWatch Logs batch, a failure partway through processing one log entry can prevent any log entries after it in the same batch from being processed, while the overall Lambda invocation still completes without raising an error back to CloudWatch Logs.
- **Disaster recovery mode:** This feature has no synchronous write path of its own, so Core DR write-blocking (which governs group and device CRUD) does not directly block event or error fan-out. However, fan-out for a device or group depends on the relation and group metadata that DR-blocked operations would otherwise produce or change; see [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md).

## System Event and Error Notifications QA Considerations

### System Event and Error Notifications Positive Scenarios

- Connect and disconnect a device on an SQS-delivery group and on a Topics-delivery group; verify the lifecycle queue message or the lifecycle topic publish in each case, and verify the device's last-connected/last-disconnected timestamp is updated.
- Subscribe and unsubscribe a device from a topic; verify the subscription event arrives on the same lifecycle channel as presence events.
- Update a device's classic shadow and a named shadow; verify each arrives on the group's shadow channel, independent of the group's lifecycle channel configuration.
- Trigger an AWS IoT Core connectivity error and a rule-execution error (one that is not an internal default-action failure) for a device; verify a structured error notification arrives on the group's error channel.
- Activate a device into a group and delete it from a group; verify the create/delete lifecycle event reaches the group named in the event payload.

### System Event and Error Notifications Negative Scenarios

- Send a presence, subscription, or shadow event for a device with no device-to-group relation; verify the event is dropped and no message reaches any queue or topic.
- Send an error log entry with no trace identifier and an event type that is not on the fallback list; verify it is dropped.
- Send an error log entry whose client identifier cannot be resolved to a registered device; verify it is dropped.
- Send an internal rule-execution error against a default storage/delivery action; verify it is filtered out of this feature's error fan-out.
- Target a group whose lifecycle, shadow, or error queue/topic has been deleted or was never created; verify delivery for that group is skipped and logged without affecting other groups in a multi-group fan-out.

### System Event and Error Notifications Boundary Scenarios

- A device that belongs to exactly one group versus a device that belongs to the platform's maximum number of groups under Multi-Group mode, with the flag on; verify fan-out reaches every owning group in the multi-group case.
- An error log entry whose topic path happens to contain a segment that looks like, but is not, one of the device's owning group identifiers; verify the topic-scoped group-matching logic does not misroute to an unrelated group.
- Toggle the Multi-Group delivery flag between two events for the same multi-group device; verify the fan-out behavior changes accordingly for each event, confirming the flag is read live rather than cached.

### System Event and Error Notifications Integration and Asynchronous Scenarios

- Activate a device into a group, then immediately trigger a presence or error event before the device-to-group relation has fully propagated; verify whether the event is dropped (expected, given the non-atomic relation write documented in [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)) and check for a corresponding log entry rather than a silent, unexplained loss.
- Delete a group's per-group lifecycle, shadow, or error queue out of band (without deleting the group itself) and trigger each of the four notification types for a device in that group; verify each is skipped and logged rather than retried.
- Force a CloudWatch Logs batch to contain one malformed error entry followed by valid entries; verify whether the malformed entry blocks processing of the valid entries that follow it in the same batch.
- Re-run the same presence, subscription, shadow, or error event twice (duplicate delivery); verify the platform's at-least-once delivery semantics produce a duplicate notification on the group channel rather than being deduplicated, consistent with [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).

### System Event and Error Notifications Regression Hotspots

- The Multi-Group fan-out rule differs between the lifecycle/shadow fan-out (always fans out to every owning group when the flag is on) and the error fan-out (narrows to a single topic-scoped group when the error's topic path names one); a regression that applies the wrong rule to the wrong channel is easy to introduce and easy to miss in testing.
- Device-create and device-delete events bypass the relation lookup entirely and resolve their group directly from the event payload; a change that accidentally routes them through the relation-lookup path instead could silently change their fan-out behavior for multi-group devices.
- The Error Handler's single outer exception handler around an entire CloudWatch Logs batch risks silently losing entries after a failure point in the same batch.
- Per-group queue/topic absence is logged but not surfaced as an alertable failure in either processor, making a broken notification channel for a single group hard to detect without an explicit queue-depth or log check.

## Related Knowledge Base Documents

- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md)
- [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md)
- [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md)
- [Device State Management (F12)](./feature-device-state-management.md)
