---
id: foundation-glossary
title: Trimble IoT Domain Glossary
category: foundation
domain: iot
status: foundational
last_updated: 2026-11-29
tags:
  - glossary
  - terminology
  - definitions
  - knowledge-base
---

# Trimble IoT Domain Glossary

## Purpose

This glossary establishes consistent definitions for Trimble IoT domain concepts, cloud features, and platform terms referenced across the Knowledge Base so QA engineers share a common vocabulary.

## Core IoT Terms

| Term | Definition |
| --- | --- |
| **Access Keys** | Temporary or scoped consumer credentials returned by the IoT Control Plane API allowing applications to consume telemetry from a Device Group's AWS SQS queues (1-hour STS credentials, primary or secondary for DR) or Azure Event Hubs. |
| **AEMP / Trimble Harvester** | Trimble IoT telematics integration capability for ingesting standardized OEM fleet feeds (AEMP 1.2, AEMP 2.0, CAT). |
| **Bootstrap Configuration** | Pre-activation record storing a device's public key, hardware metadata, connection context, group association, and certificate rotation lock state. |
| **Certificate Rotation Lock** | Security safeguard (`SuccessRotationLock` or `FailureRotationLock`) enforced by the Bootstrap Certificate API after exceeding 10 successful rotations or 10 consecutive failed rotations within 24 hours. Can be cleared by patching configuration status to `Active`. |
| **Consumer Group** | Named independent stream reader configuration enabling multiple downstream applications to read from the same Azure Event Hub or AWS group consumer setup without competing for offsets. |
| **Core DR Mode** | Platform-wide Disaster Recovery mode that keeps reads and allowlisted live messaging writes operational while blocking all other control-plane writes with HTTP `403`. |
| **Custom Authorizer** | AWS IoT Core Lambda authorizer that validates TID JWTs fail-closed, checks IAM/Authz permissions for applications, and dynamically returns least-privilege MQTT policies (supporting multi-group policy union). |
| **Custom Function** | Customer-supplied parser Lambda provisioned asynchronously by IoT and invoked by an AWS IoT Rule to transform incoming device telemetry. |
| **DataOcean** | Legacy Trimble binary file storage service used for OTA firmware packages and archived telemetry exports; targeted for retirement in early 2027 and succeeded by **File Service**. |
| **Device** | An IoT-activated device identity linked to an authoritative IAM (or legacy Profiles) device record and associated with one or more Device Groups. |
| **Device Group** | Logical container for devices that establishes cloud provider (`AWS` or `Azure`), cloud region (`aws-us`, `aws-eu`, `aws-ap`, `azure-us`), delivery topology, and default policy posture. |
| **Device Twin (Azure)** | JSON state document managed by Azure IoT Hub storing device tags, desired properties, and reported properties. |
| **Direct Method** | Synchronous cloud-to-device invocation API (`POST /iot/v2.1/devices/{deviceId}/direct_methods`). On Azure, waits 5–25s for the device's application response; on AWS, waits 5–15s for delivery confirmation only and returns HTTP `200` with business status in `response.status`. |
| **Event Harvesting** | Retrieving stored device telemetry events (AWS `/iot/v2.1/events`) or messages (Azure `/iot/v2.1/messages`) filtered by device/client, topic, and time range. |
| **Event Replay** | AWS-only capability to schedule and republish previously stored historical events to a group's replay MQTT topic (`iot-replay-telemetry-{groupId}`). |
| **File Service** | Strategic Trimble platform binary file storage service replacing legacy DataOcean. |
| **IAM (Trimble IAM)** | Authoritative Trimble platform service owning accounts, users, devices, certificates (max 5 active per device), applications, groups, RBAC, and TRNs. Successor to Profiles. |
| **IAM-to-Profiles Fallback** | Migration mechanism (`iot_iam_devices`) allowing specific groups or devices to temporarily route authorization to legacy Profiles/Authz instead of IAM. |
| **IoT Rule (AWS)** | SQL-based routing rule in AWS IoT Core forwarding matching MQTT messages to DynamoDB, SQS, MQTT republish, Firehose/DataOcean, or a Custom Function. |
| **Last-Known-State (LKS)** | Validated, merged latest telemetry state document per device maintained asynchronously in regional DynamoDB (`iot_telemetry_state_{us, ap, eu}`) using per-leaf Last-Write-Wins (LWW) on reading timestamp (`spt`), readable via `GET /iot/v2.1/devices/{deviceId}/last_known_state`. |
| **Message-Flow DR Mode** | Region-scoped Disaster Recovery mode that blocks non-allowlisted control-plane writes only for configured impacted regions while preserving reads and allowlisted live messaging. |
| **Multi-Group Mode** | Feature-flagged capability allowing a single IoT device to belong to multiple Device Groups, impacting deletion semantics, shadow context, Custom Authorizer policy union, and system-event fan-out. |
| **Open Policy (AWS)** | Default Device Group MQTT access posture granting devices access to `{groupId}/*` topics; disabling it enables per-device custom MQTT policies. |
| **OTA Update Job** | AWS-only job distributing a digitally signed, `SUCCESS`-prepared firmware package to target devices or a Device Group. |
| **Outbound Message (Azure)** | Asynchronous cloud-to-device message queued via SQS, delivered by `Azure Outbound Processor` to Azure IoT Hub, and tracked via `Feedback Consumer` in Cosmos DB. |
| **Profiles / Authz** | Legacy Trimble EDM profile and policy authorization services being replaced by IAM. Still supported for Profiles-origin groups and legacy APIs. |
| **Replication Mode** | Internal IoT Control Plane API mode used for cross-region DR replication from `Disaster Resource Manager`; bypasses external resource authorization and rollback compensation. |
| **Rollback Handler** | SQS-triggered compensating Lambda that undoes completed steps of a failed multi-step control-plane provisioning operation. |
| **Route (Azure)** | Azure IoT Hub message routing rule sending device messages to Azure Event Hubs or DataOcean Blob capture. |
| **Shadow (AWS)** | Classic or named JSON state document in AWS IoT Core storing desired and reported device state, accessible even when a device is offline. |
| **TID (Trimble Identity)** | Trimble OAuth 2.0 / OIDC authentication service issuing user, application, and device JWTs and JWKS keys. |
| **Trimble Event Service** | Platform CloudEvents pub/sub transport (30-day retention) delivering Profiles deletion, License, and Shipment events to IoT workers. |

## Related Knowledge Base Documents

- [Trimble IoT Knowledge Base Index](../README.md)
- [IoT System Overview](./system-overview.md)
- [IoT Services and Components Catalog](./services-and-components.md)
