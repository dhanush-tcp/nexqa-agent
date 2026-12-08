---
id: foundation-architecture-diagram
title: Trimble IoT 2.1 API and AWS MQTT Architecture Diagram
category: foundation
domain: iot
services:
  - IoT Control Plane API
  - Bootstrap Configuration API
  - Bootstrap Certificate API
  - Events Listener
  - Rollback Handler
  - Replay Event Scheduler
  - Replay Event Processor
  - Disaster Resource Manager
  - System Topic Message Processor
  - Events Stream Trigger
  - Failure Message Handler
  - Error Handler
  - OTA Firmware Processor
  - Custom Lambda Action Processor
  - Certificate Due Manager
  - Custom Authorizer
status: foundational
last_updated: 2026-12-08
tags:
  - architecture
  - diagram
  - aws
  - mqtt
  - control-plane
  - disaster-recovery
  - bootstrap
  - ota
---

# Trimble IoT 2.1 API and AWS MQTT Architecture Diagram

## Purpose and Scope

This document is the knowledge-base companion to the platform architecture diagram **IoT 2.1 - API & AWS MQTT - Architecture - v7**.

- **What it covers:** AWS control-plane API ingress, stage VPC/ECS layout shown on the diagram, AWS IoT Core MQTT rules and queues, DynamoDB-backed core/events stores, bootstrap, OTA firmware, custom functions, certificate expiry, rollback, replay, and disaster-recovery (DR) paths.
- **What it does not replace:** Functional behavior, validations, and QA rules remain in the other foundation and feature documents. This page inventories what the diagram shows so NexQA can retrieve architecture structure without relying on the image alone.
- **Cloud scope on this diagram:** AWS MQTT / API topology. Azure control-plane and Azure background pipelines are not drawn here.

## Architecture Diagram Image

![IoT 2.1 API and AWS MQTT Architecture v7](./assets/iot-architecture-aws-mqtt-v7.png)

**Source file name:** `IoT2.1-API&AWSMQTT-Architecture-v7.png`  
**Canonical KB asset path:** `foundation/assets/iot-architecture-aws-mqtt-v7.png`  
**Update rule:** When the diagram is revised, overwrite the same asset filename and update this document’s inventory if zones, labels, or flows change. Bump `last_updated`.

## Diagram Legend and Layout Zones

| Zone (as drawn) | Location on diagram | What it shows |
| --- | --- | --- |
| **Devices / Users / Customer App** | Top edge | Field devices and customer applications entering the platform. |
| **PUBLIC SUBNET / PRIVATE SUBNET** | Top and VPC sections | Public edge versus private application placement. |
| **API CLOUD / API Gateway / ALB / ECS** | Left and right mirrored stacks | HTTPS control-plane and bootstrap services behind API Gateway and ALB. |
| **Primary multi-region AWS Cloud** | Center-left lower band | Primary regions (diagram labels: Oregon / Mumbai / Ireland) with error/retry queues. |
| **Paired / DR multi-region AWS Cloud** | Center-right lower band | Pair regions (diagram labels: N. Virginia / Singapore / Frankfurt) plus dedicated N. Virginia DR callouts. |
| **AWS IoT Core and Rules** | Center | MQTT broker, system-topic rules, customer rules, custom domain. |
| **DynamoDB and streams** | Center | `iot-core`, `iot-events`, streams, and stream processors. |
| **SQS fan-out queues** | Center-bottom | Events, shadow, connection/subscription, error, firmware, rollback, replay queues. |
| **Bootstrap / Auth** | Lower left and private subnet | Bootstrap Auth, Bootstrap Config, Bootstrap Configuration DynamoDB, mTLS. |
| **OTA / Custom Functions / Cert due** | Bottom band | Firmware upload, OTA bucket, custom function manager/jobs, certificate due/notification. |
| **AWS Backup** | Bottom | DynamoDB backup note across regions. |

## Actors and External Entry Points Shown on the Diagram

| Actor / entry | Diagram text / path | Role |
| --- | --- | --- |
| **Devices** | Device icons into public subnet / IoT | Connect for MQTT and related device flows. |
| **Users** | User icon into API CLOUD | Call control-plane HTTP APIs. |
| **Customer App** | Consumes messages from SQS; obtains temporary Access & Secret Key via API call | Application-side SQS consumption using temporary credentials from the API. |
| **Queue access API call** | Diagram label: `/iotapi/getqueueaccess` | Temporary credential retrieval for SQS access. `[Requires Clarification: whether this historical path maps 1:1 to current `/iot/v2.1/access_keys/{groupId}` / related access-key APIs]` |
| **Internet** | Bottom-right Internet icon | External connectivity for S3/firmware and related egress paths. |

## Edge, DNS, and Disaster Recovery Callouts

| Item | Diagram statement | Functional meaning |
| --- | --- | --- |
| **DR Resource Manager** | “Create the Resources in DR Region” (red path) | Disaster Resource Manager provisions or replicates resources into the DR region. |
| **Customer DR SQS switch** | “During DR customer to switch their application to listen DR SQS queue.” | During DR, consuming applications must point at the DR SQS queues. |
| **Route 53 / API Gateway DR cutover** | “During DR the webapi route53 record will be updated with N.virginia API gateway domain name.” | Control-plane HTTP traffic is steered to the N. Virginia API Gateway domain via Route 53. |
| **IoT Core custom domain DR** | “Will be updated in the record with DR region domain name” near custom domain | MQTT/custom-domain DNS also moves to the DR-region domain during DR. |
| **Primary region set (diagram)** | Oregon / Mumbai / Ireland | Primary regional deployment band shown on the left/center. |
| **Pair / alternate region set (diagram)** | N. Virginia / Singapore / Frankfurt | Alternate/pair regional band; N. Virginia called out for DR API Gateway. |
| **Retry / error path (both regional bands)** | `RetryLambda`, `Error Queue (SQS)`, `DLQ (SQS)` | Failed processing retries via Lambda with error queue and dead-letter queue. |

## Control-Plane VPC and Compute Inventory (Stage Labels on Diagram)

The diagram documents a concrete **stage** VPC example. Treat these names as diagram-stage identifiers, not as production guarantees for every environment.

| Resource (diagram label) | Type | Notes from diagram |
| --- | --- | --- |
| `iotng-stage-vpc` | VPC | CIDR `10.219.112.0/22` |
| `iotng-stage-public-b` | Public subnet | `subnet-0953385229fdc081f`, `10.219.112.0/27` |
| `iotng-stage-public-c` | Public subnet | `subnet-0e04ca34fd3766df3`, `10.219.112.32/27` |
| `iotng-stage-private-b` | Private subnet | `subnet-024cb88f57e14b812`, `10.219.113.0/26` |
| `iotng-stage-private-c` | Private subnet | `subnet-0dd0850ac53316acc`, `10.219.113.64/26` |
| `iotng-stage-natgateway-b` | NAT Gateway | `subnet-0baba732b7806af58`, `10.219.112.224/28` |
| `iotng-stage-natgateway-c` | NAT Gateway | `subnet-09214de489ff778a2`, `10.219.112.240/28` |
| **API Gateway** | Edge HTTP | Ingress into ALB/ECS stack (mirrored on both sides of the diagram). |
| `stg-iot-api-alb` | Application Load Balancer | Fronts ECS services. |
| `stg-iot-api-ecs` (cluster) | ECS cluster | Hosts control-plane related services listed below. |
| **mTLS authentication** | Auth path | Shown into Bootstrap Auth / ALB path. |
| **Availability Zones** | Multi-AZ | Multiple AZ boxes under public/private subnets. |

### ECS / API services named inside the cluster

| Diagram service name | Mapped KB component | Diagram responsibility text |
| --- | --- | --- |
| `nexgen-iotapi` | IoT Control Plane API | Main IoT HTTP API service. |
| `Bootstrap Config` | Bootstrap Configuration API | Bootstrap configuration service in the private subnet. |
| `Bootstrap Auth` | Bootstrap Certificate / auth path | Bootstrap authentication path with mTLS. |
| `Events-Listener` | Events Listener | “Delete the devices which are deleted directly in profiles.” |
| `ReplayService` | Replay Event Processor (and related replay stack) | Replay execution service; paired with Replay queue / Replay DB. |

## Core Data Stores and Streams Shown on the Diagram

| Store / stream (diagram label) | Technology | Diagram responsibilities |
| --- | --- | --- |
| `iot-core` | DynamoDB | Create Things, groups, IoT rules, IoT Jobs, SQS queues; update device status in IoT Core table; source of `iot-core streams`. |
| `iot-core streams` | DynamoDB Streams | Feeds rollback / DR / related stream consumers. |
| `iot-events` | DynamoDB | Insert events; source of `iot-events streams`. |
| `iot-events streams` | DynamoDB Streams | Feeds stream processor that updates TTL. |
| **Stream processor (to Update ttl)** | Stream consumer | Updates TTL on event records. |
| **Replay DB** | Persistence for replay | Used with ReplayService / scheduler (“create schedules”). |
| **Bootstrap Configuration DynamoDB** | DynamoDB | Bootstrap configuration records. |
| `certificatedue` DynamoDB | DynamoDB | Certificate due records. |
| **iot-backup** | AWS Backup | “AWS Backup configured for dynamo db in all the regions.” |

## AWS IoT Core, Rules, Queues, and Custom Domain

| Component (diagram label) | Type | Diagram behavior |
| --- | --- | --- |
| **IoT Core** | AWS IoT Core | Central MQTT broker and rules engine. |
| **custom Domain** | Custom domain | Example shown: `iot-core-us.stage.iot.trimblecloud.com`. |
| **AWS IoT ConnectionEvents Rule** | IoT Rule | Connection system events → connection/subscription messaging path. |
| **AWS IoT SubscriptionEvents Rule** | IoT Rule | Subscription system events. |
| **AWS IoT ShadowEvents Rule** | IoT Rule | Shadow system events. |
| **Customer created rules / All Rules** | IoT Rules | Customer rules; retries for Dynamo or SQS actions. |
| **iot-events message queue** | SQS | Event message delivery queue. |
| **iot shadow message queue** | SQS | Shadow event delivery queue. |
| **iot subscription&connection message queue** | SQS | Combined subscription and connection delivery queue. |
| **iot error queue** | SQS | Error notifications / failed rule-related errors. |
| **Update the Device status in IoT Core Table** | Side effect | Connection/lifecycle path updates device status in `iot-core`. |
| **Get events from events DB and post it to customer topic** | Replay/harvest style path near ReplayService | Reads events store and publishes to customer topic. |

## Rollback, Replay, and Provisioning Failure Paths

| Component (diagram label) | Type | Diagram behavior |
| --- | --- | --- |
| **Rollback handler** | Worker / Lambda | Rolls back failed provisioning of things/groups/rules. |
| **Rollback sqs** | SQS | Queue feeding rollback handler. |
| **Rollback dlq** | SQS DLQ | Dead-letter for rollback failures (`iot-dr-dlq` also appears near DR/rollback area). |
| **Failed/half state provisioned devices** | Failure state callout | Incomplete provisioning triggers rollback path. |
| **Replay queue** | SQS | Work queue for replay. |
| **Replay scheduler / create schedules** | Scheduler | Creates replay schedules (maps to Replay Event Scheduler). |
| **ReplayService** | Worker | Executes replay against Replay DB / events. |
| **Create Things, groups, IoT rules, IoT Jobs, SQS Queues** | Control-plane orchestration outcome | Successful API provisioning creates cloud and queue resources. |

## Bootstrap, Certificate Expiry, OTA, and Custom Functions

| Component (diagram label) | Type | Diagram behavior |
| --- | --- | --- |
| **Bootstrap Auth** | Auth service path | Device/bootstrap authentication (mTLS shown on ingress). |
| **Bootstrap Config** | API service | Bootstrap configuration API in ECS. |
| **Bootstrap Configuration DynamoDB** | Store | Persists bootstrap configuration. |
| **certificates due manager** | Processor | Manages certificate-due lifecycle from streams / due table. |
| **certificate notification manager** | Processor | “push cert expiry notification to lifecycle queue.” |
| **certificatedue DynamoDB** | Store | Due-date records for certificate notifications. |
| **Data Ocean** | External storage | “upload the firmware file to Dataocean.” |
| **Firmware SQS** | SQS | Queue for firmware processing. |
| **firmware file processor** | Processor | Processes firmware after upload (maps to OTA Firmware Processor). |
| **Create a stream for iot job** | OTA side effect | Creates IoT stream used by OTA/job delivery. |
| **OTA Firmware Bucket** | S3 | “upload the firmware file s3 bucket based on region.” |
| **custom function manager** | Processor | Creates custom functions for IoT rules on the customer region. |
| **custom function jobs** | Async jobs | Job path for custom function provisioning. |
| **custom functions (will be added to IoT rules)** | Runtime functions | Provisioned functions attach to customer IoT rules. |

## Logging and Error Handling Shown on the Diagram

| Component (diagram label) | Type | Diagram behavior |
| --- | --- | --- |
| **subscription filter for errors from AWSIoTLogsV2** | CloudWatch Logs subscription | Captures AWS IoT Core error logs. |
| **logs error handler** | Processor | Handles IoT log errors (maps to Error Handler). |
| **iot error queue (SQS)** | SQS | Destination / staging for structured error handling. |
| **Error Queue (SQS) / DLQ (SQS) / RetryLambda** | Regional bands | Generic retry and dead-letter pattern under primary and pair region boxes. |

## Mapping Diagram Labels to Knowledge Base Services

| Diagram label | Knowledge Base service / document |
| --- | --- |
| `nexgen-iotapi` | IoT Control Plane API — [Services and Components](./services-and-components.md) |
| Bootstrap Config / Bootstrap Auth / Bootstrap Configuration DynamoDB | Bootstrap Configuration API, Bootstrap Certificate API — [API Surface Overview](./api-surface-overview.md) |
| Events-Listener | Events Listener |
| Rollback handler / Rollback sqs / Rollback dlq | Rollback Handler |
| ReplayService / Replay queue / Replay DB / scheduler | Replay Event Scheduler, Replay Event Processor |
| DR Resource Manager / Create resources in DR region | Disaster Resource Manager — [Disaster Recovery and Quotas](./disaster-recovery-and-quotas.md) |
| Connection / Subscription / Shadow IoT Rules + fan-out queues | System Topic Message Processor — [Events and Asynchronous Workflows](./events-and-async-workflows.md) |
| Stream processor (TTL) / iot-events streams | Events Stream Trigger |
| logs error handler / AWSIoTLogsV2 subscription | Error Handler |
| iot error queue / rule action failures | Failure Message Handler (and related error paths) |
| firmware file processor / Firmware SQS / OTA bucket / Data Ocean | OTA Firmware Processor — [Firmware OTA feature](../features/feature-firmware-ota-updates.md) |
| custom function manager / jobs | Custom Lambda Action Processor |
| certificates due manager / certificate notification manager | Certificate Due Manager |
| Customer App temp keys / queue access API | Access keys capability — [API Surface Overview](./api-surface-overview.md) |
| IoT Core custom domain / devices MQTT | Device connectivity — [Device Connectivity MQTT Access](../features/feature-device-connectivity-mqtt-access.md) |

## End-to-End Flows Visible on the Diagram

1. **Control-plane HTTPS:** Users → API CLOUD / API Gateway → ALB (`stg-iot-api-alb`) → ECS (`nexgen-iotapi`, Bootstrap Config, Events-Listener, ReplayService) in private subnets of `iotng-stage-vpc`.
2. **Provisioning write path:** API creates Things/groups/rules/jobs/SQS resources and persists in `iot-core`; failures/half-state go to Rollback SQS → Rollback handler → Rollback DLQ.
3. **Device MQTT path:** Devices → IoT Core (custom domain) → system rules (Connection/Subscription/Shadow) and customer rules → SQS fan-out queues and/or DynamoDB `iot-events`.
4. **Event TTL path:** Inserts into `iot-events` → `iot-events streams` → stream processor updates TTL.
5. **Customer consume path:** Customer App obtains temporary access keys via API, then consumes group SQS queues.
6. **Replay path:** Scheduler creates schedules → Replay queue / Replay DB → ReplayService reads events and posts to customer topic.
7. **Certificate expiry path:** Certificate due manager / `certificatedue` table → certificate notification manager → lifecycle queue notification.
8. **OTA path:** Upload firmware to DataOcean → Firmware SQS → firmware file processor → regional OTA S3 bucket / IoT stream for jobs.
9. **Custom function path:** Custom function manager/jobs create region-local functions attached to IoT rules.
10. **DR path:** DR Resource Manager creates resources in DR region; during DR, Route 53 web API record points to N. Virginia API Gateway, IoT domain record switches to DR domain, and customers switch to DR SQS queues.
11. **Profiles cleanup path:** Events-Listener deletes IoT devices when devices are deleted directly in Profiles.
12. **Backup path:** AWS Backup configured for DynamoDB in all regions (`iot-backup`).

## QA Considerations Derived from the Diagram

- **Primary vs DR cutover:** Test both Route 53 API cutover and customer SQS retargeting; HTTP and queue consumers can diverge if only one side is switched.
- **Mirrored regional stacks:** Error Queue, DLQ, and RetryLambda appear under both primary and pair region bands — verify retry/DLQ behavior per region.
- **Async completion:** API success for groups/rules/jobs/firmware/custom functions is not end-to-end until stream/SQS processors finish; include Rollback DLQ checks for half-provisioned state.
- **System vs customer rules:** Connection/Subscription/Shadow rules and customer-created rules share IoT Core but fan out differently — do not treat them as one queue.
- **Stage labels on diagram:** Subnet IDs, ECS/ALB names, and `iot-core-us.stage.iot.trimblecloud.com` are stage examples; environment-specific values need confirmation before production assertions.
- **AWS-only drawing:** Do not infer Azure topology from this image; use Azure feature and foundation docs for Azure paths.

## Items Requiring Clarification

- `[Requires Clarification: exact mapping of diagram path /iotapi/getqueueaccess to current access-keys API paths]`
- `[Requires Clarification: whether every production region uses the same VPC CIDR and dual-AZ subnet layout shown for iotng-stage-vpc]`
- `[Requires Clarification: whether Bootstrap Auth on the diagram is the Python certificate service, an ALB mTLS listener config, Custom Authorizer, or a combination]`
- `[Requires Clarification: full production list of SQS queue name patterns for events, shadow, connection/subscription, error, firmware, rollback, and replay]`
- `[Requires Clarification: AWS Backup retention, vault, and restore runbook details for iot-backup across regions]`

## Related Knowledge Base Documents

- [IoT System Overview](./system-overview.md)
- [IoT Services and Components Catalog](./services-and-components.md)
- [IoT API Surface Overview](./api-surface-overview.md)
- [OpenAPI Control Plane and Bootstrap (2.1-consolidated)](./openapi-iot-control-plane-and-bootstrap-api-v2.1.yaml)
- [IoT Events and Asynchronous Workflows](./events-and-async-workflows.md)
- [IoT Disaster Recovery and Quotas](./disaster-recovery-and-quotas.md)
- [IoT Data Model and Persistence](./data-model-and-persistence.md)
- [IoT Authentication and Authorization](./authentication-and-authorization.md)
- [IoT Platform Dependencies](./platform-dependencies.md)
