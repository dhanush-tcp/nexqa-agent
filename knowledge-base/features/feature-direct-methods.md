---
id: feature-direct-methods
title: Trimble IoT Direct Methods (F11) — AWS Direct Messaging and Azure Direct Method Invocation
category: feature
domain: messaging
services:
 - IoT Control Plane API
status: draft
last_updated: 2026-12-28
tags:
 - direct-methods
 - direct-messaging
 - synchronous-commands
 - request-response
 - mqtt
 - aws
 - azure
 - response-timeout
 - delivery-confirmation
---

# Trimble IoT Direct Methods (F11) — AWS Direct Messaging and Azure Direct Method Invocation

## Direct Methods Overview and Scope

Direct Methods let an application send a **synchronous command to one device** and get the outcome back in the same HTTP call, within a bounded response timeout. Both clouds share one API route, but the underlying mechanism and what "success" means are different:

| Aspect | AWS (Direct Messaging) | Azure (Direct Method) |
| --- | --- | --- |
| What the API waits for | **Delivery confirmation** that the message reached the device on the broker — not an application-level reply. | A **response from the device** (status code and optional JSON payload) sent back over the direct-method response channel. |
| Required request fields | `groupId`, `topicName`, `payload` | `name`, `payload` |
| Optional request fields | `name` (stored on the event only), `responseTimeoutInSecs` | `responseTimeoutInSecs` |
| Delivery target | MQTT topic `{groupId}/{topicName}` | Device method named by `name` |
| Response timeout bounds | 5–15 seconds, default 15 | 5–25 seconds, default 25 |
| Offline-device outcome | **HTTP 200** with the business outcome nested under `response.status = 404`; the message is **not queued**. | The device not being reachable and the device not replying in time are both surfaced as a single error outcome (see [Direct Methods Error Handling and Edge Cases](#direct-methods-error-handling-and-edge-cases)); nothing is queued. |
| How a QA engineer reads the outcome | Nested `response.status` on an HTTP 200 body. There is no top-level `status` field. | Top-level `status` field on an HTTP 200 body. |

- **Supported cloud providers:** both AWS and Azure. The target device's group region decides which implementation handles the request; there is no explicit opt-out per device.
- **Regions:** follows the target device's group region, the same as other device-scoped messaging features.
- **Not in scope (linked):** fire-and-forget, queued cloud-to-device delivery — AWS topic publish and Azure outbound messages — is covered in [F07 Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md). The key functional boundary: F07 either returns immediately once the broker accepts a publish (AWS) or queues work for later asynchronous delivery and feedback (Azure); Direct Methods always report the outcome of this specific invocation inline in the response, and never queue a message for later delivery to an offline device on either cloud.
- **Role in the platform:** Direct Methods are the platform's synchronous request/response channel for cloud-to-device commands, used when an application needs to know immediately whether a specific device received (AWS) or acted on (Azure) a command, rather than firing a message and discovering the outcome later through feedback or polling.

## Direct Methods Impacted Services and Components

| Service / Component | Role in Direct Methods |
| --- | --- |
| IoT Control Plane API | Hosts the single `direct_methods` endpoint, resolves the device's group(s), selects the AWS or Azure implementation by region, authorizes the caller, and returns the synchronous outcome. |
| AWS IoT Core | Brokers the direct message to the device's MQTT topic and reports delivery confirmation, offline, throttling, or timeout back to the API synchronously. |
| Azure IoT Hub | Delivers the direct-method invocation to the connected device over the device's method-request channel and relays the device's response (or a not-connected/not-responding error) back to the API synchronously. |

No background queue, stream, or asynchronous processor participates in either cloud's Direct Methods path: both are synchronous, request-scoped calls that complete or fail within the HTTP request.

## Direct Methods API Contracts and Inputs

| Method & Path | Purpose | Auth / Authorization | Key Inputs | Success Outcome | Key Error Statuses |
| --- | --- | --- | --- | --- | --- |
| `POST /iot/v2.1/devices/{deviceId}/direct_methods` | Invoke a synchronous direct method/direct message on a device. | Bearer token required. IAM-origin groups: Publish on topics-publish-equivalent permission. Profiles-origin groups: Update on the device. See [Direct Methods Business Rules](#direct-methods-business-rules-validations-and-state-transitions). | Azure: `name`, `payload` (JSON object), optional `responseTimeoutInSecs` (5–25, default 25). AWS: `groupId`, `topicName`, `payload` (JSON object), optional `name` (stored on the event only, not required), optional `responseTimeoutInSecs` (5–15, default 15). | **HTTP 200** for every terminal outcome on both clouds. Azure body has a top-level `status`; AWS body has a nested `response.status` (no top-level `status`). | `400` validation failure (missing/invalid fields, out-of-range timeout, group not associated with the device); `403` unauthorized caller; `404` device not found in the platform (distinct from an AWS device being offline, which is still HTTP 200); `429` throttled by the cloud; `500` unexpected error. |

- **Cloud-specific request differences:** `groupId` and `topicName` are AWS-only and are required for AWS devices; they are silently ignored if sent for an Azure device. `name` is required for Azure (it is the method name invoked on the device) but optional for AWS (where it is only persisted as metadata on the event record and is not sent to the device).
- **Cloud-specific response differences:** the response body shape itself differs by cloud (Azure: `DirectMessageDto` with a top-level `status`; AWS: a distinct response type with the outcome nested under `response`). A caller must branch on which shape it receives based on the device's cloud, since the HTTP status code alone (200) does not disambiguate success from a reported failure on either cloud.
- A `404` **standard error envelope** at the HTTP level (unknown `deviceId` in the platform) is a different condition from the AWS **HTTP 200 with `response.status = 404`** (device exists in the platform but is not currently connected to the broker). QA must not conflate the two.

## Direct Methods Business Rules, Validations, and State Transitions

### Direct Methods Common Preconditions

- The device must already be activated (see [F02 Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)) and must belong to at least one device group; a device with no resolvable group returns a validation error.
- The caller must be authorized on the device's group (and the device itself), following the same IAM/Profiles authorization pattern used elsewhere in the platform (see also [F04 Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md) for how group/device permissions gate messaging).
- The payload must be a JSON object, no larger than 128 KB serialized, on both clouds.

### Direct Methods Timeout and Validation Rules

| Field | Cloud | Rule | Outcome on Violation |
| --- | --- | --- | --- |
| `responseTimeoutInSecs` | AWS | Must be between **5 and 15 seconds** inclusive when supplied; defaults to **15** when omitted. | `400` out-of-range validation error. |
| `responseTimeoutInSecs` | Azure | Must be between **5 and 25 seconds** inclusive when supplied; defaults to **25** when omitted. | `400` out-of-range validation error. |
| `payload` | Both | Required; must be valid JSON; serialized size must not exceed 128 KB. | `400` (missing/invalid JSON, or payload too large). |
| `name` | Azure | Required; identifies the device method to invoke. | `400` when missing or empty. |
| `groupId` | AWS | Required; must be one of the groups the target device belongs to. | `400` when missing/empty, or when the device is not associated with the supplied group. |
| `topicName` | AWS | Required; builds the full topic `{groupId}/{topicName}`. Allows letters, digits, `/`, `-`, `_`; cannot start or end with `/`, contain `//`, MQTT wildcards (`+`, `#`), or start with `$`. The combined topic must not exceed 256 bytes in UTF-8. | `400` invalid topic format, or `400` topic too long. |

- **An out-of-bounds timeout is rejected before the device is contacted on either cloud** — it is a request validation failure (`400`), not a cloud-reported outcome, and nothing is sent to the device or persisted as an event.
- **Region gate:** the device's group region must resolve to a supported AWS or Azure implementation; a device whose region cannot be resolved to either returns a "feature not supported for this resource" error. In normal operation this check is a safety net, since the platform routes by region prefix (any `azure*` region routes to the Azure implementation, everything else to AWS); it only becomes visible if a device somehow carries a region value that is not one of the platform's currently supported regions.
- There is no feature flag gating Direct Methods on either cloud as of this writing.

## Direct Methods Data and Persistence Behavior

- **AWS:** every terminal AWS outcome — delivered, offline, throttled, or delivery timeout — is persisted by the API itself as an event record immediately after the cloud call returns, independent of any IoT Rule. This is an explicit exception to the platform's normal rule-driven telemetry ingest path (see [Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)): there is no AWS IoT Rule involved in capturing a Direct Method event. The persisted record carries a trace identifier, the device's client identifier, the full topic, the serialized request payload, the outcome code (for example a "delivered" or "device offline" code), the nested response status, and the response timeout used. Persistence failures on this write are not surfaced to the caller; the HTTP response to the caller is unaffected by whether the event record was saved.
- **Azure:** the API persists an event record **only when the Azure call completes without an exception**, meaning the device actually responded (whether the device's own method handler reported success or an application-level failure status). The persisted record carries the device's client identifier, the raw request payload, the method name, the response timeout used, the device-reported status, and the device's response payload. **When the Azure call instead raises a not-connected/timeout error or a throttling error, no event record is written** — the caller receives an error response directly and there is nothing to query afterward for that invocation. This is an asymmetry QA should be aware of relative to AWS, where every outcome (including offline and timeout) is persisted.
- Both clouds tag the persisted record's event type as the Direct Method event type, the same type used across the platform's event query APIs, so historical Direct Method invocations (AWS successes/failures, and Azure successes) can be retrieved through the standard event-query surface alongside other device events.
- Retention of the persisted AWS event record follows the same time-to-live window used for other outbound-style event records (see [Disaster Recovery, Quotas, and Operational Limits](../foundation/disaster-recovery-and-quotas.md) and [Services and Components Catalog](../foundation/services-and-components.md) for the platform's general persistence conventions); no Direct-Methods-specific retention override exists.

## Direct Methods End-to-End Workflows

### AWS Direct Messaging Workflow

1. The application calls `POST /iot/v2.1/devices/{deviceId}/direct_methods` with `groupId`, `topicName`, `payload`, and an optional `responseTimeoutInSecs` and `name`.
2. The API resolves the device's group(s), confirms the supplied `groupId` is one the device belongs to, and authorizes the caller against that group/device.
3. The API validates the topic format, topic length, payload shape/size, and the timeout bound.
4. The API sends the message to AWS IoT Core on topic `{groupId}/{topicName}`, requesting delivery confirmation, and waits up to `responseTimeoutInSecs`.
5. AWS IoT Core reports one of: delivered, the device not currently connected (offline), the request throttled, or no confirmation within the timeout.
6. The API persists an event record for the outcome and returns **HTTP 200** with the outcome nested under `response.status` — the caller must inspect this field, not the HTTP status, to know whether the device actually received the command. This also means the device must already be **online and connected** at the moment of the call (see [F04 Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)); there is no fallback queue for an offline device under this feature.

### Azure Direct Method Workflow

1. The application calls the same endpoint with `name`, `payload`, and an optional `responseTimeoutInSecs`.
2. The API resolves the device's parent group, confirms the device's region is a supported Azure region, and authorizes the caller.
3. The API validates the payload shape/size, the method name, and the timeout bound.
4. The API invokes the named method on the device through Azure IoT Hub and waits up to `responseTimeoutInSecs` for the device to publish its response.
5. If the device responds in time, the API persists an event record with the device's reported status and response payload, and returns **HTTP 200** with that status at the top level of the body.
6. If the device cannot be reached, or does not respond within the timeout, the API returns an error response instead of HTTP 200, and no event record is persisted for that invocation (see [Direct Methods Data and Persistence Behavior](#direct-methods-data-and-persistence-behavior)). As with AWS, the device must already be connected for the invocation to succeed; there is no queuing for an offline device under this feature.

### Shared Preconditions Across Both Workflows

1. The device must be activated under an active group ([F02 Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)).
2. The device must currently hold an open MQTT/Hub connection and the necessary receive/method permissions ([F04 Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)); Direct Methods do not establish a connection or grant access on their own.
3. No asynchronous queue, stream, or background processor is involved in either workflow — both complete synchronously within the HTTP call, bounded by the response timeout.

## Direct Methods Error Handling and Edge Cases

| Scenario | Cloud | Outcome |
| --- | --- | --- |
| Device not found in the platform (unknown `deviceId`) | Both | `404` standard error envelope. |
| Caller lacks authorization on the group/device | Both | `403`. |
| Device has no resolvable group | Both | `400` validation error. |
| `responseTimeoutInSecs` outside the cloud's bounds | Both | `400` validation error; the device is never contacted. |
| Invalid/oversized payload, invalid topic (AWS), or missing method name (Azure) | Both | `400` validation error; the device is never contacted. |
| `groupId` not associated with the device, or AWS `groupId`/`topicName` missing | AWS | `400` validation error; the device is never contacted. |
| Device exists and is registered but is **not currently connected** to the broker | AWS | **HTTP 200** with `response.status = 404` and an offline-specific error code; message is **not queued**. |
| Device exists but is **not currently connected**, or does not publish a response within the timeout | Azure | A single error outcome is returned to the caller (HTTP, not HTTP 200) rather than a queued or deferred result; the underlying Azure IoT Hub channel distinguishes "device offline" from "no response received within the timeout" at the protocol level, but the platform's current implementation does not appear to surface that distinction separately to the caller — **flagged as unverified/uncertain** and worth confirming with a dedicated not-connected-vs-timeout test pair. |
| AWS cloud throttles the request | AWS | **HTTP 200** with `response.status = 429` and a throttled error code. |
| AWS delivery not confirmed within the timeout | AWS | **HTTP 200** with `response.status = 504` and a delivery-timeout error code. |
| Azure cloud throttles the request | Azure | `429`. |
| Region on the device cannot be resolved to a supported cloud | Both | A "feature not supported for this resource" style error (expected to be rare; see [Direct Methods Business Rules](#direct-methods-business-rules-validations-and-state-transitions)). |
| Disaster recovery mode active | Both | Direct Methods are on the platform's **DR write allowlist** and remain available during both Core DR and Message-Flow DR (see [Disaster Recovery, Quotas, and Operational Limits](../foundation/disaster-recovery-and-quotas.md)), unlike provisioning/configuration writes which are blocked. |

- **Known accepted platform quirk:** AWS Direct Methods report every terminal outcome — including device-offline and delivery-timeout — as HTTP 200 with the real result nested under `response.status`. Any caller or test that checks only the HTTP status code will incorrectly treat an offline or timed-out device as a success.
- **Known accepted platform quirk:** Azure Direct Methods, by contrast, use error-style HTTP responses (not HTTP 200) when the device cannot be reached or does not respond, and do not persist an event record for those cases — the opposite persistence behavior from AWS on failure paths.
- There is no retry or dead-letter mechanism for a failed Direct Method invocation on either cloud; a caller that wants another attempt must issue a new request.

## Direct Methods QA Considerations

### Direct Methods Positive Scenarios

- AWS: invoke a direct method against an online, subscribed device; verify HTTP 200 with `response.status = 200` and that an event record is created with the delivered outcome.
- Azure: invoke a direct method against an online device whose method handler returns success; verify HTTP 200 with a top-level success `status` and the device's response payload, and that an event record is created.
- Azure: invoke a direct method where the device's own method handler reports an application-level failure status; verify this still returns HTTP 200 with that status and payload, and is still persisted (distinguish this from the device being unreachable).
- Both clouds: omit `responseTimeoutInSecs` and verify the platform default is applied (15 for AWS, 25 for Azure).
- Both clouds: supply `responseTimeoutInSecs` at a valid in-range value and verify it is honored and echoed back in the response.

### Direct Methods Negative Scenarios

- AWS: missing `groupId`, missing/invalid `topicName` (wrong characters, wildcards, `$` prefix, too many slashes, or combined topic over 256 bytes), `groupId` not associated with the device, or malformed/oversized payload — all `400` before the device is contacted.
- Azure: missing/empty `name`, or malformed/oversized payload — `400` before the device is contacted.
- Caller lacking the required group/device permission on either cloud — `403`.
- Unknown `deviceId` — `404` standard error envelope (distinct from an AWS device being offline).
- A device whose group cannot be resolved — `400`.

### Direct Methods Boundary Scenarios

- AWS `responseTimeoutInSecs` at 4, 5, 15, and 16 seconds (4 and 16 rejected; 5 and 15 accepted).
- Azure `responseTimeoutInSecs` at 4, 5, 25, and 26 seconds (4 and 26 rejected; 5 and 25 accepted).
- Payload exactly at and one byte over the 128 KB serialized limit on both clouds.
- AWS combined topic (`{groupId}/{topicName}`) exactly at and one byte over the 256-byte limit.

### Direct Methods Integration Scenarios

- AWS: disconnect the device's MQTT session, invoke a direct method, and verify HTTP 200 with `response.status = 404` and that the event is still persisted with the offline outcome — the message must not appear anywhere as queued or pending.
- Azure: disconnect the device and invoke a direct method, and verify the resulting error response and confirm no event record is created for that invocation.
- Verify a device without the required receive/method permission on its group ([F04 Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)) cannot successfully receive a Direct Method even though the API call itself may return a terminal outcome.
- Verify a device that is not yet activated, or has no group ([F02 Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)), is rejected with a validation error rather than silently queued.
- Verify Direct Methods remain callable during simulated Core DR and Message-Flow DR, unlike provisioning-style writes which are blocked (see [Disaster Recovery, Quotas, and Operational Limits](../foundation/disaster-recovery-and-quotas.md)).
- Cross-cloud regression: send the exact same request shape used for F07's queued outbound/topic-publish flows to the Direct Methods endpoint and confirm the response is always synchronous and never shows a "Pending" or queued-style status on either cloud.

### Direct Methods Regression Hotspots

- HTTP 200 masking a real failure on AWS (offline, throttled, delivery-timeout) — any test or integration that checks only the HTTP status code will miss these.
- The AWS-vs-Azure response shape difference (nested `response.status` vs. top-level `status`) — a client or test written against one cloud's shape will misread the other's.
- The persistence asymmetry on failure: AWS persists every outcome; Azure persists only successful device responses, not not-connected/timeout/throttled outcomes.
- The unverified question of whether Azure's not-connected and no-response-within-timeout cases are actually distinguishable to the caller, versus collapsing into one error outcome (see [Direct Methods Error Handling and Edge Cases](#direct-methods-error-handling-and-edge-cases)).
- `name` being optional metadata on AWS (not sent to the device) versus mandatory and functionally meaningful on Azure (the method invoked) — easy to confuse when writing cross-cloud test data.

## Related Knowledge Base Documents

- [F02 Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)
- [F04 Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)
- [F07 Cloud-to-Device Messaging (AWS Topic Publish and Azure Outbound Messages)](./feature-cloud-to-device-messaging.md)
- [Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [Disaster Recovery, Quotas, and Operational Limits](../foundation/disaster-recovery-and-quotas.md)
- [Services and Components Catalog](../foundation/services-and-components.md)
