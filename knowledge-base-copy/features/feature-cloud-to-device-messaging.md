---
id: feature-cloud-to-device-messaging
title: Trimble IoT Cloud-to-Device Messaging (AWS Topic Publish and Azure Outbound Messages)
category: feature
domain: messaging
services:
  - IoT Control Plane API
  - Azure Outbound Processor
  - Azure Outbound DL Processor
  - Feedback Consumer
  - AWS IoT Core
  - Azure IoT Hub
status: draft
last_updated: 2026-12-05
tags:
  - cloud-to-device
  - c2d
  - mqtt
  - topic-publish
  - retained-messages
  - mqtt5
  - outbound-messages
  - feedback
  - aws
  - azure
  - platform-events
  - license-events
---

# Trimble IoT Cloud-to-Device Messaging (AWS Topic Publish and Azure Outbound Messages)

## Cloud-to-Device Messaging Overview and Scope

Cloud-to-device (C2D) messaging lets an application send a message to devices. The mechanism differs completely by cloud:

| Aspect | AWS | Azure |
| --- | --- | --- |
| Mechanism | Publish to an MQTT topic in the group's namespace. | Queue an outbound message for one device. |
| Addressing | Topic whose first level is the group ID (any device subscribed to that topic receives it). | A single device ID. |
| Completion | Synchronous: success means AWS IoT Core accepted the publish. No delivery tracking. | Asynchronous: the API returns status Pending; delivery and feedback are processed by background services. |
| Size limit | 128 KB | 62 KB documented; code allows 65,024 bytes (see clarifications). |
| Extras | QoS, retain flag, retained-message retrieval, MQTT 5 properties (AWS only; Azure does not support MQTT 5). | Expiry, property bag, status lookup, device queue purge, feedback to the lifecycle delivery endpoint. |
| MQTT 5 | Supported on AWS topic publish. | **Not supported** on Azure (per platform MQTT 5 feature doc). |

- The **outbound-messages capability is Azure-only**. For AWS devices, send, status and purge all return **405** with message `Outbound Functionality is not supported for the requested resource`.
- **Direct methods** (synchronous request/acknowledge commands on both clouds) are a separate P1 feature. They contrast with this feature: direct methods are not queued for offline devices and report the delivery outcome inline. Platform docs recommend direct methods for critical messages that need an immediate delivery status.
- **Platform license / platform events (cloud-specific, F17 not yet documented in this KB):**
  - **Azure:** license and other platform events are sent as **outbound messages** with a property-bag key `platform-event` (for example `platform-event=license-notification`). Only the license-events service identity may set this property.
  - **AWS:** license event notifications use the **named device shadow** topic `$aws/thing/{deviceId}/shadow/name/platform-license-notification`, not topic publish or Azure-style outbound messages.
  - **AWS topic publish:** the topic `platform/devices/{deviceId}/events/{eventType}` is **reserved for platform messages**; publish to it is restricted for normal applications (per Topics API).
- Regions: follow the target group's region. `[Requires Clarification: supported region list per cloud]`

## Cloud-to-Device Messaging Actors and Dependencies

| Actor / Service / Feature | Role in Cloud-to-Device Messaging | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Calling application | Publishes topics, sends outbound messages, reads status and retained messages, purges queues. | — |
| Device | Subscribes to the topic (AWS) or its device-bound topic (Azure) and must hold receive permissions. | Messages are not received (Azure reports Rejected or Expired). |
| IoT Control Plane API | Validates, authorizes and either publishes synchronously (AWS) or records and enqueues (Azure). | No C2D messages can be sent. |
| [F03 Resource Authorization](./feature-resource-authorization.md) | IAM group: topics-publish permission (license-assign for platform events). Profiles group: group update/read or device update/read/delete. | 403 for all operations. |
| [F01 Device Group Lifecycle](./feature-device-group-lifecycle.md) | The group must exist. Azure feedback goes to the group's lifecycle delivery endpoint. | 404 on publish; feedback not delivered. |
| [F02 Device Activation](./feature-device-activation-lifecycle.md) | Azure outbound needs an activated device with a group. | 404 (device) or 400 (no group). |
| [F04 Device Connectivity](./feature-device-connectivity-mqtt-access.md) | AWS open group policy allows receive on group topics. When the open policy is disabled, a custom device policy must grant the topic. | AWS publish succeeds but devices never receive it. |
| AWS IoT Core | Broker for topic publish and retained-message storage. | Publish errors are passed through with AWS's HTTP status. |
| Azure IoT Hub | Holds the per-device C2D queue (max 50 pending) and emits delivery feedback. | Messages end Failed or DeviceMaximumQueueDepthExceeded. |
| Azure Outbound Processor | Background service that sends queued messages to IoT Hub and records Sent or a failure status. | Messages stay Pending. |
| Feedback Consumer | Background service that receives IoT Hub feedback, forwards it to the lifecycle endpoint and records the final status. | Messages stay Sent; no terminal feedback. |
| Azure Outbound DL Processor | Background service that inspects dead-lettered outbound work and suppresses or heals false positives. | Dead-letter noise; stale Pending records. |

## Cloud-to-Device Messaging Functional Capabilities

- **Publish a JSON message to a topic** — (Synchronous; AWS).
- **Publish a plain-text or raw (base64-decoded bytes) message to a topic** — plain-text entry point hidden from public API docs (Synchronous; AWS).
- **Publish with QoS 0/1, retain flag and MQTT 5 properties** (content type, correlation data, message expiry, payload format indicator, response topic, user properties) — (Synchronous; AWS).
- **Read the retained message on a topic** — returns the payload as text (Synchronous; AWS).
- **Send an outbound message to a device** in JSON, text or raw format with optional properties and expiry — returns Pending (Asynchronous delivery; Azure only).
- **Get outbound message status** — (Synchronous read of asynchronously updated status; Azure only).
- **Purge a device's outbound queue** in IoT Hub — (Synchronous; returns 204; Azure only).
- **Receive feedback for terminal states on the group lifecycle delivery endpoint** — (Asynchronous; Azure only).

## Cloud-to-Device Messaging Business Rules, Limits, and State Transitions

### AWS Topic Publish and Retained Message Rules

- Topic format `{groupId}/{suffix}`. The first level must be a UUID of an existing group (404 if the group does not exist). Allowed characters are letters, digits, `/`, `-`, `_` and `:`, with no leading slash or empty levels.
- Topic depth: code requires **1 to 6** slashes (2–7 levels); a bare group ID is rejected. Platform concepts ([inbound messages](https://docs.trimblecloud.com/iot-service/concepts/iot-inbound-messages/), [message routing](https://docs.trimblecloud.com/iot-service/concepts/iot-message-routing/)) say a publish topic can have **no more than 7 forward slashes**. `[Requires Clarification: 7-slash topics are rejected by code]`
- **Reserved topic:** `platform/devices/{deviceId}/events/{eventType}` is platform-only (publish restricted for integrators).
- Payload ≤ 131,072 bytes (128 KB) for JSON (serialized), text and raw (decoded). Raw must be non-empty valid base64.
- QoS must be 0 or 1 (default 1); other values return 400. User properties must be a JSON array of objects (400 otherwise).
- The plain-text entry point reads only the **first line** of the request body.
- Retain flag defaults to off. The AWS limit is 1 retained publish per second per topic. Platform docs ([MQTT 5 supported features](https://docs.trimblecloud.com/iot-service/concepts/iot-mqtt5-supported-features/)): clear a retained message by **publishing an empty payload with the retain flag enabled**. `[Requires Clarification: how to send an empty retained payload through the HTTP Topics API — published OpenAPI in the docs repo may not list retain/QoS parameters]`
- Retained retrieval needs a UUID first level (400 otherwise) and returns 404 when no retained message exists.
- MQTT 5: message expiry max 604,800 s (7 days) is enforced by AWS, not validated by the API. Topic alias (max 8 per connection; exceeding disconnects the client) is a device-connection property and cannot be set through the publish API. `[Requires Clarification: API error when expiry exceeds 7 days]`
- **Feature flag:** the MQTT 5 feature flag found in code controls how IoT Rules capture MQTT 5 properties of inbound messages (see [F08](./feature-aws-message-routing-rules.md)). The publish API passes MQTT 5 properties regardless of the flag. `[Requires Clarification: whether publish-side MQTT 5 properties should be flag-gated]`
- Authorization: IAM group — topics-publish (for both publish and retained read). Profiles group — group update (publish) or group read (retained read).

### Azure Outbound Message Rules

- MQTT 5 is not supported on Azure devices or C2D delivery (platform scope: AWS only).
- Device must exist (404) and belong to a group (400). Non-Azure device: 405.
- Message ID is optional (generated if absent). Reusing an existing ID for the device is rejected as a conflict ("Outbound message with same id already exist"). `[Requires Clarification: exact HTTP status for duplicate ID]`
- Payload is required. In JSON format it must be a JSON object; in raw format, valid base64.
- Size: payload plus property **values** ≤ 65,024 bytes (63.5 KB) in code; docs say 62 KB including properties.
- Expiry, when supplied, must be between 60 and 172,800 seconds (2 days). When omitted, platform sources disagree: [outbound messages concept](https://docs.trimblecloud.com/iot-service/concepts/iot-outbound-messages/) states default **1 hour**; the Azure OpenAPI operation description states default **2 days**. `[Requires Clarification: expiryInSecs omitted — which default the control plane applies at enqueue/hub send]`
- IoT Hub holds at most 50 pending messages per device. Enqueue beyond that can return **400** with `LimitExceededException` and message that the allowed limit is 50. Processor may also set **DeviceMaximumQueueDepthExceeded** for terminal feedback.
- `platform-event` property: only the license-events service identity may use it, and that identity may only send messages with it (403 otherwise). For IAM groups it requires license-assign permission. A JSON `event_name`, if present, must be a known license event type (400).
- Status read: message not found (404); message belongs to a different device (403). IAM authorization is topics-publish, falling back to license-assign. Purge: IAM topics-publish; Profiles device delete.

### Azure Outbound Message Status Lifecycle

| Status | Set By | Terminal? Sent to Lifecycle Endpoint? |
| --- | --- | --- |
| Pending | IoT API at enqueue | No / No |
| Sent | Azure Outbound Processor after IoT Hub accepted the message | No / No |
| Failed | Azure Outbound Processor (send error, or expiry elapsed before processing) | Yes / Yes |
| DeviceMaximumQueueDepthExceeded | Azure Outbound Processor (device queue full) | Yes / Yes |
| Success, Expired, Rejected, Purged | Feedback Consumer from IoT Hub feedback | Yes / Yes |
| DeliveryCountExceeded, Abandoned | IoT Hub feedback (platform docs: **Azure IoT SDK** devices only) | Yes / Yes |

Transitions: Pending → Sent → (Success | Expired | Rejected | DeliveryCountExceeded | Purged | Abandoned). Pending → Failed or DeviceMaximumQueueDepthExceeded. The processor writes only while the status is still Pending, so a late Sent never overwrites Success. Feedback overwrites unconditionally. Platform docs list **Abandoned** and **DeliveryCountExceeded** for SDK-based devices; Trimble processors may not record **Abandoned** in all implementations. `[Requires Clarification: whether Abandoned is ever persisted in the IoT control-plane store]`

## Cloud-to-Device Messaging End-to-End Workflows

### AWS Topic Publish Workflow

1. The device connects and subscribes to `{groupId}/...` with receive permission (open policy or custom policy, [F04](./feature-device-connectivity-mqtt-access.md)). Platform docs allow subscription filters such as `{groupId}/#` or `{groupId}/+/commands` using MQTT `+` and `#` wildcards ([outbound messages concept](https://docs.trimblecloud.com/iot-service/concepts/iot-outbound-messages/#aws)). When the group open policy is off, restrict receive topics via [device custom policy](https://docs.trimblecloud.com/iot-service/how-to-guides/aws/iot-aws-activate-devices/) (same guidance as the [publish outbound quickstart](https://docs.trimblecloud.com/iot-service/how-to-guides/quickstart/publish-outbound/)).
2. The application publishes to the topic with payload, format, QoS, retain and optional MQTT 5 properties.
3. The IoT API authorizes against the group, validates, resolves the group's region and publishes to AWS IoT Core.
4. The caller receives 200 with a trace ID. Subscribed devices receive the message, and a retained copy is stored if retain was set.
5. No status record or feedback exists. Delivery to offline devices depends on MQTT session behaviour. `[Requires Clarification: whether QoS 1 publishes are queued for persistent-session devices]`

### AWS Retained Message Retrieval Workflow

1. The application requests the retained message for a topic.
2. The IoT API authorizes, confirms the group exists and reads the retained message from AWS IoT Core.
3. The caller receives the payload text, or 404 if nothing is retained.

### Azure Outbound Message Workflow

1. The device subscribes to `devices/{clientId}/messages/devicebound/#`.
2. The application sends the outbound message. The IoT API validates and authorizes, rejects duplicates and non-Azure devices, puts the message on the outbound queue, then records it as Pending.
3. The caller receives 200 with the message ID and status Pending.
4. The Azure Outbound Processor picks the message up. If the expiry has already elapsed it marks Failed. Otherwise it sends to IoT Hub with full acknowledgement, using the message ID and an absolute expiry of publish time + expiry. Properties are appended to the device-bound topic as a property bag, and raw payloads arrive as decoded bytes.
5. The processor records Sent, DeviceMaximumQueueDepthExceeded or Failed. Failed and DeviceMaximumQueueDepthExceeded are also published to the group's lifecycle delivery endpoint.
6. When the device receives the message, or it expires or is rejected or purged, IoT Hub emits feedback. The Feedback Consumer forwards it to the lifecycle endpoint first, then records the final status.
7. The application polls status or consumes the lifecycle endpoint. Platform docs: Pending normally moves to Sent within seconds.

### Azure Outbound Alternate Flows

- **Purge:** the application purges the device queue. IoT Hub discards pending messages synchronously (204), and those messages later show Purged via feedback.
- **On processing failure:** the outbound work item is re-queued with only its unfinished steps (send, save status, publish feedback). See the dead-letter handling below and [Events and Async Workflows](../foundation/events-and-async-workflows.md).

## Cloud-to-Device Messaging Failure Handling, Rollback, and Disaster Recovery Behaviour

- **AWS publish:** failures are synchronous. AWS errors are returned with AWS's HTTP status (for example, throttling). There is no retry, queue or compensation.
- **Azure enqueue ordering:** the message is queued **before** the Pending record is saved. If the save fails, the caller gets an error but the message may still be delivered; the processor then cannot find the record and dead-letters the save step.
- **Azure Outbound Processor:** retries IoT Hub sends only on timeouts or cancellations; other errors mark the message Failed. Unfinished steps go to an intermediate dead-letter queue.
- **Azure Outbound DL Processor:** handles items whose only unfinished step is the status save:
  - If the record already shows a non-Pending status, the item is a false positive and is suppressed.
  - If the record is Pending but the hub send completed, the save is retried (healed).
  - Otherwise the item is kept for redrive and eventually moves to a final dead-letter queue for manual review.
- **Feedback Consumer:** acknowledges a feedback batch only when every record matched a stored message. Otherwise the batch is redelivered, which can produce **duplicate** lifecycle-endpoint events.
- **Platform retry guidance (Azure):** per [Azure C2D recommendations](https://docs.trimblecloud.com/iot-service/reference/azure-c2d-recommendations/): Expired → retry with exponential backoff after checking the device is online. DeviceMaximumQueueDepthExceeded → retry after the device drains its queue. Failed (for example, an Azure outage; typically within about a minute) → retry with a new request or message ID. During Trimble IoT outages, messages may remain Pending and are processed on recovery, or marked Failed if the expiry elapsed. Devices must tolerate duplicates.
- **Disaster recovery:** topic publish and all outbound-message operations (send, status, purge) are on the DR write allowlist and remain available in Core and Message-Flow DR. Retained-message reads are GETs and are always allowed ([DR and Quotas](../foundation/disaster-recovery-and-quotas.md)).

## Cloud-to-Device Messaging Runtime and Environment Behaviour

- **AWS:** fully synchronous; no background service involved.
- **Azure:** asynchronous via the Azure Outbound Processor (send), the Feedback Consumer (feedback) and the Azure Outbound DL Processor (dead-letter triage). Status is stored per message with time-based retention ([Data Model](../foundation/data-model-and-persistence.md)).
- **Delivery semantics:** at-least-once internal queues; lifecycle feedback can be duplicated; no ordering guarantee across messages. `[Requires Clarification: per-device ordering guarantees for Azure outbound]`
- **Throughput:** Azure S1 tier allows 1.67 C2D messages/sec/unit with 3x burst for up to 1 minute. AWS allows 1 retained publish/sec/topic.
- **Unknown runtime values:** `[Requires Clarification: processor send-retry count and interval, feedback receive interval per environment, and end-to-end Pending→terminal latency SLO]`

## Cloud-to-Device Messaging QA Considerations

### Cloud-to-Device Messaging Positive Scenarios

- AWS: publish JSON, text and raw messages to a subscribed device and verify the payload bytes for each format.
- AWS: publish with retain, read it back, then reconnect a fresh subscriber and confirm it receives the retained message.
- AWS: publish with MQTT 5 properties and verify an MQTT 5 client receives content type, correlation data, response topic and user properties (not applicable on Azure).
- AWS (license): verify license notifications on the named shadow `platform-license-notification`, not only group topic publish.
- Azure: send JSON/text/raw with properties and confirm the device topic carries the property bag. Track Pending → Sent → Success via status and the lifecycle endpoint.
- Azure (license): outbound with `platform-event` property (license-events identity only).
- Azure: purge a queue with pending messages and verify Purged statuses.

### Cloud-to-Device Messaging Negative Scenarios

- Outbound send, status and purge against an AWS device (405).
- Topic with a non-UUID first level, a non-existent group, no suffix, invalid characters, QoS 2, or malformed user properties.
- Azure: JSON payload that is an array or invalid JSON, invalid base64 in raw format, a duplicate message ID, or a message ID belonging to another device on status read (403).
- `platform-event` property from a normal application (403). License service sending without the property (403).
- Caller lacking topics-publish (IAM) or group/device permission (Profiles): 403.
- Device without receive permission (AWS custom policy) — publish returns 200 but nothing is received. Azure device not subscribed → Rejected.

### Cloud-to-Device Messaging Boundary Scenarios

- AWS payload exactly 128 KB vs 128 KB + 1 byte. Topic with 6 vs 7 slashes.
- Azure payload + properties at 62 KB, 63.5 KB and 63.5 KB + 1 byte. Expiry 59, 60, 172,800 and 172,801 seconds.
- 50th and 51st pending message to an offline Azure device (DeviceMaximumQueueDepthExceeded).
- Short expiry (60 s) on an offline device: Expired feedback.
- Two retained publishes to the same topic within one second.
- Multi-line plain-text publish: only the first line is delivered.

### Cloud-to-Device Messaging Integration and Asynchronous Scenarios

- Verify terminal statuses (but not Pending or Sent) appear on the group lifecycle delivery endpoint, and tolerate duplicates.
- Pause or break processing to force dead-letter routing; verify false positives are suppressed and Pending records are healed.
- Core and Message-Flow DR: topic publish and outbound operations still succeed.

### Cloud-to-Device Messaging Regression Hotspots

- Size limit drift between docs (62 KB) and code (63.5 KB, property keys not counted).
- Topic depth drift (docs 7 slashes, code 6).
- MQTT 5 flag scope (rules only, not publish).
- Plain-text first-line truncation.
- Enqueue-before-save ordering on Azure.
- Status overwrite rules (guarded processor write vs unconditional feedback write).

## Cloud-to-Device Messaging Items Requiring Clarification

- `[Requires Clarification: authoritative Azure outbound size limit — 62 KB (docs) vs 65,024 bytes counting only property values (code)]`
- `[Requires Clarification: topic depth limit — code rejects topics with 7 slashes that docs allow]`
- `[Requires Clarification: whether MQTT 5 publish properties should be gated by the MQTT 5 feature flag, which currently affects only IoT Rules]`
- `[Requires Clarification: API error returned when message expiry exceeds 7 days]`
- `[Requires Clarification: whether Abandoned is persisted by Trimble IoT for non–Azure-IoT-SDK clients — platform docs list it as SDK-specific]`
- `[Requires Clarification: Azure default expiry when expiryInSecs is omitted — concepts doc 1 hour vs OpenAPI description 2 days]`
- `[Requires Clarification: HTTP status for a duplicate outbound message ID]`
- `[Requires Clarification: how to clear a retained message via the HTTP Topics API with an empty retained publish — MQTT 5 concept doc describes broker behaviour; API contract may lag published OpenAPI]`
- `[Requires Clarification: behaviour of topic publish for Azure groups, which is not explicitly rejected in code]`
- `[Requires Clarification: whether the plain-text publish should deliver multi-line bodies, since only the first line is sent]`
- `[Requires Clarification: QoS 1 delivery to offline AWS devices with persistent sessions]`
- `[Requires Clarification: Azure outbound ordering, processor retry settings, feedback interval and latency SLOs]`
- `[Requires Clarification: supported regions per cloud]`

## Related Knowledge Base Documents

- [F04 Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)
- [F02 Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)
- [F01 Device Group Lifecycle and Delivery Topology](./feature-device-group-lifecycle.md)
- [F03 Resource Authorization and IAM Migration](./feature-resource-authorization.md)
- [F08 AWS Message Routing Rules](./feature-aws-message-routing-rules.md)
- [Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [Disaster Recovery, Quotas, and Operational Limits](../foundation/disaster-recovery-and-quotas.md)
- [Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [Services and Components Catalog](../foundation/services-and-components.md)
- [Platform Dependencies](../foundation/platform-dependencies.md)

### Platform documentation (IoT service)

- [Publish outbound quickstart](https://docs.trimblecloud.com/iot-service/how-to-guides/quickstart/publish-outbound/)
- [AWS — publish outbound messages](https://docs.trimblecloud.com/iot-service/how-to-guides/aws/iot-aws-publish-outbound-messages/)
- [Azure — publish outbound messages](https://docs.trimblecloud.com/iot-service/how-to-guides/azure/iot-azure-publish-outbound-messages/)
- [Outbound messages concept](https://docs.trimblecloud.com/iot-service/concepts/iot-outbound-messages/)
- [MQTT 5 supported features (AWS)](https://docs.trimblecloud.com/iot-service/concepts/iot-mqtt5-supported-features/)
- [License event notification](https://docs.trimblecloud.com/iot-service/concepts/iot-license-event-notification/)
- [Azure C2D retry recommendations](https://docs.trimblecloud.com/iot-service/reference/azure-c2d-recommendations/)
- [Quotas and limits](https://docs.trimblecloud.com/iot-service/reference/iot-quotas-and-limits/)
