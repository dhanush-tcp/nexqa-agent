---
id: features-index
title: Trimble IoT Feature Knowledge Index
category: index
domain: iot
status: active
last_updated: 2026-12-28
tags:
 - features
 - index
 - roadmap
 - nexqa
---

# Trimble IoT Feature Knowledge Index

## Purpose

This directory stores detailed, feature-level functional knowledge for NexQA. Feature documents are added incrementally as each capability is investigated, following the [Document Template and Content Standards](./standards/template-and-standards.md).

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

### P1 — High Importance Features (Draft)

| ID | Feature Document | Primary Cloud Scope | Status |
| --- | --- | --- | --- |
| F09 | [Azure Routes, Event Hubs, and Inbound Persistence](./feature-azure-routes-event-hubs.md) | Azure | Draft |
| F10 | [Application Message Consumption and Access Credentials](./feature-application-message-consumption.md) | AWS and Azure | Draft |
| F11 | [Direct Methods](./feature-direct-methods.md) | AWS and Azure | Draft |
| F12 | [Device State Management](./feature-device-state-management.md) | AWS (shadows) and Azure (twins) | Draft |
| F13 | [Telemetry Validation and Last-Known-State (LKS)](./feature-telemetry-validation-lks.md) | AWS | Draft |
| F14 | [System Event and Error Notifications](./feature-system-event-error-notifications.md) | AWS | Draft |
| F15 | [Event and Message Harvesting](./feature-event-message-harvesting.md) | AWS (events) and Azure (messages) | Draft |
| F16 | [Certificate Expiry Notifications](./feature-certificate-expiry-notifications.md) | AWS and Azure | Draft |
| F17 | [Platform License Event Notifications](./feature-platform-license-event-notifications.md) | AWS and Azure | Draft |
| F18 | [Disaster Recovery and Regional Failover](./feature-disaster-recovery-regional-failover.md) | AWS (Azure: endpoints only) | Draft |
| F19 | [Provisioning Orchestration and Rollback Compensation](./feature-provisioning-orchestration-rollback.md) | AWS and Azure | Draft |
| F20 | [Telemetry Archival and File Storage Export (DataOcean to File Service)](./feature-telemetry-archival-file-storage-export.md) | AWS and Azure | Draft |
| F23 | [IAM Device Lifecycle Management (CRUD, Block/Unblock, Search, DMA)](./feature-iam-device-lifecycle-management.md) | AWS | Draft |
| F24 | [Device Account Transfer](./feature-device-account-transfer.md) | AWS | Draft |

Feature documents describe end-to-end behaviour, dependencies, rules, and QA considerations. They intentionally exclude source code and API contract details. Foundational platform knowledge is available in the [Knowledge Base Index](./README.md).

## Planned Feature Backlog

The following IoT capabilities are candidates for incremental feature-by-feature documentation as priorities are confirmed:

| Candidate Feature | Primary Cloud Scope | Status |
| --- | --- | --- |
| Device Group Lifecycle and Delivery Topology | AWS and Azure | Draft (F01) |
| Device Lifecycle, Multi-Group Support, and Custom Policies | AWS and Azure | Draft (F02, F04) |
| Device Bootstrap Configuration and Certificate Rotation | AWS and Azure (IAM/Profiles) | Draft (F05) |
| MQTT Messaging, Retained Messages, and MQTT 5 Options | AWS | Planned |
| Device State Management (AWS Shadows and Azure Device Twins) | AWS and Azure | Draft (F12) |
| Cloud-to-Device Messaging (Azure Outbound and AWS/Azure Direct Methods) | AWS and Azure | Draft (F07, F11) |
| AWS IoT Rules, Custom Functions, and DataOcean Export | AWS | Draft (F08) |
| Azure Routes, Event Hubs, Consumer Groups, and DataOcean Capture | Azure | Draft (F09, F10) |
| Event and Message Harvesting | AWS and Azure | Draft (F15) |
| Event Replay Scheduling and Execution | AWS | Planned |
| Firmware Management and OTA Update Jobs | AWS | Draft (F06) |
| Device Telemetry Ingest and Last-Known-State (LKS) | AWS | Draft (F13) |
| Device Logs Retrieval | AWS | Planned |
| Platform Event Integrations (Profile Deletion, License, Shipment) | AWS and Azure | Partly Draft (F17) |
| Certificate Expiry Notifications (Certificate Due Manager) | AWS and Azure | Draft (F16) |
| Disaster Recovery and Regional Failover | AWS (Azure: endpoints only) | Draft (F18) |
| Provisioning Orchestration and Rollback Compensation | AWS and Azure | Draft (F19) |
| System Event and Error Notifications | AWS | Draft (F14) |
| Legacy TCP/UDP Compatibility APIs | AWS / Legacy | Planned |
| AEMP / Trimble Harvester Telematics Integrations | | Planned |
| IAM Devices BLU Record Lifecycle (CRUD, Block/Unblock, Search, DMA) | AWS | Draft (F23) |
| IAM Device Account Ownership Transfer | AWS | Draft (F24) |

## Related Knowledge Base Documents

- [Trimble IoT Knowledge Base Index](./README.md)
- [Document Template and Content Standards](./standards/template-and-standards.md)
- [IoT System Overview](./foundation/system-overview.md)
