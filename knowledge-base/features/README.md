---
id: features-index
title: Trimble IoT Feature Knowledge Index
category: index
domain: iot
status: active
last_updated: 2026-12-05
tags:
  - features
  - index
  - roadmap
  - nexqa
---

# Trimble IoT Feature Knowledge Index

## Purpose

This directory stores detailed, feature-level functional knowledge for NexQA. Feature documents are added incrementally as each capability is investigated, following the [Document Template and Content Standards](../standards/template-and-standards.md).

## Published Feature Documents

### P0 — Critical Platform Features (Draft)

| ID | Feature Document | Primary Cloud Scope | Status |
| --- | --- | --- | --- |
| F01 | [Device Group Lifecycle and Delivery Topology](./feature-device-group-lifecycle.md) | AWS and Azure | Draft |
| F02 | [Device Activation, Lifecycle, and Multi-Group Membership](./feature-device-activation-lifecycle.md) | AWS and Azure | Draft |
| F03 | [Resource Authorization (IAM and Profiles)](./feature-resource-authorization.md) | AWS and Azure | Draft |
| F04 | [Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md) | AWS (custom policy, custom authorizer) and Azure | Draft |
| F05 | [Device Bootstrap and Certificate Rotation](./feature-bootstrap-certificate-rotation.md) | AWS and Azure | Draft |
| F06 | [Firmware Management and OTA Updates](./feature-firmware-ota-updates.md) | AWS | Draft |
| F07 | [Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md) | AWS and Azure | Draft |
| F08 | [AWS Message Routing Rules](./feature-aws-message-routing-rules.md) | AWS | Draft |

Feature documents describe end-to-end behaviour, dependencies, rules, and QA considerations. They intentionally exclude source code and API contract details. Foundational platform knowledge is available in the [Knowledge Base Index](../README.md).

## Planned Feature Backlog

The following IoT capabilities are candidates for incremental feature-by-feature documentation as priorities are confirmed:

| Candidate Feature | Primary Cloud Scope | Status |
| --- | --- | --- |
| Device Group Lifecycle and Delivery Topology | AWS and Azure | Draft (F01) |
| Device Lifecycle, Multi-Group Support, and Custom Policies | AWS and Azure | Draft (F02, F04) |
| Device Bootstrap Configuration and Certificate Rotation | AWS and Azure (IAM/Profiles) | Draft (F05) |
| MQTT Messaging, Retained Messages, and MQTT 5 Options | AWS | Planned |
| Device State Management (AWS Shadows and Azure Device Twins) | AWS and Azure | Planned |
| Cloud-to-Device Messaging (Azure Outbound and AWS/Azure Direct Methods) | AWS and Azure | Draft (F07) |
| AWS IoT Rules, Custom Functions, and DataOcean Export | AWS | Draft (F08) |
| Azure Routes, Event Hubs, Consumer Groups, and DataOcean Capture | Azure | Planned |
| Event and Message Harvesting | AWS and Azure | Planned |
| Event Replay Scheduling and Execution | AWS | Planned |
| Firmware Management and OTA Update Jobs | AWS | Draft (F06) |
| Device Telemetry Ingest and Last-Known-State (LKS) | AWS | Planned |
| Device Logs Retrieval | AWS (`[Requires Clarification: whether Azure is also supported]`) | Planned |
| Platform Event Integrations (Profile Deletion, License, Shipment) | AWS and Azure | Planned |
| Legacy TCP/UDP Compatibility APIs | AWS / Legacy | Planned |
| AEMP / Trimble Harvester Telematics Integrations | `[Requires Clarification: supported cloud providers and core IoT boundary]` | Planned |

## Related Knowledge Base Documents

- [Trimble IoT Knowledge Base Index](../README.md)
- [Document Template and Content Standards](../standards/template-and-standards.md)
- [IoT System Overview](../foundation/system-overview.md)
