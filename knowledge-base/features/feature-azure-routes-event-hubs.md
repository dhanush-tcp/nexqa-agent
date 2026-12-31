---
id: feature-azure-routes-event-hubs
title: Trimble IoT Azure Routes, Event Hubs, and Inbound Persistence (F09)
category: feature
domain: messaging
services:
 - IoT Control Plane API
 - Azure Event Processor
 - Azure Error Event Processor
 - Rollback Handler
 - Disaster Resource Manager
status: draft
last_updated: 2026-12-28
tags:
 - azure
 - routes
 - event-hubs
 - message-routing
 - telemetry
 - cosmos-db
 - dead-letter
 - capture
 - dataocean
 - file-service
 - disaster-recovery
---

# Trimble IoT Azure Routes, Event Hubs, and Inbound Persistence (F09)

## Azure Routes Overview and Scope

An Azure Route tells the group's Azure IoT Hub which inbound device messages to pick up and where to forward them. Each route belongs to exactly one Device Group and lives on that group's IoT Hub as a routing rule plus a dedicated Event Hub endpoint created in the group's Event Hub namespace. A route's query condition can filter on message body content, system properties, or application properties; an inbound message must carry the `$.ct=application/json` (and, where used, `$.ce=utf-8`) system property or Azure IoT Hub will not deliver it to any Event Hub endpoint regardless of the route's condition.

Every route forwards matched messages to its dedicated Event Hub endpoint. A caller can additionally request storage capture on that same Event Hub:

- **No storage action:** messages are delivered only to the route's Event Hub endpoint.
- **DataOcean capture or File Service capture (mutually exclusive):** Azure Event Hubs Capture is turned on for the route's Event Hub so matched messages are periodically written as Avro blobs to Azure Blob Storage. A background forwarder then uploads those blobs into DataOcean or File Service. Capture, blob forwarding, and the archival destination contract are covered in [Telemetry Archival and File Storage Export (F20)](./feature-telemetry-archival-file-storage-export.md); this document covers only the route-level configuration that turns capture on.

Independently of routes, every activated Azure group has two always-on Event Hub pipelines that persist inbound data to Azure Cosmos DB: the inbound telemetry/event pipeline (Azure Event Processor) and the error pipeline (Azure Error Event Processor). Both pipelines are covered in detail in this document because routes, groups, and these processors share the same Event Hub transport and the same Cosmos DB store.

- **Cloud scope:** Azure only. AWS provides the equivalent routing and inbound-persistence capability through AWS IoT Rules, the Regional Event Store, and the Telemetry Processor — a separate feature with its own rules. See [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) for contrast; Azure Routes are this feature's Azure counterpart.
- **Regions:** Routes can only be created for a Device Group whose region is Azure (an Azure-prefixed region, currently `azure-us`). A route request for a non-Azure group's region is rejected.
- **Exclusions:** Device Group activation and the group's own lifecycle/twin/error Event Hub endpoints are covered in [Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md). Consumer Group CRUD (independent readers attached to a route's Event Hub or to a group's lifecycle/twin/error Event Hub) is referenced here only for the delete-guard rule; it is not yet documented as its own feature. Azure outbound cloud-to-device messaging and delivery feedback are a separate feature.

For the platform-wide asynchronous model, see [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).

## Azure Routes Impacted Services and Components

| Actor / Service / Feature | Role in Azure Routes and Inbound Persistence | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Consuming application | Creates, reads, updates, deletes, and lists routes. Consumes telemetry, lifecycle, twin, and error events from Event Hub endpoints. | Not applicable. |
| IoT Control Plane API | Validates route requests and orchestrates the per-route Event Hub, the IoT Hub routing/endpoint configuration, the route record, and the route-to-group relation. | No route CRUD. |
| Azure IoT Hub | Evaluates each active route's query condition on inbound device messages and forwards matches to the configured Event Hub endpoint(s), including the always-on lifecycle, twin, and error endpoints. | No routing. Devices may still connect and publish. |
| Azure Event Hubs | Hosts the per-group namespace, the route's dedicated Event Hub, the platform-wide inbound telemetry hub, and the platform-wide error hub, each with a paired dead-letter hub. | No inbound transport; messages are not delivered to any consumer. |
| [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md) | Parent group. Supplies the Event Hub namespace, the IoT Hub, and the region used for every route operation. | A missing group, or a group whose IoT Hub is not in the "Succeeded" provisioning state, rejects route create, update, and delete. |
| [Resource Authorization and IAM Migration (F03)](./feature-resource-authorization.md) | Checks group-scoped Read/Update/Delete/List permissions on every route operation. | Requests are denied with 403. |
| Azure Event Processor (background service) | Consumes the platform-wide inbound telemetry/event Event Hub and persists each event into Azure Cosmos DB. Has a paired dead-letter consumer. | Inbound telemetry and device events are not persisted; messages accumulate or are dead-lettered. |
| Azure Error Event Processor (background service) | Consumes the platform-wide error Event Hub, forwards each error to the owning group's error delivery endpoint, and persists it into Azure Cosmos DB. Has a paired dead-letter consumer. | Errors are not forwarded to consumers and are not persisted. |
| Rollback Handler | Runs compensation when a route create, update, or delete fails partway through. | Leftover Event Hub or IoT Hub routing configuration, or a leftover/missing route record. |
| Disaster Resource Manager | Replicates route create, update, and delete to the paired DR region (same mechanism used for other `iotcore` resources). | Not confirmed to be route-specific in the inspected repositories beyond the general DynamoDB Stream-driven replication described in [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md). |
| DataOcean and File Service | Archival destinations for captured route data, reached through the F20 Azure Blob forwarder. | Capture blobs accumulate in Blob Storage without being forwarded. |
| TID | Supplies the platform token used to verify the DataOcean directory and the File Service folder during route create/update. | Storage-action verification fails. |
| Azure Cosmos DB | Stores inbound telemetry/device events and error events written by the two background processors. | No inbound history; message-harvesting queries return nothing. |

## Azure Routes API Contracts and Inputs

| Method & Path (relative to `iot/v2.1`) | Purpose | Authorization | Key Inputs | Success | Key Errors |
| --- | --- | --- | --- | --- | --- |
| `POST /routes` | Create a route for a group. | Update on the group | Group ID, route name, active flag (defaults true), query condition, optional DataOcean or File Service action | 201 with the route, its Event Hub endpoint, and (if requested) the resolved DataOcean path | 400 validation, 403 authorization, 409 duplicate name or over the route limit, 500 DataOcean lookup failure |
| `GET /routes/{id}` | Get a route. | Read on the owning group | Route ID | 200 with the route | 400 invalid ID, 403 authorization, 404 route or owning group relation not found |
| `PUT /routes/{id}` | Update a route. | Update on the owning group | Active flag, query condition, optional DataOcean or File Service action (route name and group cannot be changed) | 200 with the updated route | 400 validation, 403 authorization, 404 not found, 500 DataOcean lookup failure |
| `DELETE /routes/{id}` | Delete a route. | Delete on the owning group | Route ID | 204 | 400 invalid ID, 403 authorization, 404 not found, 409 route has associated consumer groups |
| `GET /routes` | List routes. | Read on a given group, or List across all groups owned by the calling application when no group is given | Optional group ID, bookmark, page size (1–100, default 100) | 200 with a page of routes | 400 invalid group ID or page size, 403 authorization |

- **Cloud-specific shape:** The create and update payloads carry an Azure-specific `dataocean` or `fileStorage` action object (buffer seconds, plus a DataOcean directory ID or a File Service space/parent folder ID). This mirrors AWS Message Routing Rules' DataOcean/File Service action shape but has no SQS, MQTT republish, or Custom Function equivalent — Azure routes have only the one delivery mechanism (the route's Event Hub) plus the optional storage capture.
- **Response fields:** Every route response includes the resolved Event Hub endpoint connection string segment, the active flag, the query condition, and (when a storage action is configured) the resolved DataOcean path or the File Service space/parent IDs.

## Azure Routes Business Rules, Validations, and State Transitions

### Azure Routes Create and Update Validations

| Rule | Verified Behaviour |
| --- | --- |
| Group ID | Required and must be a valid GUID on create. The group must exist, and its region must be an Azure region; otherwise the request is rejected. |
| Route name | Required on create, 1 or more characters, must start and end with a letter or digit, and may contain letters, digits, underscore, hyphen, and dot in between. Unique within the group (checked against a name index scoped to the group's region); a duplicate name returns a conflict. Immutable after create — the update payload carries no name field. |
| IoT Hub state | The group's IoT Hub must be in the "Succeeded" provisioning state on create, update, and delete; otherwise the request is rejected. |
| Query condition | Optional; defaults to `true` (match everything) when omitted or empty, on both create and update. |
| Active flag | Defaults to `true` when omitted, on both create and update. |
| Routes per group | Default 5 (platform-configurable). Creating a route at the limit fails with a limit-exceeded error. The limit is counted from the route-to-group relation records and is not re-checked on update. |
| Storage actions | At most one DataOcean action **or** one File Service action, never both, on both create and update. A violation returns "Multiple actions not allowed". |
| Storage buffering | Buffer interval of 60–900 seconds for either storage action, on both create and update. |
| DataOcean action | The directory ID is required and must be a GUID. The directory is checked live via a DataOcean lookup; any lookup failure (including not-found) returns a **server error (500)**, not a validation error — the directory path is only resolved as a side effect of a successful check. |
| File Service action | The space ID and parent folder ID are required and must be GUIDs. The folder is checked live: not found returns a validation error, unauthorized/forbidden returns an authorization error, and any other failure returns a server error. |
| DataOcean deprecation | A platform feature flag marks DataOcean as deprecated. When on, a DataOcean action is rejected on both create and update ("DataOcean is deprecated…"). When off, switching a route from a stored File Service action to a DataOcean action on update is rejected ("Switching from File Storage to DataOcean is not supported"); switching from DataOcean to File Service remains allowed. This is the same deprecation matrix documented for AWS Message Routing Rules in [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md). |
| Consumer group limit (per Event Hub) | A route's dedicated Event Hub, like any other Event Hub in the platform, supports at most 5 consumer groups — enforced on the Consumer Group create path, not on the route itself. |

### Azure Routes Delete Preconditions and Lifecycle

- **Consumer group guard:** A route cannot be deleted while it has one or more associated Consumer Groups (those created against the route's Event Hub). Deleting such a route returns a conflict ("Route cannot be deleted, has associated ConsumerGroups"). This guard counts the route-to-consumer-group relation; see the relation count-accuracy risk noted in [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md).
- **No deletion cooldown:** Unlike AWS Message Routing Rules, no minimum time-since-creation was found enforced before a route can be deleted.
- **Route states:** A route is either active or inactive (the active flag). There is no separate asynchronous provisioning status — a successful create or update response means the Event Hub endpoint and the IoT Hub routing entry both exist.

## Azure Routes Data and Persistence Behavior

- **Route record:** Stored in the shared Core Resource Store (`iotcore`) as a Route-typed resource, holding the display name, the generated Event Hub route/endpoint names, the active flag, the query condition, and (when configured) the resolved storage-action details (buffer seconds, buffer size, directory/folder IDs, and the resolved DataOcean path).
- **Relation edges:** A route is linked to its owning Device Group through a Route-to-DeviceGroup relation edge (used for the route limit count, for listing routes by group, and for resolving the parent group on get/update/delete). A Consumer Group created against a route is linked through a ConsumerGroup-to-Route edge (used for the delete guard) and is also linked to the Device Group. See [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md) for the general relation-store model.
- **Azure-side resources:** Each route owns a dedicated Event Hub in the group's namespace (7-day message retention, 32 partitions observed as platform-fixed values) and one entry in the IoT Hub's routing table (an endpoint plus a route/condition pair). When a storage action is configured, Event Hubs Capture is enabled on that same Event Hub, writing Avro-encoded blobs to Azure Blob Storage at the configured buffer interval.
- **Inbound persistence (Cosmos DB):** Both the Azure Event Processor and the Azure Error Event Processor write into the same Azure Events Collection described in [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md) (30-day TTL). Each stored record's identifier is derived deterministically from the device/client ID, the received timestamp, and the message content, so redelivering the same underlying message produces the same identifier and a retried write is naturally treated as "already persisted" rather than a duplicate insert.
- **Ordering:** The inbound telemetry/event path processes every event in a received batch **concurrently** (not sequentially), so no ordering guarantee exists even within one Event Hub batch. The error-event path processes its batch **sequentially**, in message order.

## Azure Routes End-to-End Workflows

### Azure Routes Create Workflow

1. The application asks to create a route with a group ID, route name, active flag, query condition, and an optional single storage action.
2. The IoT Control Plane API checks Update permission on the group ([F03](./feature-resource-authorization.md)), runs field and storage-action validations, confirms the group exists and is an Azure group, and confirms the group's IoT Hub is in the "Succeeded" state.
3. The API checks route-name uniqueness within the group's region and the route limit for the group.
4. If a storage action was requested, the API verifies the DataOcean directory or the File Service folder live and resolves the DataOcean path when applicable.
5. The API fetches the group's Event Hub namespace send-policy key, builds the route's Event Hub connection details, and prepares an updated IoT Hub routing configuration (a new Event Hub endpoint plus a new route entry pointing at it).
6. The orchestrated steps run in order, each recording a real compensating action: create the route's Event Hub (with Capture enabled when a storage action was requested), update the IoT Hub routing configuration, save the route record, and save the route-to-group relation.
7. The caller receives **201** with the route, its Event Hub endpoint, and the resolved storage-action details.
8. **On failure** at any step, the API returns an error and queues the recorded compensations for the Rollback Handler, which undoes them in reverse order: delete the route's Event Hub (if created) and remove the added endpoint/route entry from the IoT Hub routing configuration (re-fetching the IoT Hub first to avoid a concurrency conflict). This is a genuine, step-by-step compensation model — unlike Azure Device Group create/update/delete, whose rollback steps are no-ops (see [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md)). See [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).

### Azure Routes Message Routing Runtime Workflow

1. A device publishes an inbound message to its Azure IoT Hub, including the `$.ct=application/json` system property (and `$.ce` encoding property where relevant) so Azure IoT Hub is able to route it.
2. Azure IoT Hub evaluates every active route's query condition (and the group's always-on lifecycle/twin/error routes) and forwards each match to its Event Hub endpoint.
3. For a route's Event Hub: if a storage action is configured, Event Hubs Capture buffers matched messages for the configured interval and writes an Avro blob to Blob Storage; forwarding that blob into DataOcean or File Service is covered in [Telemetry Archival and File Storage Export (F20)](./feature-telemetry-archival-file-storage-export.md).
4. Independently of any route, every inbound device message and device/system event is also delivered to the platform-wide inbound Event Hub, where the **Azure Event Processor** parses each message's system properties and body, derives a deterministic record identifier, and inserts it into the Azure Events Collection in Cosmos DB. A record that cannot be assigned a valid identifier or client ID is sent straight to the paired dead-letter hub without attempting a database write. Any other insert failure (other than a duplicate-identifier conflict) is also sent to the dead-letter hub.
5. A device or routing error is delivered to the platform-wide error Event Hub, where the **Azure Error Event Processor** parses the error, resolves the owning group's error delivery endpoint from the error record's resource context, publishes the error to that endpoint, and then persists the error into the Azure Events Collection. If the group-endpoint publish fails, the record is sent to the error dead-letter hub and is **not** persisted. If the publish succeeds but the record carries no resolvable client ID, the record is silently dropped (logged, but neither persisted nor dead-lettered) — this differs from the inbound telemetry path, which always dead-letters a record it cannot persist.
6. Consuming applications retrieve a route's live messages directly from its Event Hub, or query historical Azure events through the message-harvesting API backed by the same Cosmos DB collection.

### Azure Routes Dead-Letter Recovery Workflow

1. A message that a processor cannot persist (missing identifier/client ID, or a non-duplicate database write failure) is republished to that pipeline's paired dead-letter Event Hub: the inbound telemetry/event dead-letter hub, or the error dead-letter hub.
2. A dedicated dead-letter consumer for each pipeline reads the dead-letter hub and re-attempts the same Cosmos DB insert.
3. A duplicate-identifier conflict on that retried insert is treated as success (the message was already persisted by an earlier attempt) rather than as a new failure, so the dead-letter consumer does not loop forever on an already-resolved record.
4. A non-duplicate failure on the dead-letter consumer's retry is treated as an unrecovered processing failure for that batch; no further dead-letter hop beyond the dead-letter hub was found in the inspected repositories.

### Azure Routes Update and Delete Workflows

1. **Update:** After an Update permission check, the API re-validates the request (including the deprecation and File-Storage-to-DataOcean matrix) and re-verifies any new storage action. The orchestrated steps run as needed: update the route's Event Hub (toggling Capture and its buffer settings), update the IoT Hub routing entry's active flag and condition, and save the record. The caller receives **200**. On failure, the Rollback Handler restores the previous Event Hub and routing configuration.
2. **Delete:** After a Delete permission check and the consumer-group guard, the API removes the route's endpoint and route entry from the IoT Hub routing configuration, deletes the route's Event Hub, deletes the record, and deletes the route-to-group relation. The caller receives **204**. On failure, compensation re-creates the removed parts in reverse order.

## Azure Routes Error Handling and Edge Cases

- **Synchronous failures:** Validation errors return 400, a duplicate route name or an exceeded route limit returns a conflict/limit error, authorization failures return 403, a File Service folder lookup failure returns a validation or authorization error depending on the cause, and a DataOcean directory lookup failure always returns 500 regardless of the underlying cause (not found, unauthorized, or a transient error are not distinguished).
- **Delete conflict:** Deleting a route with associated Consumer Groups returns a conflict rather than cascading the delete.
- **IoT Hub state gate:** Any route write while the group's IoT Hub is not in the "Succeeded" provisioning state is rejected, independent of the specific field-level validations.
- **Rollback:** Route create, update, and delete use orchestrated compensation with real Azure-side undo steps (delete/re-create the route's Event Hub, add/remove/restore the IoT Hub routing entry), run by the Rollback Handler. If a compensation step itself fails, the remaining steps go to the rollback dead-letter queue, consistent with the platform-wide rollback model in [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).
- **DR blocking:** Route create, update, and delete fall under the platform's provisioning/configuration write category and are blocked with HTTP 403 ("Not allowed to perform this action in disaster mode") during Core DR, and blocked only for the affected region during Message-Flow DR. Get and list remain available. See [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md).
- **Dead-letter redelivery risk:** When a batch is only partially processed and the processor signals a batch-level failure (so Azure Functions redelivers the whole batch), any record that was already published to the dead-letter hub earlier in that batch has no guard against being published to the dead-letter hub a second time on redelivery — the duplicate-identifier protection applies only to the Cosmos DB insert path, not to the dead-letter publish path. This was observed in the inbound telemetry/event processor's code path; whether it is also true for the error-event processor's dead-letter path was not separately confirmed.
- **Silent drop on missing client ID (error path):** An error event that is successfully published to its group's error endpoint but carries no resolvable client ID is dropped without being persisted to Cosmos DB and without being dead-lettered, which can create an observable gap between what a consumer receives on the error endpoint and what message-harvesting later returns for that device.
- **DataOcean deprecation reach:** The deprecation flag affects DataOcean route-action create, DataOcean route-action update, and the File-Service-to-DataOcean switch rule — mirroring the equivalent AWS flag behavior described in [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md).

## Azure Routes QA Considerations

### Azure Routes Positive Scenarios

- Create a route with no storage action, publish a matching message, and verify it arrives on the route's Event Hub endpoint.
- Create a route with a DataOcean action and one with a File Service action (never both), and verify the resolved path/folder in the response.
- Update a route's query condition and active flag; verify the IoT Hub routing entry reflects the change without affecting the route's Event Hub endpoint identity.
- Delete a route with no consumer groups and verify its Event Hub and IoT Hub routing entry are both removed.
- Publish inbound telemetry and a device/system error, and verify both are retrievable from Cosmos DB through message harvesting, and that the error is also delivered to the group's error endpoint.

### Azure Routes Negative Scenarios

- Create a route for a non-Azure group's region, for a group whose IoT Hub is not in the "Succeeded" state, with a duplicate name in the same group, or with both a DataOcean and a File Service action.
- Create or update a DataOcean action with deprecation on; update from a File Service action to a DataOcean action with deprecation off.
- A File Service folder that does not exist (expect a validation error) versus a DataOcean directory that does not exist (expect 500).
- Delete a route that still has an associated Consumer Group (expect a conflict).
- Send an inbound message without the required `$.ct=application/json` system property and confirm it is not delivered to any Event Hub endpoint.

### Azure Routes Boundary Scenarios

- The 5th and 6th route in a group, and a group with a platform-adjusted route limit.
- Buffer intervals of 59, 60, 900, and 901 seconds on a storage action.
- The 5th and 6th consumer group created against a single route's Event Hub.
- List page sizes of 0, 1, 100, and 101.

### Azure Routes Integration and Asynchronous Scenarios

- Force a step failure during route create (for example, make the IoT Hub update fail after the Event Hub was created). Verify the Rollback Handler deletes the orphaned Event Hub and leaves no route record.
- Duplicate-deliver the same inbound telemetry event and the same error event; verify each lands exactly once in Cosmos DB due to the deterministic record identifier, rather than as a duplicate document.
- Force a Cosmos DB write failure for an inbound event and an error event; verify each reaches its respective dead-letter hub and that the paired dead-letter consumer successfully persists it on retry.
- Force a batch-level failure after some records in the batch were already dead-lettered; verify (or document) whether redelivery causes those records to be dead-lettered a second time.
- Send an error event whose client ID cannot be resolved; verify it reaches the group's error endpoint but confirm whether it is truly absent from Cosmos DB afterward.
- Turn on Core DR and Message-Flow DR; verify the write-block matrix for route create, update, and delete while get/list continue to work.

### Azure Routes Regression Hotspots

- The DataOcean deprecation and File-Storage-to-DataOcean switch matrix on update, mirroring the equivalent AWS logic.
- Relation-count accuracy on both the route limit and the consumer-group delete guard (see [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)).
- Lack of a duplicate guard on the dead-letter-hub publish path versus the Cosmos DB insert path.
- Divergent missing-identifier handling between the inbound telemetry/event processor (always dead-letters) and the error-event processor (silently drops after a successful endpoint publish).
- Concurrent, unordered processing of inbound telemetry/event batches versus sequential processing of error-event batches.

## Related Knowledge Base Documents

- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md)
- [Resource Authorization and IAM Migration (F03)](./feature-resource-authorization.md)
- [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md)
- [Telemetry Archival and File Storage Export (F20)](./feature-telemetry-archival-file-storage-export.md)
