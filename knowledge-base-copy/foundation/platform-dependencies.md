---
id: foundation-platform-dependencies
title: Trimble IoT Platform Dependencies and Integration Boundaries
category: foundation
domain: iot
services:
  - IoT Control Plane API
  - Bootstrap Configuration API
  - Bootstrap Certificate API
  - Custom Authorizer
  - Events Listener
  - OTA Firmware Processor
  - S3 Event Trigger
  - Azure Storage Processor
  - License Events Processor
  - Shipment Event Processor
  - Bootstrap Migration
status: foundational
last_updated: 2026-11-29
tags:
  - dependencies
  - tid
  - iam
  - profiles
  - dataocean
  - file-service
  - event-service
  - aws
  - azure
---

# Trimble IoT Platform Dependencies and Integration Boundaries

## Dependency Overview

The Trimble IoT Platform does not operate in isolation. Device onboarding, API authorization, MQTT authentication, firmware distribution, event archiving, and lifecycle cleanup depend on six core Trimble platform services plus AWS and Azure cloud infrastructure.

## Trimble Platform Dependencies

| External Platform Service | Role in IoT Workflows | Primary IoT Consumers | Impact When Unavailable or Misconfigured |
| --- | --- | --- | --- |
| **Trimble Identity (TID)** | Issues OAuth 2.0 / OIDC JWTs for users, applications, and devices; provides JWKS public keys; supports device mTLS token exchange (`mtls.id.trimble.com`) and controller-to-sensor token delegation. Does **not** own accounts, RBAC, or device registration. | Upstream API Gateway, `Bootstrap Configuration API`, `Custom Authorizer` | Applications and token-authenticated MQTT devices cannot authenticate or refresh tokens; JWKS fetch failures cause `Custom Authorizer` and Bootstrap Configuration API to fail closed. |
| **Trimble IAM** | Authoritative master store for accounts, users, devices (registration, X.509 certs, transfers, `doingBusinessWith`), applications, groups, RBAC roles/permissions, and TRNs. Successor to Profiles. Enforces max **5 active certificates per device**. | `IoT Control Plane API`, `Custom Authorizer`, `Shipment Event Processor`, `Bootstrap Migration` | Modern device activation, IAM-origin authorization, certificate issuance/rotation against IAM limits, and shipment device creation/transfer fail. |
| **Trimble Profiles and Authz (Legacy)** | Legacy EDM profile store and authorization service targeted for end-of-life. Still active for Profiles-origin groups, `/legacy/*` APIs, and groups/devices with an IAM-to-Profiles fallback override. | `IoT Control Plane API`, `Custom Authorizer`, `Events Listener` | Legacy device activation, Profiles-origin authorization, and fallback-flagged groups fail; Profile deletion events stop cleaning up legacy devices. |
| **DataOcean (Legacy) / File Service (Successor)** | External binary file storage for digitally signed OTA firmware packages and archived telemetry/event exports. DataOcean is scheduled for retirement in early 2027, with File Service as its platform successor. | `IoT Control Plane API`, `OTA Firmware Processor`, `S3 Event Trigger`, `Azure Storage Processor` | Firmware registration/preparation fails (`PENDING`/error); AWS S3 and Azure Blob archived event exports fail to upload. |
| **Trimble Event Service** | Platform CloudEvents pub/sub bus (30-day retention; WebSocket, HTTP pull, and Kafka delivery; ACK wait 5s–1h; max 500 unacked). | `Events Listener`, `License Events Processor`, `Shipment Event Processor` | Profile deletions are not propagated to IoT device cleanup; license side effects and hardware shipment device registrations stall until connectivity recovers. |

## Cloud Provider Dependencies

| Cloud Platform | Dependent IoT Capabilities | Key Operational Sensitivity |
| --- | --- | --- |
| **AWS IoT Core and AWS Managed Services** | MQTT broker, X.509 and Custom Authorizer authentication, Classic/Named Shadows, IoT Rules, OTA Jobs and Streams, DynamoDB/Streams, SQS, Firehose, S3, STS temporary credentials, Lambda, CloudWatch Logs. | Hard regional quotas (rules/group, concurrent OTA job deletions = 10, retain publish rate = 1/sec/topic), eventual consistency on DynamoDB GSIs, and STS 1-hour credential lifetime. |
| **Azure IoT Hub and Azure Managed Services** | Azure MQTT connectivity, Device Twins, Direct Methods, IoT Hub Routes, Cloud-to-Device outbound delivery and feedback, Event Hubs, Consumer Groups, Blob Capture, Cosmos DB (MongoDB API), Azure Functions. | Hard Azure limits (max 5 simultaneous topic subscriptions per device, max 5 consumer groups per Event Hub), S1 tier daily message and C2D burst throttling, and rapid Device Twin update throttling (`TooManyRequests`). |

## Relevant Platform Mandates for QA

Two platform-wide Trimble mandates directly govern IoT QA checks:

1. **Common Data Identifiers:** IoT resources and integrations must reference authoritative TID and IAM identifiers as primary cross-service keys rather than creating detached local identities.
2. **Standardized Device OS and IoT Flow:** Modern connected hardware integrations follow the standardized device registration flow (Bedrock, Platform IoT Gateway, and IAM device registration prior to IoT activation).

## Dependency Failure and Integration QA Considerations

- **Precondition enforcement (IAM/Profiles registration):** Verify that attempting to activate a device in IoT before it is registered in IAM (or legacy Profiles) fails cleanly without leaving orphaned records in `iotcore` or `iot_relations`.
- **IAM 5-certificate ceiling:** Test certificate issuance and bootstrap rotation when a device already holds 5 active certificates in IAM to verify graceful error handling and ensure failure counters behave as expected.
- **Profiles-to-IAM migration coexistence:** When testing authorization, device creation, or deletion, verify both IAM-origin and Profiles-origin groups, plus fallback-flagged groups in `iot_iam_devices`.
- **DataOcean-to-File-Service transition:** Validate whether firmware URLs and S3/Blob archival uploads work with current DataOcean endpoints and confirm expected behavior once File Service migration begins (`[Requires Clarification: current File Service migration status and cutover timeline]`).
- **Event Service reconnection and replay:** Verify that `Events Listener`, `License Events Processor`, and `Shipment Event Processor` recover cleanly after Trimble Event Service disconnects without dropping or corrupting device state within the 30-day retention window.
- **Temporary credential expiry:** Test AWS group SQS consumption past the 1-hour STS temporary credential window to confirm applications refresh credentials cleanly via the Access Keys API.

## Items Requiring Clarification

- `[Requires Clarification]` Current production migration progress and exact cutoff plan from DataOcean to File Service across `OTA Firmware Processor`, `S3 Event Trigger`, and `Azure Storage Processor`.
- `[Requires Clarification]` Timeline and deprecation criteria for legacy Profiles/Authz support and the `iot_iam_devices` fallback mechanism.
- `[Requires Clarification]` Exact downstream retry, timeout, and circuit-breaker thresholds used by the IoT Control Plane API when calling IAM, Profiles/Authz, and DataOcean.

## Related Knowledge Base Documents

- [IoT System Overview](./system-overview.md)
- [IoT Authentication and Authorization](./authentication-and-authorization.md)
- [IoT Events and Asynchronous Workflows](./events-and-async-workflows.md)
- [IoT Disaster Recovery and Quotas](./disaster-recovery-and-quotas.md)
