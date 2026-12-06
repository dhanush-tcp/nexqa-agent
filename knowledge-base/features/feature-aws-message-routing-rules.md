---
id: feature-aws-message-routing-rules
title: Trimble IoT AWS Message Routing Rules (F08)
category: feature
domain: messaging
services:
  - IoT Control Plane API
  - Rollback Handler
  - Failure Message Handler
  - S3 Event Trigger
  - Disaster Resource Manager
  - Events Stream Trigger
  - Custom Lambda Action Processor
status: draft
last_updated: 2026-12-05
tags:
  - aws
  - rules
  - message-routing
  - telemetry
  - dataocean
  - file-service
  - custom-function
  - firehose
  - rollback
  - disaster-recovery
---

# Trimble IoT AWS Message Routing Rules (F08)

## AWS Message Routing Rules Overview and Scope

An AWS Message Routing Rule tells AWS IoT Core which device messages to pick up from a Device Group's topic namespace and where to send them. Each rule belongs to exactly one Device Group. The platform generates the rule's SQL-style selection: it subscribes to the group's topic namespace (the group identifier followed by the rule's topic suffix) and enriches each message with the publishing client ID, receive epoch time, receive UTC timestamp, topic, and trace ID. The original payload is passed through either as-is or Base64-encoded.

Every rule forwards matched messages to a set of actions:

- **Default actions** that the platform always adds: storage in the regional events store (so messages become harvestable events), plus delivery to the group's consumers through a per-rule queue or a per-rule MQTT republish topic, depending on the group's delivery endpoint.
- **Optional actions** that the caller requests: buffered archival to DataOcean or to File Service, and a Custom Function (a customer parser) whose response is added to the routed message.

- **Cloud scope:** AWS only. Azure provides the equivalent capability through Azure IoT Hub Routes, a separate feature with its own rules. Routes are mentioned in this document only for contrast.
- **Regions:** Rules are created in the parent group's region. A rule request for a group in an unsupported region is rejected.
- **Exclusions:** Legacy TCP/UDP rules (the legacy compatibility API), Custom Function registration (the Custom Functions feature), and telemetry validation and Last-Known-State processing are covered elsewhere.

For the platform-wide asynchronous model, see [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).

## AWS Message Routing Rules Actors and Dependencies

| Actor / Service / Feature | Role in AWS Message Routing Rules | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Consuming application | Creates, updates, deletes, and lists rules. Consumes routed messages. | Not applicable. |
| IoT Control Plane API | Validates requests and orchestrates the per-rule queue, archival stream, AWS IoT rule, Custom Function permission, rule record, and group relation. | No rule CRUD. |
| AWS IoT Core | Evaluates rule selections on device publishes and runs the actions. | No routing. Devices may still connect. |
| [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md) | Parent group. Its delivery endpoint (SQS or Topics) decides the default delivery action. Its region decides where the rule lives. | A missing group rejects create. A missing relation rejects get, update, and delete. |
| [Resource Authorization (F03)](./feature-resource-authorization.md) | Checks group permissions on every operation. | Requests are denied with 403. |
| [Device Connectivity and MQTT Access (F04)](./feature-device-connectivity-mqtt-access.md) | Devices must be allowed to publish on the group topic. Applications must be allowed to subscribe to the republish topics. | No messages reach the rule, or consumers can't read the routed output. |
| Rollback Handler | Runs compensation when a create, update, or delete fails partway through. | Leftover cloud resources or records. |
| Failure Message Handler | Retries failed rule-action deliveries taken from the platform error queues. | Failed deliveries are lost or stay in the queue. |
| S3 Event Trigger | Forwards archived batches to DataOcean or File Service. | Archives stay in interim storage and never reach the customer folder. |
| Disaster Resource Manager | Replicates rule create, update, and delete to the paired DR region. | The DR region lacks rules after failover. |
| Events Stream Trigger | Adds retention (TTL) and metrics to events written by the default storage action. | Events have no TTL and metrics are missing. |
| Custom Functions feature and Custom Lambda Action Processor | Provide the parser function that a rule can call. | Rules that reference the function are rejected until the function reaches SUCCESS. |
| DataOcean and File Service | Archival destinations. The folder or directory is verified during the create or update request. | The request fails, either with a validation error or a server error (see business rules). |
| TID | Supplies the platform token used to verify DataOcean and File Service folders and to upload archives. | Folder checks and archive forwarding fail. |

## AWS Message Routing Rules Functional Capabilities

- **Create a rule for a Device Group** (synchronous, AWS). The response includes the generated rule SQL and, for SQS-delivery groups, the per-rule queue URL.
- **Update a rule** (synchronous, AWS). Full replacement of the description, topic suffix, Base64 flag, disabled flag, SQS-delivery flag, and optional actions. The rule name can't be changed.
- **Delete a rule** (synchronous, AWS). Removes the rule, its per-rule queue, its archival stream, its Custom Function permission, its record, and its relation.
- **Get a rule** (synchronous, AWS). Returns the rule with its regenerated SQL.
- **List rules** (synchronous, AWS). Lists by group, or lists all rules owned by the calling application when no group is given. Pagination uses a bookmark, with a page size of 1–100 (default 100).
- **Route device messages** (asynchronous, AWS). AWS IoT Core evaluates the rule for every matching publish.
- **Archive to DataOcean or File Service** (asynchronous, AWS). Messages are buffered into batches, then the S3 Event Trigger forwards each batch.
- **Recover failed action deliveries** (asynchronous, AWS). The Failure Message Handler retries them.

## AWS Message Routing Rules Business Rules, Limits, and State Transitions

### AWS Message Routing Rules Create and Update Validations

| Rule | Verified Behaviour |
| --- | --- |
| Group identifier | Required and must be a valid GUID. The group must exist and be in a supported region. |
| Rule name | Required on create. 1–30 characters, letters, digits, and underscore only. Unique within the group; a duplicate returns a conflict. Immutable after create. |
| Topic suffix | Required on create and update. Allowed characters are letters, digits, hyphen, underscore, and slash. The suffix may be just `#` or `+`. A `+` must occupy a whole level, and `#` is allowed only as the final level. No leading or trailing slash, no empty level, and at most 6 slashes. |
| Topic overlap | A suffix is rejected with a conflict if it matches, or is matched by, another rule's suffix in the same group, including wildcard overlaps. For example, an existing `sensors/+` blocks `sensors/temp`, and `#` blocks everything. On update, the rule's own suffix is excluded from the check. |
| Rules per group | Default 5 (platform documentation lists this limit as not adjustable). In code, a group-level override can replace the default `[Requires Clarification: whether per-group rule-limit overrides are used in production despite the documented fixed limit]`. Creating a rule at the limit fails with a limit-exceeded error. The limit isn't re-checked on update. |
| Number of actions | At most 8 requested actions. The error message says "Max of 10 actions" `[Requires Clarification: intended maximum, 8 enforced vs 10 in message]`. |
| Storage actions | At most one DataOcean action **or** one File Service action, never both. A violation returns "Multiple actions not allowed". |
| Storage buffering | Buffer interval of 60–900 seconds for either storage action. The buffer size is set by the platform. |
| File Service action | Space and parent folder IDs are required and must be GUIDs. The folder is checked live: not found returns a validation error, unauthorized or forbidden returns an authorization error, and any other failure returns a server error. |
| DataOcean action | Prerequisite (platform documentation): the caller creates the DataOcean directory and grants the IoT platform application write access to it. The directory is checked live. Any lookup failure returns a **server error (500)**, not a validation error. Archived files are written into hourly folders (year/month/day/hour) under the directory. |
| Custom Function action | At most one per rule. The function ID must be a GUID. The function must exist, belong to the **same group**, and have status SUCCESS; otherwise the request fails with "not found" or "invalid status". |
| SQS delivery flag | Topics-delivery group: requesting SQS delivery is rejected ("SQS delivery cannot be enabled for groups having Topics as DeliveryEndpoint"). SQS-delivery group: defaults to on unless explicitly set to false. |

### AWS Message Routing Rules DataOcean Deprecation Flag Rules

A feature flag marks DataOcean as deprecated. The same checks apply to Azure Routes.

| Deprecation Flag | Stored Storage Action → Requested Storage Action | Create | Update |
| --- | --- | --- | --- |
| Off | Any → DataOcean | Allowed | Allowed, unless the rule currently has File Service only |
| Off | File Service → DataOcean | Not applicable | **Rejected** ("Switching from File Storage to DataOcean is not supported") |
| Off | DataOcean → File Service | Not applicable | Allowed |
| On | Any → DataOcean | **Rejected** ("DataOcean is deprecated…") | **Rejected** |
| On | DataOcean → File Service | Not applicable | Allowed |

### AWS Message Routing Rules Default Actions by Group Delivery Endpoint

| Group Delivery Endpoint | Default Actions Always Added |
| --- | --- |
| SQS (SQS delivery on) | Events store write, plus a dedicated per-rule queue that is created with the rule. |
| SQS (SQS delivery explicitly off) | Events store write only. |
| Topics | Events store write, plus an MQTT republish (QoS 1) to a per-rule telemetry topic built from the group ID and the lower-cased rule name. |

### AWS Message Routing Rules Delete Preconditions and Lifecycle

- **Deletion cooldown after create:** A delete is rejected ("Rule cannot be deleted. Try again after N seconds") until a configured interval has passed since creation. The default configuration is 120 seconds `[Requires Clarification: per-environment cooldown value]`.
- **Same-name re-create after delete:** When the new rule needs a per-rule queue and AWS still reserves the deleted queue name, the create fails with HTTP 400: "You must wait 60 seconds after deleting a rule before you can create another with the same name".
- **Rule states:** A rule is either active or disabled (the disabled flag). Rules have no asynchronous provisioning status, so a successful create or update response means the AWS rule exists.

## AWS Message Routing Rules End-to-End Workflows

### AWS Message Routing Rules Create Workflow

1. The application asks to create a rule with a group ID, name, topic suffix, and optional actions.
2. The IoT Control Plane API checks Update permission on the group ([F03](./feature-resource-authorization.md)), then runs field validations, the group and region checks, the rule limit, name uniqueness, topic overlap, storage-folder verification, SQS-flag resolution, and the Custom Function check.
3. The API adds the default actions (see the table above) and an error action that sends failed deliveries to the platform error queue. Base64-encoded rules use a separate error queue.
4. The orchestrated steps run in order, and each records its compensation: create the per-rule queue (if SQS delivery is on), create the archival stream (if a storage action was requested), create the AWS IoT rule, grant the Custom Function invoke permission (if requested), save the rule record, and save the rule-to-group relation.
5. The caller receives **201** with the rule, the generated SQL, and the queue URL when there is one. Everything that follows happens asynchronously.
6. The Disaster Resource Manager reacts to the new record and replicates the rule to the paired region in replication mode.
7. **On failure** at any step, the API returns an error and queues the recorded compensations for the Rollback Handler, which undoes them in reverse order. The Custom Function permission step has **no effective compensation**, so a granted permission can remain. See [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).

### AWS Message Routing Rules Message Routing Runtime Workflow

1. A device publishes to a topic in the group's namespace ([F04](./feature-device-connectivity-mqtt-access.md)).
2. AWS IoT Core runs each matching active rule. When a Custom Function is attached, the function is called inside the selection and its response is added as an extra field.
3. The events-store action writes the enriched record. The Events Stream Trigger then adds a TTL and metrics, and the record can be harvested through Event Harvesting (F15). How rule-written events feed telemetry validation and Last-Known-State (F13) is covered in [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md). `[Requires Clarification: which rule action feeds the telemetry ingest queue; the control plane does not add one during rule creation]`
4. The delivery action places the message on the per-rule queue (SQS groups) or republishes it to the per-rule telemetry topic (Topics groups).
5. For storage actions, the archival stream buffers messages for the configured interval and writes a batch to interim storage. The S3 Event Trigger then looks up the rule and its group, unzips the batch if it is compressed, and uploads it. **File Service takes precedence** and the file goes into the configured space and folder. Otherwise the file goes to the DataOcean directory. **When DataOcean is deprecated, forwarding for existing DataOcean rules fails.**

### AWS Message Routing Rules Update and Delete Workflows

1. **Update:** After an Update permission check, the API re-validates the request and recomputes the default actions. The orchestrated steps then run as needed: create or delete the per-rule queue when the SQS flag changes; create, update (when the buffer interval changes), or delete the archival stream; replace the AWS rule; swap the Custom Function permission; and save the record. The caller receives **200**. On failure, the Rollback Handler restores the previous configuration.
2. **Delete:** After a Delete permission check and the cooldown check, the API deletes the per-rule queue, the archival stream, the AWS rule, the Custom Function permission, the record, and the relation. The caller receives **204**. On failure, compensation re-creates the removed parts.
3. **AWS vs Azure:** Azure Routes use their own route API, Event Hubs, and capture-to-blob forwarding by the Azure Storage Processor. Azure has no per-rule SQS queue and no Custom Function.

### AWS Message Routing Rules Failed Action Recovery Workflow

1. When a rule action fails to deliver, AWS IoT Core sends the failure to the platform error queue (or the encoded error queue for Base64 rules).
2. The Failure Message Handler rebuilds the message envelope and, for each failed action, retries the delivery: an SQS failure is re-sent to the original queue, an events-store failure is re-written, an archival-stream failure is re-put to the stream, and a function failure is re-invoked.
3. After processing, the error-queue message is deleted.
4. The receive timestamp on a retried record is the time the error queue **first received** the failure, not the device's original publish time.
5. Retries cover only those four action types. `[Requires Clarification: outcome for failed MQTT republish actions, which are not a handled failure type]`

## AWS Message Routing Rules Failure Handling, Rollback, and Disaster Recovery Behaviour

- **Synchronous failures:** Validation errors return 400, duplicates and topic overlaps return a conflict, the limit check returns a limit-exceeded error, authorization failures return 403, and DataOcean lookup failures return 500.
- **Rollback:** Create, update, and delete use orchestrated compensation run by the Rollback Handler. If a compensation step fails, the remaining steps go to the rollback dead-letter queue. Compensation is skipped in replication mode.
- **Action failures:** Failed deliveries go through the error queues to the Failure Message Handler. `[Requires Clarification: error-queue redrive count and dead-letter handling when a retry itself fails]`
- **Archive forwarding failures:** If the S3 Event Trigger can't find the rule, its group, or a storage action, or if DataOcean is deprecated, the batch isn't delivered. `[Requires Clarification: retry and dead-letter behaviour for failed archive forwarding]`
- **DR blocking:** In Core DR mode, rule create, update, and delete return **403** ("Not allowed to perform this action in disaster mode"). In message-flow DR mode, they are blocked only when the resource's region is impacted. Get and list always work. See [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md).
- **DR replication:** The Disaster Resource Manager replicates rule create, update, and delete to the paired region. Failed replications go to a FIFO retry queue.

## AWS Message Routing Rules Runtime and Environment Behaviour

- **Completion model:** CRUD completes synchronously. Routing, archival forwarding, failure recovery, and DR replication complete asynchronously.
- **Delivery channels:** A per-rule SQS queue (credentials come from the group Access Keys capability, with 1-hour temporary credentials), a per-rule MQTT republish topic (QoS 1), the events store, and batched archives in DataOcean or File Service.
- **Delivery semantics:** At-least-once delivery. Duplicates are possible when the Failure Message Handler re-delivers. Ordering isn't guaranteed.
- **Archive latency:** Determined by the buffer interval (60–900 seconds) and the platform buffer size, plus forwarding time. `[Requires Clarification: end-to-end archive latency SLO]`
- **Feature-flag behaviour:** The DataOcean deprecation flag changes create and update validation and stops forwarding for existing DataOcean rules. `[Requires Clarification: per-environment deprecation flag state]`
- **Configurable values:** The deletion cooldown, the per-group rule-limit override, and the archival buffer size `[Requires Clarification: production values]`.

## AWS Message Routing Rules QA Considerations

### AWS Message Routing Rules Positive Scenarios

- Create a rule on an SQS group and on a Topics group. Verify the events-store record, the per-rule queue message or republish-topic message, and the generated SQL.
- Create a rule with a File Service action. Publish messages, wait past the buffer interval, and verify a batch file appears in the target folder.
- Attach a Custom Function in SUCCESS state that belongs to the same group. Verify the parsed field is present in the routed output.
- Update a rule to turn SQS delivery off, then on again. Verify the queue is deleted and re-created.

### AWS Message Routing Rules Negative Scenarios

- Rule names with a hyphen, with 31 characters, or duplicated in the same group. Topic suffixes with a leading or trailing slash, `//`, 7 slashes, or `#` in the middle.
- An overlapping wildcard suffix (`a/+` when `a/b` already exists), and the reverse.
- Both DataOcean and File Service actions, two Custom Functions, or more than 8 actions.
- Requesting SQS delivery on a Topics group. A Custom Function from another group, in PENDING state, or in FAILURE state.
- A File Service folder that doesn't exist (expect a validation error) versus a DataOcean directory that doesn't exist (expect 500).
- With deprecation on, a DataOcean action on create or update. With deprecation off, an update from File Service to DataOcean.

### AWS Message Routing Rules Boundary Scenarios

- The 5th and 6th rule in a group, and a group with a custom rule limit.
- Buffer intervals of 59, 60, 900, and 901 seconds.
- Deleting at the cooldown boundary (119, 120, and 121 seconds after create).
- Re-creating a same-name SQS rule within 60 seconds of deleting it.

### AWS Message Routing Rules Integration and Asynchronous Scenarios

- Force a step failure during create. Verify the Rollback Handler removes the queue, stream, and rule, and check for a leftover Custom Function permission.
- Make an action target unavailable. Verify the failure reaches the error queue and is retried, and check the retried record's receive timestamp.
- Turn the deprecation flag on while DataOcean rules exist. Verify that archive forwarding stops.
- Verify the rule is replicated to the DR region and that a replicated delete within the cooldown window is handled.

### AWS Message Routing Rules Regression Hotspots

- The actions-limit message doesn't match enforcement (8 vs 10).
- Topic-overlap matching with mixed `+` and `#`.
- The deprecation-flag matrix on update.
- The Custom Function permission isn't rolled back.
- Archive forwarding gives File Service precedence over DataOcean.

## AWS Message Routing Rules Items Requiring Clarification

- [Requires Clarification: intended maximum number of actions per rule; 8 is enforced but the error message says 10]
- [Requires Clarification: production deletion-cooldown value per environment (default configuration is 120 seconds)]
- [Requires Clarification: which rule action feeds the telemetry ingest queue for Last-Known-State; not added by control-plane rule creation]
- [Requires Clarification: outcome for failed MQTT republish actions, which the Failure Message Handler does not handle]
- [Requires Clarification: error-queue redrive count and dead-letter handling when a Failure Message Handler retry fails]
- [Requires Clarification: retry and dead-letter behaviour for failed S3 Event Trigger archive forwarding]
- [Requires Clarification: end-to-end archive latency SLO]
- [Requires Clarification: per-environment state of the DataOcean deprecation flag]
- [Requires Clarification: production values for the per-group rule-limit override and the archival buffer size]
- [Requires Clarification: whether caller-supplied raw SQS, republish, archival-stream, or events-store actions in the request are a supported public contract; the request model accepts them and passes them through]

## Related Knowledge Base Documents

- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md)
- [Resource Authorization and IAM Migration (F03)](./feature-resource-authorization.md)
- [Device Connectivity and MQTT Access Control (F04)](./feature-device-connectivity-mqtt-access.md)
- [Firmware Management and OTA Updates (F06)](./feature-firmware-ota-updates.md)
- [Cloud-to-Device Messaging (F07)](./feature-cloud-to-device-messaging.md)
