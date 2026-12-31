---
id: feature-platform-license-event-notifications
title: Trimble IoT Platform License Event Notifications (F17 — EMS/TLS License Assigned and Revoked Delivery)
category: feature
domain: messaging
services:
 - License Events Processor
 - License Events DL Processor
 - IoT Control Plane API
 - Azure Outbound Processor
 - Feedback Consumer
status: draft
last_updated: 2026-12-28
tags:
 - license-events
 - platform-events
 - platform-license-notification
 - named-shadow
 - outbound-messages
 - ems
 - tls
 - trimble-event-service
 - dead-letter-queue
 - aws
 - azure
---

# Trimble IoT Platform License Event Notifications (F17 — EMS/TLS License Assigned and Revoked Delivery)

## Platform License Event Notifications Overview and Scope

Platform License Event Notifications let the Trimble IoT Platform forward license-assigned and license-revoked events — raised by the Enterprise Management System (EMS) and, for newer onboarding, the Trimble License Server (TLS) — to the IoT device identified as the license holder. The platform does not issue or manage licenses itself; it only relays license state-change events it receives from EMS/TLS, over the Trimble Event Service, to the affected device's cloud channel.

- **Supported clouds:** Both AWS and Azure. Delivery mechanism differs completely by cloud:
  - **AWS:** the event is written to a reserved named device shadow, `platform-license-notification`, which the device can read or subscribe to.
  - **Azure:** the event is sent as an Azure outbound message (cloud-to-device message) carrying a `platform-event` property, reusing the same outbound-message delivery pipeline described in [F07 Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md).
- **Supported regions:** Follows the device's assigned region/cloud exactly as recorded on its device record. Devices in any AWS region are handled by the AWS (shadow) path. Devices in the single currently-recognized Azure region are handled by the Azure (outbound message) path. A device whose region value matches neither pattern hits an unresolved-region edge case described under [Error Handling and Edge Cases](#platform-license-event-notifications-error-handling-and-edge-cases) below.
- **Not covered by this feature:** license issuance, entitlement management, or any license business logic inside EMS/TLS themselves — those systems are external license-management sources whose internal behavior this document does not attempt to describe beyond what is observably delivered to the IoT Platform as an event.
- **Role in the platform:** this is the platform's bridge between an external licensing domain (EMS/TLS) and device-facing notification channels that already exist for other platform events (compare the AWS named-shadow pattern used for device block/unblock notifications). It depends on devices already being activated and resolvable in the IoT Platform's device store (see [F02 Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)), on the device's reserved-shadow write protections (see [F12 Device State Management](./feature-device-state-management.md)), and, for Azure delivery, on the full outbound-message mechanics owned by [F07 Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md).

## Platform License Event Notifications Impacted Services and Components

| Service / Component | Role in Platform License Event Notifications | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Trimble Event Service | Platform-wide event bus that carries license-assigned/revoked events from EMS and TLS to the IoT Platform's license consumer(s). | License events stop arriving; no notifications are delivered to any device until connectivity recovers. |
| EMS (Enterprise Management System) | External license-management source that raises license-assigned and license-revoked events for the IoT Platform's long-running EMS event consumer. | No EMS-originated license events reach devices. |
| TLS (Trimble License Server) | A second, separately configured external license-event source consumed by its own dedicated event consumer when enabled. | No TLS-originated license events reach devices; EMS-sourced events are unaffected. |
| License Events Processor | Long-running worker that consumes license events from EMS and/or TLS via the Trimble Event Service, validates them, resolves the license holder to an IoT device, and delivers the notification on the device's cloud channel (AWS shadow or Azure outbound message). On failure, routes the event to a dead-letter queue. | License events are not delivered to devices; failures accumulate on the dead-letter queue instead of reaching devices. |
| License Events DL Processor | Dead-letter worker that reprocesses license events the License Events Processor could not deliver, retrying only the specific unfinished step (device shadow write, Azure outbound post, or Azure outbound status check) rather than the whole event. | Failed license notifications are not retried; they remain on the dead-letter queue for manual investigation. |
| IoT Control Plane API | Exposes the AWS named-shadow write endpoint and the Azure outbound-message send/status endpoints that the License Events Processor calls to actually deliver a notification. | License notifications cannot be written to AWS shadows or queued as Azure outbound messages. |
| [F07 Azure Outbound Processor](./feature-cloud-to-device-messaging.md) | Delivers the Azure outbound message (created by the License Events Processor's call into the IoT API) to Azure IoT Hub, exactly as it does for any other outbound message. | Azure license notifications stay in a pending state instead of reaching the device. |
| Feedback Consumer (F07) | Records terminal Azure IoT Hub delivery feedback for the license outbound message, the same as for any outbound message. | Terminal delivery status for Azure license notifications is not recorded, though the message may still have been delivered. |
| [F12 Device State Management](./feature-device-state-management.md) | Owns the reserved-shadow concept and the restriction that only the License Events Processor's identity may write the `platform-license-notification` shadow. | If the write restriction were not enforced, other callers could forge license notifications; see F12 for the enforcement mechanism. |
| [F02 Device Activation and Lifecycle](./feature-device-activation-lifecycle.md) | Supplies the device record (including its assigned region, which decides AWS vs. Azure delivery) that the License Events Processor looks up by holder ID. | A holder ID that does not match any activated device cannot be resolved to a device; no notification is sent. |

## Platform License Event Notifications API Contracts and Inputs

This feature has no public-facing API surface of its own. It is driven entirely by platform events arriving over the Trimble Event Service and acts as a caller of two existing internal IoT Control Plane API capabilities that are already documented by their owning features:

| Internal capability used | Owning feature | Purpose in this feature |
| --- | --- | --- |
| AWS named-shadow write (reserved shadow `platform-license-notification`) | [F12 Device State Management](./feature-device-state-management.md) | Writes the license event as the device's named-shadow desired state for AWS devices. |
| Azure outbound-message send and status read | [F07 Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md) | Queues the license event as an outbound message (with the `platform-event` property) for Azure devices, and polls its delivery status. |

Both calls are made using a service identity reserved for the License Events Processor; applications and other callers cannot directly trigger a platform license notification through either endpoint.

## Platform License Event Notifications Business Rules, Validations, and State Transitions

### Event Intake and Source Validation

| Validation | Rule | Outcome on Failure |
| --- | --- | --- |
| Event deserialization | The incoming event envelope must deserialize, and its data/subject fields must be present. | Event is dropped; logged as an error. Not retried and not sent to the dead-letter queue. |
| Nested data payload | The envelope's data field must itself deserialize into a structured payload (entitlement, license, holder, and SKU information). | Event is dropped; logged as a warning. |
| Source match | The event's declared source must match the consumer it arrived on (the EMS consumer expects an EMS-originated source; the TLS consumer, if enabled, expects a TLS-originated source). If a consumer is configured without an expected source, this check is skipped for that consumer and only logged as a warning at startup. | Event is rejected as invalid; logged as a warning. Not retried and not sent to the dead-letter queue. |
| Event type | The event's type must be a recognized license event type (license-assigned or license-revoked). | Event is rejected as invalid; logged as a warning. |
| Holder ID presence | The payload must include a holder ID. | Event is rejected as invalid; logged as a warning. |
| Holder ID format | The holder ID must be a valid UUID. | Event is rejected as invalid; logged as a warning only — explicitly **not** routed to the dead-letter queue (this is a deliberate platform behavior change so that a single malformed holder ID does not create dead-letter noise or block other valid events in the same batch). |

### Device Resolution and Delivery Decision

- A validated event's holder ID is looked up against the IoT Platform's device store (see [F02 Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)) as if it were a device identifier.
- If no matching device record exists, the holder is treated as unresolvable: the event is dropped without delivery, without an error, and without a dead-letter entry — only an informational/warning log is produced. This is the platform's handling for a license holder that is not a known IoT device (for example, a license assigned to an account that has no associated activated device).
- If a matching device record exists, its assigned region decides the delivery channel:

| Device Region Pattern | Delivery Channel |
| --- | --- |
| Any AWS region | AWS named-shadow write to `platform-license-notification`. |
| The single currently-recognized Azure region | Azure outbound message with the `platform-event` property. |
| Any other region value (including a region that cannot be determined/matched) | Neither channel is used — see [Error Handling and Edge Cases](#platform-license-event-notifications-error-handling-and-edge-cases). |

### Reserved Shadow and Platform-Event Write Restriction

- The `platform-license-notification` AWS named shadow follows the same reserved-shadow model the platform already uses for other platform-originated device notifications (for example, the device block/unblock reserved shadow): its desired state is written only by the platform, never by device applications or ordinary integrator calls, and devices are expected to only read/subscribe to it. The general mechanism that enforces this write restriction is owned by [F12 Device State Management](./feature-device-state-management.md); this feature is the sole producer that exercises that restricted write path for the `platform-license-notification` shadow name.
- On Azure, the equivalent restriction is enforced on the outbound-message `platform-event` property: only the License Events Processor's service identity is authorized to send an outbound message carrying that property (see [F07 Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md) for the authorization rule and its error outcome for any other caller).

## Platform License Event Notifications Data and Persistence Behavior

- This feature does not own a dedicated data store. It reads the existing device record (including the device's region, used to route delivery) from the same store that [F02 Device Activation and Lifecycle](./feature-device-activation-lifecycle.md) and [F12 Device State Management](./feature-device-state-management.md) already own.
- For AWS devices, the delivered notification becomes the desired state of the device's `platform-license-notification` named shadow, a store owned by F12.
- For Azure devices, the delivered notification becomes an outbound-message record with a `platform-event` property, a store owned by F07; this feature does not read or write that store directly beyond making the same send/status calls any outbound-message caller makes.
- Failed events awaiting retry are persisted only transiently on the license dead-letter queue, carrying enough of the original event plus the resolved device record (when available) to resume processing without re-looking up the device from scratch for a delivery-step failure.

## Platform License Event Notifications End-to-End Workflows and Asynchronous Events

### Primary Flow: EMS/TLS License Event to Device Notification

1. EMS (always) and, when configured, TLS raise a license-assigned or license-revoked event and publish it to the Trimble Event Service.
2. The License Events Processor's EMS consumer and, if enabled, its separately configured TLS consumer each continuously poll the Trimble Event Service for events on their respective subscriptions.
3. On receipt, the processor validates the event's envelope, source, event type, and holder ID as described above. An invalid event is dropped (logged only); processing stops here.
4. The processor resolves the holder ID to a device record. An unresolvable holder is dropped (logged only); processing stops here.
5. The processor inspects the resolved device's region:
   - **AWS region:** it writes the license event as the desired state of the device's `platform-license-notification` reserved named shadow, through the IoT Control Plane API.
   - **Azure region:** it sends the license event as an Azure outbound message carrying the `platform-event` property, through the same IoT Control Plane API endpoint any Azure outbound message uses (see [F07 Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md) for the full outbound delivery, retry, and feedback mechanics from this point forward).
   - **Unresolved/other region:** no delivery attempt is made; see the edge case below.
6. For the AWS path, a successful shadow write completes the event's processing. For the Azure path, the processor also polls the outbound message's status until it reaches a terminal state (or a bounded number of status-check retries is exhausted) before considering the event fully processed; the message's actual device delivery, retry, and feedback recording beyond that point follow F07's existing outbound-message workflow and dead-letter handling unchanged.
7. Any failure encountered while resolving the device from the data store, or while writing the AWS shadow or sending/polling the Azure outbound message, routes the event to the license dead-letter queue instead of silently failing.

### Dead-Letter Retry Flow

1. The License Events DL Processor reads entries from the license dead-letter queue.
2. For a device-resolution failure (the original lookup threw an error rather than simply finding no device), the DL processor re-resolves the holder ID from scratch and, if a device is now found, retries the full delivery decision (AWS shadow write or Azure outbound send) described above.
3. For a delivery-step failure, the DL processor retries only the specific step that failed, using the device record and event already carried on the dead-letter entry:
   - If the AWS shadow write failed, it retries the shadow write only.
   - If the Azure outbound *send* failed, it retries the outbound send (and, if that succeeds, resumes status polling).
   - If only the Azure outbound *status check* failed (the send itself succeeded), it retries only the status check against the already-sent message, without sending a duplicate outbound message.
4. A dead-letter entry whose failure reason does not match any of the above known delivery steps is logged as unrecognized and left unprocessed.
5. Exceptions during dead-letter reprocessing are logged; the dead-letter processor does not re-queue a failure of a retry attempt to a further dead-letter queue.

## Platform License Event Notifications Error Handling and Edge Cases

- **Unresolved device region:** when a resolved device's region value matches neither the AWS pattern nor the single recognized Azure region value, the processor logs a warning and treats the event as successfully processed — no shadow write and no outbound message are attempted, no error is raised, and no dead-letter entry is created. From the outside, this currently presents as a silent success: the license event is consumed and acknowledged with no observable delivery to the device and no failure signal anywhere. This is a known, currently-observed platform behavior for this specific condition, not a deliberate documented design choice, and it should be treated as an edge case to verify rather than as expected device-notification behavior.
- **Unresolvable license holder:** a holder ID that is a syntactically valid UUID but does not match any device record is also treated as a silent no-op — logged as a warning, with no dead-letter entry and no error surfaced.
- **Malformed holder ID:** a holder ID that is not a valid UUID is rejected during validation (logged as a warning) and is explicitly excluded from the dead-letter queue, so it cannot block delivery of other valid events processed around the same time.
- **Azure terminal statuses other than success:** while polling an Azure outbound message's delivery status, the processor treats reaching *any* terminal status — including non-delivery outcomes — as the event having been fully processed from the license-notification perspective, and does not create a dead-letter entry for those outcomes. Only a failure to reach *any* terminal status within the allotted status-check retries is treated as a delivery failure requiring dead-letter handling. QA should not assume a dead-letter entry will exist for every Azure license notification that a device never actually receives; device non-delivery for reasons already covered by F07's own outbound-message failure states (expiry, rejection, queue-depth limits, and so on) is expected to be visible instead through F07's own status and feedback channels, not through this feature's dead-letter queue.
- **TLS consumer disabled:** when the TLS-side consumer is not configured, only EMS-originated license events are processed; this is an expected, intentional configuration state and not a failure.
- **Trimble Event Service unavailability:** per [Platform Dependencies](../foundation/platform-dependencies.md), a Trimble Event Service outage stalls license event consumption entirely until connectivity is restored; events already published before the outage are expected to be retained and replayed per the Trimble Event Service's retention window once consumption resumes.

## Platform License Event Notifications QA Considerations

### Platform License Event Notifications Positive Scenarios

- An EMS-originated license-assigned event for an activated AWS device results in the event appearing as the desired state of the device's `platform-license-notification` named shadow.
- An EMS-originated license-revoked event for an activated Azure device results in an outbound message with the `platform-event` property reaching the device's default outbound topic.
- A TLS-originated license event (when the TLS consumer is enabled) is processed and delivered the same way as an equivalent EMS-originated event, for both AWS and Azure devices.
- Verify both the AWS and Azure delivery paths independently to confirm cloud parity for license-assigned and license-revoked event types.

### Platform License Event Notifications Negative Scenarios

- A license event whose declared source does not match the consumer it arrived on is rejected and not delivered.
- A license event with an unrecognized event type, a missing holder ID, or a malformed (non-UUID) holder ID is rejected and not delivered; the malformed-UUID case specifically should be confirmed to **not** appear on the dead-letter queue.
- A license event whose holder ID does not match any activated device is dropped silently; confirm no dead-letter entry and no device-side notification occur.
- A license event for a device whose region cannot be matched to either the AWS or the recognized Azure pattern is dropped silently; confirm this does not produce a dead-letter entry (see the edge case above).

### Platform License Event Notifications Boundary Scenarios

- Both license-assigned and license-revoked event types, from both EMS and TLS (when TLS is enabled), to confirm every combination reaches the correct delivery channel.
- A device that changes region or is re-activated in a different cloud between the time a license event is raised and the time it is processed.
- Rapid successive license events for the same holder, to observe whether delivery ordering across AWS shadow writes or Azure outbound messages is preserved (no explicit ordering guarantee is documented for this path).

### Platform License Event Notifications Integration Scenarios

- Force an AWS shadow-write failure and confirm the event reaches the dead-letter queue with the correct failure reason, and that the dead-letter processor retries only the shadow write (not a repeated device lookup).
- Force an Azure outbound *send* failure and confirm dead-letter retry resends the outbound message; force a *status-check* failure after a successful send and confirm dead-letter retry only polls status, without duplicating the outbound message.
- Force a device-lookup failure (as distinct from "device not found") and confirm the dead-letter processor re-resolves the device before retrying delivery.
- Confirm that once a license event reaches the Azure outbound-message pipeline, its subsequent delivery, retry, and feedback behavior matches [F07 Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md) exactly, with no separate license-specific retry logic at that stage.
- Confirm Trimble Event Service disconnect/reconnect behavior for the EMS and TLS consumers does not drop or duplicate license events beyond the Trimble Event Service's own delivery guarantees.

### Platform License Event Notifications Regression Hotspots

- The unresolved-region silent-success behavior, since it produces no observable signal of non-delivery.
- The unresolvable-holder silent-drop behavior, which looks identical from the outside to a successfully delivered notification unless shadow/outbound state is explicitly checked.
- The dead-letter exclusion for malformed-UUID holder IDs versus the dead-letter inclusion for every other delivery-step failure — easy to conflate when writing negative tests.
- Any change to the Azure outbound terminal-status handling, since several terminal statuses that represent non-delivery to the device are currently treated as "processed" from this feature's perspective and will not show up on this feature's dead-letter queue.
- TLS consumer enablement/disablement, since it changes which events are processed without changing the EMS path's behavior.

## Platform License Event Notifications Related Knowledge Base Documents

- [F07 Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md)
- [F12 Device State Management](./feature-device-state-management.md)
- [F02 Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)
- [Platform Dependencies](../foundation/platform-dependencies.md)
- [Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [Services and Components Catalog](../foundation/services-and-components.md)
