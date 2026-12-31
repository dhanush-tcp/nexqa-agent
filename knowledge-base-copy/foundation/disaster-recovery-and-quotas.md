---
id: foundation-disaster-recovery-and-quotas
title: Trimble IoT Disaster Recovery, Quotas, and Operational Limits
category: foundation
domain: iot
services:
  - IoT Control Plane API
  - Disaster Resource Manager
  - Bootstrap Certificate API
status: foundational
last_updated: 2026-11-29
tags:
  - disaster-recovery
  - dr
  - quotas
  - limits
  - throttling
  - aws
  - azure
---

# Trimble IoT Disaster Recovery, Quotas, and Operational Limits

## Disaster Recovery (DR) Operating Modes

The Trimble IoT Platform supports continuous cross-region metadata replication and controlled request filtering during regional outages so connected devices can maintain live messaging continuity.

### API Operational Modes
| Mode / Flag | Behavior |
| --- | --- |
| **Regular Mode** | Normal production behavior: full CRUD, standard authorization, and rollback compensation active. |
| **Replication Mode** | Used internally when receiving replicated writes from `Disaster Resource Manager` in the paired region. Bypasses external resource authorization and rollback compensation. |
| **Core DR Mode** | Activated during a core control-plane disaster. Blocks all non-allowlisted write requests (`POST`, `PUT`, `DELETE`) globally with HTTP `403` ("Not allowed to perform this action in disaster mode"). |
| **Message-Flow DR Mode** | Activated for specific impacted regions (`MessageFlowDRRegions`). Blocks non-allowlisted writes only for affected regions while allowing normal operations in healthy regions. |

### Allowed Versus Blocked Operations During DR

| Operation Category | Behavior During DR | Functional Details |
| --- | --- | --- |
| **Read Requests (`GET`)** | **Allowed** | Read APIs remain accessible during both Core DR and Message-Flow DR. |
| **Live Messaging Writes (`POST`, `PUT`, `DELETE`)** | **Allowed (Allowlisted Paths)** | Writes to configured messaging paths remain available: `topics`, `shadow`, `outbound_messages`, `direct_methods`, and `device_twin`. |
| **Provisioning and Configuration Writes** | **Blocked (HTTP `403`)** | Creating or modifying Device Groups, activating new Devices, creating IoT Rules/Routes, and managing OTA firmware/jobs are blocked/unsupported during DR. |
| **Historical Pre-DR Event Harvesting** | **Unsupported** | Pre-DR historical event records from the primary region are not replicated for retrieval in the DR region. |

### Application Failover and Post-Failback Draining
- During DR failover, consuming applications discover secondary SQS endpoints through the Device Group **Endpoints API** (`/iot/v2.1/groups/{groupId}/endpoints`).
- Applications obtain credentials for primary or secondary queues using the **Access Keys API** (`/iot/v2.1/groups/{groupId}/access_keys`) with primary/secondary selection parameters (`usePrimary` / `mode=primary|secondary`), allowing applications to drain remaining messages from secondary queues after failing back to the primary region.

## Verified Platform Quotas and Operational Limits

### AWS IoT Quotas and Defaults

| Capability / Resource | Limit / Default | Adjustable? | Notes |
| --- | --- | --- | --- |
| AWS IoT Rules per Device Group | **5** | Fixed | Enforced per group. |
| Consumer Groups per Device Group | **2** | Adjustable | Default group limit. |
| Shared Subscriptions per Device Group | **100** | `[Requires Clarification: whether fixed or adjustable]` | Applies to AWS MQTT shared subscriptions. |
| Active Replay Jobs (`InProgress` or `Paused`) per Group | **5** | Adjustable | Limits concurrent active replay workloads per group. |
| Registered Firmwares per Device Group | **50** | Adjustable | Cannot delete firmwares in `PENDING`/`IN_PROGRESS` or linked to OTA jobs. |
| Concurrent Deleting AWS OTA Jobs | **10** | AWS hard limit | Exceeding this during large concurrent `DELETE /iot/v2.1/jobs/ota/{id}` calls triggers `LimitExceededException`. |
| MQTT 5 Maximum Message Expiry | **604,800 seconds (7 days)** | Fixed | Maximum message expiry interval on MQTT 5 publishes. |
| MQTT 5 Topic Alias Maximum | **8 per connection** | Fixed | Maximum topic aliases per device MQTT connection. |
| MQTT Retained Message Publish Rate | **1 per second per topic** | Fixed | Exceeding rate can throttle or drop retained publishes. |
| AWS Direct Method Timeout | **5–15 seconds** (default **15s**) | Per request | Synchronous delivery confirmation only; offline returns HTTP `200` with `response.status = 404` and does not queue. |
| AWS Temporary SQS Credentials (STS) | **1 hour** | Fixed | Returned by Access Keys API; callers must refresh before expiry. |

### Azure IoT Quotas and Defaults

| Capability / Resource | Limit / Default | Adjustable? | Notes |
| --- | --- | --- | --- |
| Azure IoT Hub Routes per Device Group | **5** | Default | Scoped per group. |
| Consumer Groups per Azure Event Hub | **5** | Hard limit | Enforced by Azure Event Hubs. |
| Simultaneous Topic Subscriptions per Azure Device | **5** | Hard limit | Enforced by Azure IoT Hub. |
| Default Azure IoT Hub Tier and Capacity | **S1, 1 unit** | Configurable per hub | 400,000 messages/day/unit; 1.67 cloud-to-device messages/sec/unit; up to 3x burst for up to 1 minute. |
| Azure Direct Method Timeout | **5–25 seconds** (default **25s**) | Per request | Synchronous device application response. |
| Azure Device Twin Update Throttling | Hub tier rate limit | Per hub tier | Rapid successive Device Twin updates trigger `TooManyRequests` throttling. |

### Cross-Cloud Device, Identity, and Bootstrap Limits

| Capability / Resource | Limit / Rule | Notes |
| --- | --- | --- |
| Device Serial Number Uniqueness | Unique within a Device Group | Checked via eventually consistent index lookup (concurrent race risk). |
| Active X.509 Certificates per Device (IAM) | **5** | Hard IAM limit; affects provisioning and bootstrap rotation. |
| Bootstrap Successful Rotations (24h window) | **10** | Exceeding triggers `SuccessRotationLock`. |
| Bootstrap Consecutive Failed Rotations (24h window) | **10** | Exceeding triggers `FailureRotationLock`; HTTP `429` does **not** increment failure count. |
| Bootstrap Device-Signed JWT Lifetime | Future expiry, **< 1 hour** | Enforced by `Bootstrap Certificate API` (`RS256` / `ES256`). |

## Accepted Known Operational Behavior

- **Asynchronous AWS OTA Job Deletion:** Calling `DELETE /iot/v2.1/jobs/ota/{id}` immediately deletes the IoT control-plane job record and returns HTTP `204` once AWS accepts the delete request (`DELETION_IN_PROGRESS`). While AWS finishes removing executions asynchronously, subsequent `GET` requests return `404`, associated firmware may unlock early, and bulk deletions exceeding 10 concurrent deleting jobs can fail with `LimitExceededException`. This behavior is accepted for the current API version.

## QA Considerations for DR and Quotas

- **Core DR write-blocking matrix:** Verify every allowlisted messaging endpoint (`topics`, `shadow`, `outbound_messages`, `direct_methods`, `device_twin`) and `GET` endpoint succeeds during Core DR, while every provisioning/configuration write (`groups`, `devices`, `rules`, `routes`, `ota_firmware`, `ota`, `replay`, `custom_function`) returns HTTP `403`.
- **Message-Flow DR regional isolation:** Verify writes to an impacted region in `MessageFlowDRRegions` return HTTP `403`, while identical writes to an unaffected region succeed normally.
- **Failback queue draining:** Test switching Access Keys between primary and secondary modes after failback to confirm no telemetry messages are stranded in secondary SQS queues.
- **Quota boundary and count-bug testing:** Because relationship count checks use unmaterialized query counts, test creating resources at `limit - 1`, `limit`, and `limit + 1` (for example, 5th and 6th AWS Rules, 5th and 6th active Replay jobs, 50th and 51st Firmwares), including with large group sizes that span multiple query pages.
- **Direct Method timeout boundaries:** Test below-minimum (`< 5s`), default (omitted), and above-maximum (`> 15s` on AWS, `> 25s` on Azure) timeout inputs.
- **Azure burst and Twin throttling:** Load-test Azure outbound C2D delivery above 1.67 msg/sec/unit and rapid Device Twin updates to verify clean `429` / `TooManyRequests` handling and recovery.

## Items Requiring Clarification

- `[Requires Clarification]` Exact region-pairing topology for Disaster Recovery (which AWS/Azure regions pair as primary and secondary).
- `[Requires Clarification]` Maximum payload size limits for MQTT publishes, AWS Shadows, Azure Device Twins, Azure outbound messages, and Direct Methods.
- `[Requires Clarification]` Maximum number of groups allowed per device when Multi-Group mode is enabled.
- `[Requires Clarification]` Exact request rate limits (HTTP `429` thresholds) enforced per client/account at the API Gateway and Bootstrap API layers.

## Related Knowledge Base Documents

- [IoT System Overview](./system-overview.md)
- [IoT API Surface Overview](./api-surface-overview.md)
- [IoT Events and Asynchronous Workflows](./events-and-async-workflows.md)
- [IoT Data Model and Persistence](./data-model-and-persistence.md)
