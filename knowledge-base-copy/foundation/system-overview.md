---
id: foundation-system-overview
title: Trimble IoT Platform System Overview
category: foundation
domain: iot
services:
  - IoT Control Plane API
  - Bootstrap Configuration API
  - Bootstrap Certificate API
  - Rollback Handler
  - Events Listener
  - IoT Background Services
status: foundational
last_updated: 2026-12-08
tags:
  - architecture
  - overview
  - multi-cloud
  - aws
  - azure
  - boundaries
---

# Trimble IoT Platform System Overview

## Architecture Diagram

The AWS API and MQTT deployment topology is documented with the full v7 diagram image and a text inventory of every labeled zone and component:

- [IoT 2.1 API and AWS MQTT Architecture Diagram](./architecture-diagram.md)

## Platform Purpose and Role

The **Trimble IoT Platform** provides secure, bidirectional communication and device management between field hardware/sensors and Trimble cloud applications across both **Amazon Web Services (AWS)** and **Microsoft Azure**.

The platform is split into two major operational halves:

1. **IoT Control Plane:** Exposes synchronous REST APIs (`iot/v2.1/*`) and device bootstrap APIs for provisioning devices and device groups, managing certificates and policies, sending commands and MQTT messages, configuring telemetry routing rules and routes, reading device state and harvested events, and managing OTA firmware and replay jobs. It also includes in-boundary workers for orchestration rollback compensation and platform profile-deletion cleanup.
2. **IoT Background Services:** Consists of independently deployed event-driven processors (AWS Lambdas, container workers, Azure Functions, and Python Lambdas) that handle MQTT custom authorization, asynchronous provisioning, telemetry validation and last-known-state computation, system-topic routing, certificate expiry notifications, event metrics, replay scheduling and execution, disaster-recovery replication, Azure event/feedback ingestion, DataOcean file forwarding, and platform license/shipment event handling.

Primary users of the platform are:

- **Internal Trimble product teams and backend applications:** Manage IoT resources via REST APIs and consume device telemetry, lifecycle, shadow, and error streams.
- **Field devices and embedded hardware:** Connect over MQTT (or legacy TCP/UDP) using X.509 certificates or token-based custom authorization, exchange messages and state, rotate bootstrap certificates, and receive OTA firmware updates.

## Multi-Cloud Model and Supported Regions

Trimble IoT operates a region-driven multi-cloud model. Cloud provider selection is determined by the **cloud region** assigned to a Device Group:

| Cloud Provider | Supported Regions | Underlying IoT Platform |
| --- | --- | --- |
| AWS | `aws-us`, `aws-eu`, `aws-ap` (plus legacy prefixes `us-*`, `eu-*`, `ap-*` on selected legacy/group paths) | AWS IoT Core and AWS managed messaging/storage services |
| Azure | `azure-us` | Azure IoT Hub, Azure Event Hubs, Azure Blob Storage, and Azure Cosmos DB |

Key multi-cloud functional rules:

- **Device Group defines cloud placement:** A Device Group's region fixes whether its resources run on AWS or Azure. Devices inherit their cloud provider context from their associated Device Group.
- **Feature parity is NOT identical across clouds:**
  - **AWS-specific capabilities:** Classic and named Device Shadows, AWS IoT Rules, Custom Functions (customer Lambda parsers), Firmware and OTA Update Jobs, MQTT retained messages, Event Replay, Device Telemetry Last-Known-State (LKS), and per-group SQS or MQTT topic delivery.
  - **Azure-specific capabilities:** Device Twins, Azure IoT Hub Routes, Azure Event Hubs and Event Hub Consumer Groups, queued Cloud-to-Device outbound messages with delivery feedback, and Azure admin onboarding requests.
  - **Shared capabilities with provider-specific semantics:** Device and Device Group lifecycle, bidirectional messaging, Direct Methods (synchronous device response on Azure versus synchronous delivery confirmation on AWS), event/message harvesting, access credentials, and DataOcean archiving.

## Supported Device Communication Protocols

| Protocol | Scope | Functional Purpose |
| --- | --- | --- |
| **MQTT 3.1.1 and MQTT 5.0 over TLS** | Primary modern protocol (AWS and Azure) | Encrypted publish/subscribe telemetry, cloud-to-device commands, shadows/twins, and OTA streams. |
| **TCP and UDP** | Legacy compatibility | Supported via dedicated `/legacy/*` control-plane paths for older field hardware. |

## Platform Ownership Boundaries

Understanding what Trimble IoT owns versus what external Trimble platform services own is essential for impact analysis and failure triage:

| Capability | Owner | Boundary Rule |
| --- | --- | --- |
| Device Groups, IoT device activation, cloud policies, and routing | Trimble IoT | IoT provisions cloud-specific resources after identity and authorization checks pass. |
| Device bootstrap configuration and certificate rotation | Trimble IoT (with IAM/Profiles) | Devices rotate operational X.509 certificates using stored public keys and rotation-window limits. |
| MQTT/TCP/UDP connectivity, shadows/twins, OTA jobs, and telemetry LKS | Trimble IoT | Managed over AWS IoT Core or Azure IoT Hub depending on group region. |
| User, application, and device OAuth/OIDC token issuance | Trimble Identity (TID) | IoT consumes TID tokens and JWKS; IoT does not authenticate users or issue OAuth tokens. |
| Authoritative device registration, accounts, and RBAC | Trimble IAM (legacy: Profiles/Authz) | A device must exist in IAM (or legacy Profiles) before IoT activation. IAM is the successor to Profiles. |
| Binary firmware and archived file storage | DataOcean (legacy) / File Service (successor) | Firmware files must be uploaded and digitally signed externally before registering a firmware URL in IoT. |
| Platform event transport for profile, license, and shipment events | Trimble Event Service | IoT consumes platform events; domain event definitions are owned by the publishing services. |
| Downstream business processing of routed telemetry | Integrating Product Application | IoT routes and delivers messages to configured endpoints; downstream storage and domain logic belong to consumers. |
| AEMP / Trimble Harvester OEM telematics integrations | Trimble IoT portfolio | Documented in platform documentation for OEM AEMP 1.2/2.0/CAT fleet feeds (`[Requires Clarification: operational boundary and integration with core IoT services]`). |

*Note:* The Enrollment verification subsystem is explicitly excluded from the current IoT Control Plane scope.

## Core Functional Capability Areas

| Capability Area | Summary |
| --- | --- |
| **Device and Group Management** | Lifecycle management of Device Groups, Devices (including feature-flagged Multi-Group device support), group delivery topology, open policies, and per-device custom MQTT policies. |
| **Bootstrap and Certificate Lifecycle** | Storing device bootstrap public keys and connection context, rotating operational X.509 certificates with lock thresholds, and tracking certificate expiry notifications. |
| **Messaging and Commands** | Publishing MQTT JSON/text messages, reading retained messages, queuing Azure outbound messages, and invoking synchronous Direct Methods on Azure and AWS. |
| **Device State Management** | Reading, updating, deleting, and listing AWS classic/named Shadows, managing Azure Device Twins, and reading validated device Last-Known-State (LKS) telemetry documents. |
| **Telemetry Routing and Extensibility** | Creating AWS IoT Rules (DynamoDB, SQS, MQTT republish, DataOcean/Firehose, custom Lambda parsers) and Azure IoT Hub Routes (Event Hubs, consumer groups, DataOcean capture). |
| **Event Harvesting, Logs, and Replay** | Querying retained device events/messages by client, topic, and time window; querying device logs; and scheduling/executing historical MQTT event replay jobs. |
| **Firmware and OTA Updates** | Registering signed firmware from DataOcean/File Service, asynchronous firmware preparation, creating AWS OTA update jobs for devices or groups, and tracking/canceling per-device executions. |
| **Resilience and Operations** | Multi-step orchestration with asynchronous rollback compensation, cross-region disaster-recovery replication, DR request filtering, and legacy TCP/UDP compatibility. |

## High-Level QA Considerations

- **Always verify cloud scope first:** Requirements affecting devices, groups, direct methods, routing, state, or credentials may behave differently on AWS versus Azure, or apply to only one cloud.
- **Account for cross-half impact:** Control-plane API writes frequently trigger asynchronous background processors via DynamoDB Streams, SQS queues, or AWS IoT Rules. Testing an API response alone does not confirm end-to-end completion.
- **Check IAM versus legacy Profiles behavior:** Because the platform is migrating from Profiles/Authz to IAM, changes to authorization, device activation, or bootstrap must be checked against both IAM-origin and Profiles-origin resources.
- **Check Multi-Group mode impact:** When Multi-Group support is enabled, a single device can belong to multiple groups, affecting authorization, deletion (partial group dissociation versus full deletion), shadow context, custom-authorizer policy union, error routing, and certificate expiry notifications.
- **External infrastructure boundary:** Production VPC networking, API Gateway path rewriting, IAM roles, SQS redrive policies, DynamoDB Stream event-source mappings, and CloudWatch alarms are managed in external infrastructure repositories (`[Requires Clarification: exact production gateway, IAM, stream, and redrive configurations]`).

## Items Requiring Clarification

- `[Requires Clarification]` Relationship and operational boundary between the AEMP / Trimble Harvester platform service and the core IoT control-plane and background-services repositories.
- `[Requires Clarification]` Whether the API Gateway enforces external path rewriting (for example, mapping `/cloud/iot/2.1` to `iot/v2.1`) and request authentication before traffic reaches the IoT Control Plane API.
- `[Requires Clarification]` Production rollout status of Multi-Group device support and the exact maximum number of groups allowed per device.
- `[Requires Clarification]` Status and target timeline of migrating OTA firmware storage and event archiving from legacy DataOcean to File Service.

## Related Knowledge Base Documents

- [IoT 2.1 API and AWS MQTT Architecture Diagram](./architecture-diagram.md)
- [IoT Services and Components Catalog](./services-and-components.md)
- [IoT API Surface Overview](./api-surface-overview.md)
- [IoT Data Model and Persistence](./data-model-and-persistence.md)
- [IoT Authentication and Authorization](./authentication-and-authorization.md)
- [IoT Events and Asynchronous Workflows](./events-and-async-workflows.md)
- [IoT Platform Dependencies](./platform-dependencies.md)
- [IoT Disaster Recovery and Quotas](./disaster-recovery-and-quotas.md)
- [IoT Domain Glossary](./glossary.md)
