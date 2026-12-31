---
id: feature-certificate-expiry-notifications
title: Trimble IoT Certificate Expiry Notifications (F16)
category: feature
domain: security
services:
 - IoT Control Plane API
 - Certificate Due Manager
status: draft
last_updated: 2026-12-28
tags:
 - certificate-expiry
 - certificate-due-manager
 - due-record
 - notifications
 - mqtt
 - sqs
 - event-hub
 - dead-letter-queue
 - multi-group
 - aws
 - azure
---

# Trimble IoT Certificate Expiry Notifications (F16)

## Certificate Expiry Notifications Overview and Scope

Certificate Expiry Notifications is a background capability that warns applications, ahead of time, that a device's X.509 certificate is approaching expiration, so the certificate can be renewed before the device loses connectivity. The capability has no public HTTP surface of its own: it reacts entirely to device records already created or updated through [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md) and to the certificate lifecycle covered by [Bootstrap Provisioning and Certificate Rotation (F05)](./feature-bootstrap-certificate-rotation.md), and it delivers its warnings through the per-group lifecycle channel defined by [Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md).

The capability is implemented by **Certificate Due Manager**, a background processor with two independent stream-triggered handlers:

- **Due-record scheduling handler:** reacts to device record changes and schedules (or removes) a due record that tracks when the next expiry reminder is owed.
- **Due-record notification handler:** reacts when a scheduled due record's time arrives and sends the expiry-reminder notification to every group the device belongs to, then schedules the next, shorter-lead-time reminder if one remains.

- **Cloud scope:** AWS and Azure. The device's own region decides which notification channel the notification handler uses (AWS MQTT/SQS, or Azure Event Hubs); a device's own region, not the notification handler's deployment region, is what is checked.
- **In scope:** scheduling a device's first due record on creation and on certificate change, computing successive shorter-lead-time due records, fanning the expiry notification out to every group associated with the device, and dead-lettering failed notification batches.
- **Out of scope (linked):** issuing, rotating, or validating the certificate itself ([Bootstrap Provisioning and Certificate Rotation (F05)](./feature-bootstrap-certificate-rotation.md); [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md)), the device-to-group relationship and the group's delivery-endpoint choice ([Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md)), and MQTT authorization for any application that consumes the notification ([Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)).

For the platform-wide asynchronous model this capability participates in, see [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).

## Certificate Expiry Notifications Actors and Dependencies

| Actor / Service / Feature | Role in Certificate Expiry Notifications | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md) | Creates and updates the device record, capturing the certificate's issuer, subject, expiration date, and thumbprint. Its create, certificate-rotation, and delete operations are what the scheduling handler reacts to. | No device record change means no due record is scheduled, updated, or removed. |
| [Bootstrap Provisioning and Certificate Rotation (F05)](./feature-bootstrap-certificate-rotation.md) | Device-initiated certificate rotation (bootstrap) ends by updating the same device record through F02's certificate-rotation path, so a bootstrap rotation re-triggers scheduling the same way an application-driven certificate update does. | A rotated certificate that somehow bypasses the device record update would leave a stale due record pointing at the old expiration date. |
| [Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md) | Supplies, per group, the region/cloud, the lifecycle delivery endpoint (AWS SQS queue or AWS MQTT topic; Azure lifecycle Event Hub and namespace), used to deliver the notification. | A group whose lifecycle endpoint is missing or misconfigured fails every expiry notification addressed to that group. |
| Certificate Due Manager (due-record scheduling handler) | Computes and stores the next due record for a device on device-record insert, on a certificate change on modify, and removes the due record on device delete. | A device never gets an expiry reminder scheduled, or an existing schedule is left pointing at an outdated certificate. |
| Certificate Due Manager (due-record notification handler) | Fires when a due record's scheduled time is reached, resolves the device's group(s), publishes one notification per group over that group's own channel, and schedules the next shorter-lead-time due record. | Reminders stop being delivered, or the chain of successively shorter reminders breaks after the first one. |
| Device-to-group relation data | Identifies which group(s) a device belongs to, read at notification time. | A missing relation for a device fails the whole due record as an error (dead-lettered), rather than delivering a partial notification. |
| Application / integrating system | Consumes the expiry notification from the group's lifecycle channel and initiates certificate renewal (bootstrap rotation or an application-driven certificate update). | Certificates expire undetected, and devices eventually lose the ability to authenticate. |

## Certificate Expiry Notifications Functional Capabilities

- **Schedule the first due record for a device** (Asynchronous; AWS and Azure). Triggered when a device record is created with a certificate expiration date in the future.
- **Reschedule on certificate change** (Asynchronous; AWS and Azure). Triggered only when a device record update changes the stored certificate's thumbprint; an update that leaves the certificate thumbprint unchanged does not reschedule.
- **Remove the schedule on device deletion** (Asynchronous; AWS and Azure). Triggered when the device record is removed.
- **Send an expiry-reminder notification for every window in the lead-time schedule, until the certificate expires or is rotated** (Asynchronous; AWS and Azure). Each reminder fans out to every group currently associated with the device.
- **Dead-letter a failed scheduling or notification attempt** (Asynchronous; AWS and Azure). Failed stream records from a batch are serialized and sent to an application-level dead-letter queue.

## Certificate Expiry Notifications Business Rules, Validations, and State Transitions

### Certificate Expiry Notifications Due-Record Scheduling Rules

| Rule | Verified Behaviour |
| --- | --- |
| Trigger scope | Only device records are considered; group records and other resource types on the same change stream are ignored. |
| Required data | The device record must carry a certificate expiration date. Its absence fails the scheduling attempt as an error (dead-lettered), not as a silent skip. |
| Already-expired certificate | If the certificate's expiration date is already in the past at the time the device record is created, no due record is scheduled and the condition is logged; no reminder is ever sent for that device unless the certificate is later rotated. |
| Lead-time schedule | A platform-configured, ordered list of lead times before expiration (documented default: 6 months, 3 months, 1 month, 15 days, 7 days, and 1 day) is evaluated from the longest lead time to the shortest. The first lead time that still lands in the future, relative to the expiration date, becomes the device's first scheduled due record. |
| No lead time fits | If every configured lead time, subtracted from the expiration date, falls in the past (the certificate expires sooner than even the shortest configured lead time), no due record is scheduled and the condition is logged. The device receives no expiry reminder at all for that certificate. |
| Reschedule on certificate change | An update to an existing device record only re-runs scheduling (as if it were a new device) when the stored certificate thumbprint differs from the previous one. The existing due record, if any, is overwritten with a schedule computed from the new expiration date. An update that does not change the certificate thumbprint is skipped with no scheduling change. |
| Device deletion | The due record for the device, if one exists, is removed. Deleting a due record that does not exist is treated as a failure and dead-lettered. |

### Certificate Expiry Notifications Due-Record Firing and Chaining Rules

| Rule | Verified Behaviour |
| --- | --- |
| Firing trigger | A due record fires when its scheduled time is reached and the record is removed from the due-record store (documented as time-to-live based expiry on the due-record store). |
| Required data at firing time | The device record must still exist and must still carry a region and a certificate expiration date; either missing fails the due record as an error. |
| Group resolution | The device's associated group(s) are looked up through the device-to-group relation data. A device with no resolvable group relation fails the due record as an error. |
| Single-group vs multi-group resolution | Whether the notification handler looks up only the device's first associated group or all of its associated groups is controlled by the same platform multi-group feature flag that governs multi-group device activation in [F02](./feature-device-activation-lifecycle.md). |
| Chaining to the next reminder | After every group notification for the current due record succeeds, if the lead-time schedule has a next, shorter lead time, a new due record is computed from the certificate's expiration date and the next lead time, and saved in place of the fired one. If the fired due record was already the shortest configured lead time, no further due record is scheduled for that certificate. |
| Chaining failure | If any group notification for the current due record fails, the next due record is **not** scheduled; the whole due record is treated as a failed stream record and dead-lettered instead. |

### Certificate Expiry Notifications Channels by Cloud and Group Delivery Endpoint

| Device Region | Group's Delivery Endpoint | Notification Channel |
| --- | --- | --- |
| AWS | Topics | MQTT publish to the group's lifecycle topic (the same topic used for AWS system lifecycle events). |
| AWS | SQS (default) | Message sent to the group's lifecycle SQS queue. |
| Azure | Not applicable (Azure groups do not choose a delivery-endpoint type) | Event sent to the group's lifecycle Event Hub, on the group's Event Hub namespace. |

### Certificate Expiry Notifications State Model

A device's certificate-expiry schedule has three logical states: **No schedule** (no due record exists — either the device has no certificate expiration date, the certificate was already expired at creation time, or no configured lead time fit), **Scheduled** (a due record exists, waiting for its scheduled time), and **Exhausted** (the shortest configured lead time has fired and no further due record was created). A certificate rotation (thumbprint change) at any point moves the device back to **Scheduled** with a schedule computed from the new expiration date, regardless of its prior state.

## Certificate Expiry Notifications Data and Persistence Behavior

- **Due-record store:** one logical due record per device (keyed by device ID), holding the current lead-time label, the next lead-time label (or none, if the current one is the shortest configured), the computed due date/time, and the registration time used for the notification payload's registration timestamp. Saving a due record for a device that already has one overwrites it; the store does not keep history of earlier due records for the same device.
- **Device/group records:** read-only from this capability's perspective. The certificate's issuer, subject, expiration date, and thumbprint, and the device's region, are read from the device record maintained by [F02](./feature-device-activation-lifecycle.md). The lifecycle delivery endpoint and, for Azure, the namespace endpoint, are read from the group record maintained by [F01](./feature-device-group-lifecycle.md).
- **Device-to-group relation data:** read-only. Used to resolve which group(s) to notify; owned by [F01](./feature-device-group-lifecycle.md)/[F02](./feature-device-activation-lifecycle.md).
- **Ordering and consistency:** the two Certificate Due Manager handlers are independent, asynchronous stream consumers; there is an unavoidable delay between a device create/update and the first due record existing, and between a due record's scheduled time and the notification actually being delivered. See [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md) for the platform's general eventual-consistency expectations.

## Certificate Expiry Notifications End-to-End Workflows and Asynchronous Events

### Certificate Expiry Notifications Due-Record Scheduling Workflow

1. An application activates a device, rotates a device's certificate, or deletes a device through [F02](./feature-device-activation-lifecycle.md) (including a device-initiated rotation that completes through the same path via [F05](./feature-bootstrap-certificate-rotation.md)).
2. The device record change stream delivers the change to the Certificate Due Manager's scheduling handler.
3. **On device creation:** the handler reads the certificate's expiration date and, if it is still in the future, walks the configured lead-time schedule from longest to shortest to find the first lead time that still lands in the future, then saves a due record for that lead time.
4. **On device update:** the handler compares the certificate thumbprint in the update against the previous value. A changed thumbprint repeats step 3 against the new expiration date, overwriting any existing due record. An unchanged thumbprint is skipped.
5. **On device deletion:** the handler removes the device's due record, if any.
6. **On failure** (missing expiration date on create, a thumbprint comparison that cannot be evaluated, or a delete for a record that is not found), the stream record is added to a batch of failed records for the invocation and dead-lettered as described below.

### Certificate Expiry Notifications Due-Record Firing and Multi-Group Fan-Out Workflow

1. A previously scheduled due record's time arrives and the due-record store emits a removal event for it.
2. The change stream delivers the removed due record to the Certificate Due Manager's notification handler.
3. The handler loads the device record and confirms it still has a region and a certificate expiration date.
4. The handler resolves the device's associated group(s): one group if the multi-group feature flag is off, or every associated group (up to the platform's relation page size) if it is on.
5. **For each associated group, independently:** the handler loads that group's record and publishes one expiry-reminder notification addressed to that group's own lifecycle delivery endpoint. A multi-group device therefore receives **one notification per group, not one consolidated notification**, and the delivery channel for each notification is decided by that specific group's own delivery-endpoint configuration, not by a single setting for the device.
 - **AWS, group's delivery endpoint is Topics:** the notification is published as an MQTT message to the group's lifecycle topic (the same topic AWS system lifecycle events use; see [F01](./feature-device-group-lifecycle.md) and [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)).
 - **AWS, group's delivery endpoint is SQS (the default):** the notification is sent as a message to the group's lifecycle SQS queue.
 - **Azure:** the notification is sent as an event to the group's lifecycle Event Hub, on the group's Event Hub namespace.
6. If every group notification for this due record succeeds, and the fired lead time is not the shortest configured one, the handler computes and saves the next due record using the certificate's expiration date and the next lead time in the schedule.
7. If the fired lead time was already the shortest configured one, no further due record is scheduled; the certificate-expiry schedule for that device is exhausted until the certificate is next rotated.
8. **On failure** (device not found, missing device data, unresolvable group relation, a referenced group record not found, or a failed publish to any one group's channel), the entire due record is treated as a failed stream record for this invocation — including every group that was successfully notified before the failure — and the next due record is **not** scheduled. The failed record is dead-lettered as described below.

## Certificate Expiry Notifications Error Handling and Edge Cases

### Certificate Expiry Notifications Dead-Letter Outcomes

| Failure | Next Due Record Scheduled? | Where the Failed Record Ends Up |
| --- | --- | --- |
| Scheduling handler: missing certificate expiration date on create | Not applicable | Dead-lettered with the rest of the invocation's failed records. |
| Scheduling handler: certificate thumbprint unchanged on update | Not applicable (by design, not a failure) | Not dead-lettered; the update is simply skipped. |
| Scheduling handler: delete of a non-existent due record | Not applicable | Dead-lettered. |
| Notification handler: device not found, or missing region/expiration date | No | Dead-lettered. |
| Notification handler: device-to-group relation not resolvable | No | Dead-lettered. |
| Notification handler: a referenced group record not found | No | Dead-lettered. |
| Notification handler: publish to one group's channel fails (single- or multi-group) | No — applies to the whole due record, even groups already notified successfully | Dead-lettered. |
| Notification handler: every group notified successfully | Yes, if the fired lead time was not the shortest configured one | Not dead-lettered. |
| Dead-letter queue send itself fails | N/A | Logged only; the invocation does not fail and the original failure is not guaranteed to be recoverable from the dead-letter queue. |

- **Dead-letter destination and content:** both Certificate Due Manager handlers collect every failed stream record from an invocation's batch and send them, serialized together as a batch, to a configured application-level dead-letter queue. A send failure to the dead-letter queue itself is logged, not retried, and does not fail the invocation — meaning the originally failed record can be lost from view rather than guaranteed to land in the dead-letter queue.
- **No redrive back into processing:** a dead-lettered scheduling or notification failure is not automatically retried or replayed back into the due-record workflow; recovering it is an out-of-band remediation.
- **Partial multi-group fan-out failure:** when a device belongs to more than one group and the notification to one group fails, the groups already notified do not have their individual success recorded separately — the whole due record is dead-lettered as a unit, and (because the next due record is not scheduled on any failure) the device's reminder chain stops at that lead time until manually remediated or until the certificate is rotated.
- **Certificate expiring sooner than every configured lead time:** no due record is ever scheduled, so no reminder is sent.
- **Device record missing region or expiration date at firing time:** the due record is treated as a failure and dead-lettered, even though it already fired (was removed from the due-record store); there is no mechanism shown to recreate a fired due record other than another certificate thumbprint change.
- **Unresolved device-to-group relation at firing time:** treated as a failure and dead-lettered, consistent with [F02](./feature-device-activation-lifecycle.md)'s note that a device can briefly have no resolvable group relation due to non-atomic record/relation writes.

## Certificate Expiry Notifications QA Considerations

### Certificate Expiry Notifications Positive Scenarios

- Activate an AWS device and an Azure device with a certificate expiring further out than every configured lead time; verify a due record is scheduled at the longest configured lead time.
- Rotate a device's certificate (through an application-driven certificate update and through bootstrap) and verify the existing due record is overwritten with a schedule based on the new expiration date.
- Let a due record fire on an SQS-delivery group, a Topics-delivery group, and an Azure group; verify the notification arrives on each group's lifecycle channel with the expected issuer, subject, expiration, and registration fields.
- Let a due record fire, verify the notification, then verify the next shorter-lead-time due record is scheduled; repeat until the shortest configured lead time fires and no further due record exists.
- Activate a multi-group device (AWS, feature flag on) with one group on Topics delivery and another on SQS delivery; let a due record fire and verify exactly one notification per group, each on that group's own channel.

### Certificate Expiry Notifications Negative Scenarios

- Activate a device whose certificate expiration date is already in the past, or is sooner than every configured lead time; verify no due record is scheduled and no reminder is ever sent.
- Update a device without changing its certificate (for example, an active-state-only update); verify the existing due record and its scheduled time are unchanged.
- Delete a device that has no due record; verify the deletion attempt is dead-lettered rather than silently ignored.
- Make a group's lifecycle delivery endpoint unreachable or misconfigured, then let a due record for a device in that group fire; verify the due record is dead-lettered and the next, shorter-lead-time due record is not scheduled.

### Certificate Expiry Notifications Boundary Scenarios

- A certificate whose expiration date falls just before and just after a configured lead-time boundary (for example, just over and just under one month away at device creation).
- A device belonging to exactly one group versus many groups, to exercise both the single-group and multi-group relation-resolution paths.
- The shortest configured lead time firing, to verify the chain correctly stops scheduling further due records.

### Certificate Expiry Notifications Integration Scenarios

- Verify the full chain across repositories/services: an [F02](./feature-device-activation-lifecycle.md) device create or certificate-rotate call results in a due record, and a fired due record is delivered through the exact lifecycle channel configured on the [F01](./feature-device-group-lifecycle.md) group.
- Verify a [F05](./feature-bootstrap-certificate-rotation.md) device-initiated bootstrap rotation (which updates the device record through the same certificate-change path as an application-driven update) reschedules the due record the same way.
- Verify multi-group fan-out against [F02](./feature-device-activation-lifecycle.md)'s multi-group feature flag: with the flag off, only the device's first associated group is notified even if the device is later found to have additional relations; with the flag on, every associated group is notified.

### Certificate Expiry Notifications Regression Hotspots

- The due-record scheduling handler and the due-record notification handler dead-letter failed records differently within a single stream batch: the scheduling handler can re-send an overlapping, growing batch to the dead-letter queue once per subsequent failure in the same invocation, while the notification handler sends its dead-letter batch once, after the whole invocation's records are processed. Watch for duplicate-looking dead-letter entries from the scheduling handler when more than one record in a batch fails.
- A multi-group notification failure discards the fact that some groups were already successfully notified before the failing group; only the dead-letter entry shows the device failed, not which groups actually received the reminder.
- A certificate that expires sooner than every configured lead time produces no reminder at all, with no distinct alert — this looks identical, from the outside, to a correctly-scheduled device that simply has not reached its due date yet.
- The chain of successively shorter due records depends entirely on every prior notification succeeding; a single failed fan-out silently truncates all remaining, shorter-lead-time reminders for that certificate.

## Related Knowledge Base Documents

- [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md)
- [Bootstrap Provisioning and Certificate Rotation (F05)](./feature-bootstrap-certificate-rotation.md)
- [Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md)
- [Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
