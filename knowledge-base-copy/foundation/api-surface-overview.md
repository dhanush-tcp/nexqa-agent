---
id: foundation-api-surface-overview
title: Trimble IoT API Surface Overview
category: foundation
domain: iot
services:
  - IoT Control Plane API
  - Bootstrap Configuration API
  - Bootstrap Certificate API
status: foundational
last_updated: 2026-12-08
tags:
  - api
  - rest
  - endpoints
  - bootstrap
  - legacy
  - pagination
  - openapi
---

# Trimble IoT API Surface Overview

## Machine-Readable API Contract

The consolidated OpenAPI 3.0.1 contract for the in-scope ASP.NET control plane and Python bootstrap applications is stored as YAML next to this overview:

- [OpenAPI: Trimble IoT Control Plane and Bootstrap API (2.1-consolidated)](./openapi-iot-control-plane-and-bootstrap-api-v2.1.yaml)

Use that file for exact paths, methods, request/response schemas, media types, `x-cloud-providers` annotations, and documented verification gaps. This Markdown overview remains the functional map for NexQA; the YAML is the source-oriented endpoint contract (`TrimbleCloud.IoT.Enrollment` excluded).

## API Families and Versioning

The Trimble IoT Platform exposes four logical HTTP API surfaces across three web deployables:

| API Surface | Base Path Pattern | Primary Consumers | Purpose |
| --- | --- | --- | --- |
| **Modern IoT Control Plane API** | `/iot/v2.1/*` (external gateway may expose `/cloud/iot/2.1/*`) | Trimble product backends and applications | Full device, group, state, messaging, routing, harvesting, log, replay, OTA, custom function, and credential management. |
| **Legacy Compatibility API** | `/legacy/*` | Legacy TCP/UDP and Profiles-era integrations | Backward-compatible device, group, topic, rule, event, consumer group, and access key operations. |
| **Admin and Internal APIs** | `/admin/*` and `/internal/iot/v2.1/*` | Internal Trimble services and operations | Azure onboarding administration, internal group listing, internal device lookup, and device SKU icon retrieval. |
| **Device Bootstrap APIs** | `/bootstrap/configurations/{id}` and `/v1/certificates*` | Product setup services and field devices | Storing device bootstrap public keys/connection context and rotating operational X.509 certificates. |

*Note:* Liveness health endpoints exist at `/iot/v2.1/healthcheck`, `/iot/healthcheck`, and Bootstrap health routes. They confirm process responsiveness only and do not verify downstream database or cloud connectivity.

## Modern IoT Control Plane Capability Map (`/iot/v2.1/*`)

| Functional Area | Representative Endpoint Patterns | Cloud Scope | Key Functional Notes |
| --- | --- | --- | --- |
| **Device Groups** | `/iot/v2.1/groups`, `/iot/v2.1/groups/{groupId}`, `/groups/{groupId}/endpoints`, `/groups/{groupId}/open_policy`, `/groups/{groupId}/access_keys` | AWS and Azure | Region determines cloud provider. Supports delivery endpoint discovery (including primary/secondary DR endpoints), AWS open-policy toggle, and temporary AWS STS or Azure Event Hub access credentials. |
| **Devices** | `/iot/v2.1/devices`, `/iot/v2.1/devices/{deviceId}`, `/devices/search`, `/devices/{deviceId}/policy` | AWS and Azure | Requires prior device registration in IAM (or legacy Profiles). Supports serial-number lookup, per-device custom AWS MQTT policies (when group open policy is off), and feature-flagged Multi-Group association. |
| **AWS Device Shadows** | `/iot/v2.1/devices/{deviceId}/shadow` (classic and named shadows) | AWS only | Read, update, delete, and list classic or named shadows. Supports group context when a device belongs to multiple groups. |
| **Azure Device Twins** | `/iot/v2.1/devices/{deviceId}/device_twin` | Azure only | Read and update Azure Device Twin desired properties and tags. Subject to Azure IoT Hub throttling under rapid updates. |
| **Device Last-Known-State (LKS)** | `GET /iot/v2.1/devices/{deviceId}/last_known_state` | AWS | Reads the validated, merged latest telemetry state document maintained asynchronously by the Telemetry Processor. |
| **MQTT Messaging and Retained** | `/iot/v2.1/topics/*`, `/iot/v2.1/retained_messages/*` | AWS | Publishes JSON or plain-text MQTT messages (supporting MQTT 5 properties such as message expiry and topic alias) and retrieves/manages retained messages. |
| **Azure Outbound Messages** | `/iot/v2.1/devices/{deviceId}/outbound_messages` | Azure only | Asynchronously queues cloud-to-device messages via SQS for delivery by Azure Outbound Processor, with feedback tracking in Cosmos DB. |
| **Direct Methods** | `POST /iot/v2.1/devices/{deviceId}/direct_methods` | AWS and Azure | Synchronous command invocation. **Azure** waits 5–25s (default 25s) for the device's application response. **AWS** waits 5–15s (default 15s) for delivery confirmation only and returns HTTP `200` with business status inside `response.status` (for example, `404` when the device is offline; message is not queued). |
| **AWS IoT Rules** | `/iot/v2.1/rules` | AWS only | Creates and manages SQL-based message routing to DynamoDB, SQS, MQTT republish, Firehose/DataOcean, or Custom Function Lambdas. |
| **Azure Routes and Consumer Groups** | `/iot/v2.1/routes`, `/iot/v2.1/consumer_groups` | Azure only | Configures Azure IoT Hub routing to Event Hubs or DataOcean capture and manages Event Hub consumer groups. |
| **Event and Message Harvesting** | `/iot/v2.1/events`, `/iot/v2.1/messages` | AWS (`/events`), Azure (`/messages`) | Queries stored device events/messages by device/client, topic, and time window with token/offset pagination. |
| **Device Logs** | `GET /iot/v2.1/device_logs` | AWS (`[Requires Clarification: whether Azure is supported]`) | Retrieves device log entries (`[Requires Clarification: query filters, payload contract, and retention period]`). |
| **Event Replay** | `/iot/v2.1/jobs/replay`, `/iot/v2.1/jobs/replay/{id}/schedules` | AWS only | Creates, schedules, pauses, resumes, and cancels historical telemetry replay jobs republished to `iot-replay-telemetry-{groupId}`. |
| **Firmware and OTA Jobs** | `/iot/v2.1/jobs/ota_firmware`, `/iot/v2.1/jobs/ota` | AWS only | Registers digitally signed firmware from DataOcean/File Service, triggers async preparation, creates device/group OTA update jobs, and lists or cancels executions. |
| **Custom Functions** | `/iot/v2.1/custom_function`, `/iot/v2.1/custom_function_runtime` | AWS only | Lists supported runtimes and creates/manages custom parser Lambdas invoked by AWS IoT Rules. |
| **Admin and Internal** | `/admin/onboard_requests`, `/internal/iot/v2.1/groups`, `/internal/iot/v2.1/devices/{id}`, `/internal/iot/v2.1/device_skus/{sku}/icon` | AWS and Azure | Azure hub onboarding workflow, internal group listing, internal device details, and SKU icon lookup. Note differing JWT authentication rules across internal endpoints (see [Authentication and Authorization](./authentication-and-authorization.md)). |

## Bootstrap API Surface

| Endpoint | Purpose | Caller Authentication |
| --- | --- | --- |
| `GET / PUT / PATCH / DELETE /bootstrap/configurations/{id}` | Create, retrieve, update (including unlocking rotation locks by setting status to `Active`), or delete a device bootstrap record. | TID bearer JWT validated against JWKS (audience check disabled). |
| `POST /v1/certificates` | Request a rotated operational X.509 certificate for a bootstrapped device. Enforces rotation window counters and locks. | Device-signed JWT (RS256 or ES256, expiry in future and under 1 hour) verified against the stored device public key. |
| `POST /v1/certificates/probe` | Validate bootstrap certificate readiness/configuration without completing full rotation (`[Requires Clarification: exact validation checks and whether probe failures affect rotation lock counters]`). | Device-signed JWT verified against stored public key. |

## Cross-Cutting API Contract Behaviors

### Synchronous Versus Asynchronous Completion
- **Synchronous control-plane operations** return immediately after cloud and database updates complete (for example, creating a group, publishing an MQTT message, or reading a shadow).
- **Asynchronous operations** accept the request, persist an initial state (such as `PENDING`), enqueue work to SQS or DynamoDB Streams, and complete via a background processor. Key async APIs include:
  - Firmware registration (`POST /iot/v2.1/jobs/ota_firmware`)
  - Custom Function creation (`POST /iot/v2.1/custom_function`)
  - Azure outbound messages (`POST /iot/v2.1/devices/{deviceId}/outbound_messages`)
  - Event Replay jobs (`POST /iot/v2.1/jobs/replay`)
  - **Accepted async deletion quirk:** `DELETE /iot/v2.1/jobs/ota/{id}` deletes the control-plane record and returns HTTP `204` as soon as AWS accepts deletion (`DELETION_IN_PROGRESS`), even while AWS is still deleting device executions asynchronously. Subsequent reads immediately return `404`, linked firmware may become deletable early, and concurrent large deletes can hit AWS's 10-job concurrent deletion limit.

### Pagination Behavior
- **AWS resource and event queries** use continuation/opaque token-based pagination backed by DynamoDB query pages.
- **Azure message harvesting** uses offset/skip-style pagination against Cosmos DB, which can degrade in performance or shift items when new messages arrive during deep pagination.

### Error Status Conventions and Contract Caveats
- Standard HTTP status classes are used across the REST API (`200`/`201`/`202`/`204` for success, `400` for validation errors, `401`/`403` for authentication/authorization or DR blocks, `404` for missing resources, `409` for uniqueness/state conflicts, `429` for throttling, `5xx` for server or downstream failures).
- **Important exception on AWS Direct Methods:** Terminal device outcomes (such as device offline `404`) are returned inside an HTTP `200` response body under `response.status` rather than as an HTTP `404` status code.
- **Disaster Recovery write blocking:** During Core DR or region-scoped Message-Flow DR, non-allowlisted write requests (`POST`, `PUT`, `DELETE`) return HTTP `403` with a disaster-mode message, while reads (`GET`) and allowlisted messaging paths remain available.

## API QA Considerations

- **Cloud-mismatch negative tests:** Verify that AWS-only endpoints (shadows, rules, OTA, replay, custom functions) reject or handle Azure-group devices cleanly, and Azure-only endpoints (device twin, outbound messages, routes, consumer groups) reject AWS-group devices cleanly.
- **Direct Method contract difference:** Do not assert HTTP `404` for an offline AWS device on `POST /iot/v2.1/devices/{deviceId}/direct_methods`; assert HTTP `200` with `response.status = 404` and verify no message is queued for later delivery.
- **Async state verification:** For firmware, custom functions, replay jobs, and Azure outbound messages, test the full status progression (`PENDING` to terminal state) rather than stopping at the initial HTTP response.
- **Pagination stability:** Test boundary page sizes, empty result sets, invalid pagination tokens, and concurrent writes during Azure message pagination.
- **Legacy parity and non-regression:** Changes to shared core orchestration or entities can inadvertently impact `/legacy/*` endpoints.

## Items Requiring Clarification

- `[Requires Clarification]` Exact external API Gateway path mapping (`/cloud/iot/2.1/*` versus `/iot/v2.1/*`), rate-limiting policies, and payload size caps.
- `[Requires Clarification]` Exact functional behavior, inputs, filtering parameters, cloud scope, and retention for `GET /iot/v2.1/device_logs`.
- `[Requires Clarification]` Exact difference in validation and lock-counter behavior between `POST /v1/certificates/probe` and `POST /v1/certificates`.
- `[Requires Clarification]` Complete error-code taxonomy and standardized error response payload schema across all modern, legacy, and bootstrap endpoints.

## Related Knowledge Base Documents

- [OpenAPI: Trimble IoT Control Plane and Bootstrap API (2.1-consolidated)](./openapi-iot-control-plane-and-bootstrap-api-v2.1.yaml)
- [IoT System Overview](./system-overview.md)
- [IoT Services and Components Catalog](./services-and-components.md)
- [IoT Authentication and Authorization](./authentication-and-authorization.md)
- [IoT Disaster Recovery and Quotas](./disaster-recovery-and-quotas.md)
- [IoT Data Model and Persistence](./data-model-and-persistence.md)
