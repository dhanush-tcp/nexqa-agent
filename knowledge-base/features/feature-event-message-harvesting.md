---
id: feature-event-message-harvesting
title: Trimble IoT Event and Message Harvesting (F15)
category: feature
domain: telemetry
services:
 - IoT Control Plane API
 - Events Stream Trigger
status: draft
last_updated: 2026-12-28
tags:
 - harvesting
 - events
 - messages
 - pagination
 - retention
 - ttl
 - aws
 - azure
 - telemetry
---

# Trimble IoT Event and Message Harvesting (F15)

## Event and Message Harvesting Overview and Scope

Event and Message Harvesting lets an application read back the inbound telemetry, error, system, and direct-method records that the platform already captured for a device or topic, filtered by a time window. It is a read-only capability layered on top of the capture pipelines: on AWS it reads the regional events store that AWS Message Routing Rules write to by default, and on Azure it reads the document collection that Azure's inbound capture path writes to. Harvesting itself performs no validation or enrichment of the underlying record; it only queries, paginates, and returns what was already stored.

- **Cloud scope:** Both AWS and Azure, through two distinct endpoints with different filters and pagination shapes (see below). There is no single harvesting endpoint shared by both clouds.
- **Regions:** AWS harvesting resolves the caller's device or device group to its region and queries the regional events store for that region. Azure harvesting queries the single Azure events collection; Azure IoT device groups are not regionally partitioned the way AWS ones are.
- **Exclusions:** The legacy compatibility events endpoint (a separate legacy harvesting path kept for pre-2.1 integrations), the Device Logs harvester (a distinct S3-backed log retrieval capability with its own pagination), AWS Message Routing Rules and Azure Routes themselves (which produce the records harvesting reads — see [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) and the Azure Routes feature), and Telemetry Validation and Last-Known-State processing (which annotates AWS records with schema-validation outcomes that harvesting merely surfaces — see [Telemetry Validation and Last-Known-State (F13)](./feature-telemetry-validation-lks.md)) are all covered in their own documents.

For the platform-wide asynchronous model behind the records harvesting reads, see [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).

## Event and Message Harvesting Impacted Services and Components

| Actor / Service / Feature | Role in Event and Message Harvesting | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Consuming application | Calls the harvesting endpoint with a device/topic filter and a time window, and pages through results with the returned bookmark. | Not applicable. |
| IoT Control Plane API | Validates the request, authorizes it, resolves the AWS region (AWS only), runs the underlying store query, and assembles the paged response. | No harvesting. |
| [Resource Authorization (F03)](./feature-resource-authorization.md) | Checks Read permission on the resolved device group(s) before any query runs. | Requests are denied with 403. |
| [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md) | Supplies the AWS device group's region, used to pick the correct regional events store. | A missing or unresolved group blocks the AWS query. |
| [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) | Its default storage action is what writes the AWS events that harvesting reads. Rules also forward archives to DataOcean/File Service, which harvesting does not read. | If a rule's storage action never ran or was removed, matching messages are never harvestable. |
| Azure Routes (Azure routing/capture feature) | The Azure equivalent of F08: its routes and storage capture are what populate the Azure events collection that harvesting reads. | If no route captured a message, it is never harvestable. |
| **Events Stream Trigger** | Reacts to AWS events-store inserts and assigns each record's retention (TTL) expiration asynchronously; see [Events Stream Trigger role below](#event-and-message-harvesting-retention-and-ttl-behavior). It also performs metrics aggregation, which is a separate concern covered by its own feature and not duplicated here. | A record that never receives its TTL update can outlive its intended retention window instead of expiring; harvesting itself is otherwise unaffected since TTL assignment does not gate read visibility. |
| [Telemetry Validation and Last-Known-State (F13)](./feature-telemetry-validation-lks.md) | Asynchronously annotates AWS harvested event rows with a schema-validation outcome (valid/invalid, error count, error details) after ingest. Harvesting surfaces this annotation when present; it does not compute it. | Harvested AWS events may appear without a validation annotation if the Telemetry Processor has not yet processed them, or if the record is not telemetry (for example a system event). |
| Azure Event Processor (Azure inbound capture background service) | Persists inbound Azure telemetry/error events into the Azure events collection that Azure harvesting queries. | If it is failing, nothing new appears in Azure harvesting results even though devices are publishing. |

## Event and Message Harvesting API Contracts and Inputs

| Method & Path | Cloud | Purpose | Auth/Authorization | Key Inputs | Success | Key Error Statuses |
| --- | --- | --- | --- | --- | --- | --- |
| `GET /iot/v2.1/events` | AWS | Retrieve harvested AWS events for a device and/or a topic within a time window. | Bearer token; Read permission on the resolved device group(s) (device-level authorization is also invoked when a client ID is supplied). | `clientId` (optional), `topic` (optional, at least one of `clientId`/`topic` required), `startDateUtc` (required), `endDateUtc` (required), `nextBookmark` (optional). | 200 with a result set and an opaque `nextBookmark` (null when no further pages). | 400 (validation), 403 (forbidden), 401 (unauthorized), 500 (server error). |
| `GET /iot/v2.1/messages` | Azure | Retrieve harvested Azure messages for a device within a time window. | Bearer token; Read permission on the resolved device group(s) and the device. | `clientId` (required), `startDateUtc` (required), `endDateUtc` (required), `nextBookmark` (optional). | 200 with a result set and an opaque `nextBookmark` (null when no further pages). | 400 (validation), 403 (forbidden), 401 (unauthorized), 500 (server error). |

**Cloud-specific request differences:**

- The AWS endpoint accepts a `topic` filter; the Azure endpoint does not. Azure harvesting is always scoped to a single device's `clientId`.
- The AWS endpoint accepts `clientId` and `topic` together for a more selective lookup, or either alone; at least one is mandatory. The Azure endpoint always requires `clientId`.
- Neither endpoint exposes a caller-supplied page-size parameter; page size is a platform configuration value shared by both clouds (see pagination table below). This differs from the unrelated Device Logs harvesting capability, which does expose a caller-supplied `pageSize`.
- **Uncertainty flag:** the published API documentation for the AWS endpoint does not list a 404 response, but the implementation raises a not-found condition when the supplied `clientId` cannot be resolved to a device, or when a topic-derived group identifier cannot be resolved to a device group. QA should verify the actual HTTP status code surfaced to callers in this case in a deployed environment rather than assuming a specific code.

## Event and Message Harvesting Business Rules, Validations, and State Transitions

### Event and Message Harvesting Request Validation Rules

| Rule | AWS Events (`/events`) | Azure Messages (`/messages`) |
| --- | --- | --- |
| Device/topic filter | At least one of `clientId` or `topic` is required; both empty is rejected. Either may be supplied alone, or both together. | `clientId` is always required; there is no topic filter. |
| Date fields | `startDateUtc` and `endDateUtc` are required, must match the platform's ISO date pattern, and must both parse as valid dates. | Same requirement and pattern. |
| Date ordering | `startDateUtc` must be strictly earlier than `endDateUtc`. | Same rule. |
| Maximum window | The difference between `startDateUtc` and `endDateUtc` must not exceed a configurable interval (default 24 hours). | Same configurable interval, same default. |
| Bookmark validity | `nextBookmark`, when supplied, must decode to a value matching the AWS events bookmark pattern; a malformed or foreign bookmark is rejected as invalid. | `nextBookmark`, when supplied, must decode to the current cursor format (a receive-time-and-record-id pair). A bookmark in the older plain numeric "skip and take" offset shape is explicitly recognized and rejected as invalid, as is any other unparseable value. |
| Device/group resolution | When `clientId` is supplied, the device must resolve to an existing device record (for its region). When only `topic` is supplied, the topic is parsed to resolve a device or device-group identifier, which must also exist. | The supplied `clientId` must resolve to an existing device record. |

### Event and Message Harvesting Topic Resolution Rules (AWS Only)

When the AWS endpoint is called with only a `topic` (no `clientId`), the platform infers the owning device or device group from the topic shape before authorizing the request:

| Topic Shape | Resolved To |
| --- | --- |
| AWS reserved device topics (for example `$aws/things/{clientId}/...`, `$aws/events/things/{clientId}/...`) | The device identified by `{clientId}`. |
| AWS reserved presence/subscription topics (for example `$aws/events/presence/.../{clientId}`, `$aws/events/subscriptions/.../{clientId}`) | The device identified by the trailing `{clientId}` segment. |
| AWS reserved shadow topics | The device identified by the shadow topic's device segment. |
| Platform error topic pattern (`iot/events/{groupId}/error`) | The device group identified by `{groupId}`. |
| Any other topic starting with a GUID segment | The device group identified by that leading GUID segment. |
| Any other shape | Rejected as an invalid topic. |

## Event and Message Harvesting Data and Persistence Behavior

- **AWS:** Harvesting reads the regional events store populated by AWS Message Routing Rules' default storage action (see [F08](./feature-aws-message-routing-rules.md)). Records are looked up through one of three secondary indexes depending on which filters were supplied: a combined client-and-topic index, a topic-only index, or a client-only index, each ordered by receive time. Returned records are ordered by receive time, most recent first.
- **Azure:** Harvesting reads the Azure events collection populated by Azure's inbound capture path, filtered by `clientId` and a receive-time range, ordered by receive time, most recent first, with a secondary tie-break on record identifier.
- **Cross-feature annotation:** An AWS harvested event can carry a validation annotation (schema-valid flag, error count, error details) added asynchronously after ingest by the Telemetry Processor described in [Telemetry Validation and Last-Known-State (F13)](./feature-telemetry-validation-lks.md). The annotation is only present once that asynchronous step has run; its absence on a freshly harvested record is expected, not an error.
- **Retention relationship:** Harvesting can return any record that has not yet expired under its assigned retention window (see the retention table below). Harvesting does not filter out records whose retention is approaching; it is purely a time-window and filter query against whatever currently exists in the store.

## Event and Message Harvesting Retention and TTL Behavior

| Cloud | Mechanism | Trigger | Default Retention | Configurable? | Notes |
| --- | --- | --- | --- | --- | --- |
| AWS | **Events Stream Trigger** background processor computes a per-record expiration and patches it onto the stored event. | A change-data-capture stream reacting to new inserts into the regional events store (the same store AWS Message Routing Rules write to). | 30 days from the record's receive time (rounded to the minute), expressed as the storage layer's native expiration attribute. | Yes, the retention day count is a platform configuration value. | The update is a targeted patch limited to the retention and lookup fields, guarded by a condition that the base record is already visible, and retried with backoff if that condition is not yet met (an eventual-consistency protection, since the record may not be visible to a direct patch immediately after insert). A record is still readable by harvesting even before this patch completes; the patch only affects when the record will eventually be purged. |
| Azure | A fixed retention index defined at the events collection level. | Automatic, based on each document's own receive/creation time; there is no dedicated per-record background processor equivalent to the AWS Events Stream Trigger. | 30 days. | **Uncertain:** no evidence was found of a per-environment configuration for this value; treat it as a fixed platform setting unless contradicted by environment-specific configuration. | Because this is a collection-level setting rather than a per-record computed value, Azure retention does not have the same "patch not yet applied" race that AWS has; the record is subject to expiration from the moment it is written. |

**Cloud parity note for QA:** both clouds converge on the same effective retention and query window (30-day retention, 24-hour maximum query window) and published platform documentation states these limits apply to both the AWS Events API and the Azure Messages API. The two clouds reach that retention outcome through different mechanisms, which matters for QA because it changes how to test retention expiry: on AWS, QA can test whether the Events Stream Trigger correctly computed and patched the expiration field on a given record; on Azure, there is no equivalent per-record field to inspect, since expiration is enforced by the collection's own index against the document's stored timestamp.

**Scope note:** the Events Stream Trigger also aggregates minute-level event counts and payload sizes into a metrics store whenever it processes a valid MQTT-derived event and metrics aggregation is enabled. That capability is a separate feature (metrics aggregation, out of scope for this document) and is not duplicated here.

## Event and Message Harvesting End-to-End Workflows and Asynchronous Events

### Event and Message Harvesting AWS Query Workflow

1. The application calls `GET /iot/v2.1/events` with a `clientId` and/or `topic`, a start and end date, and optionally a `nextBookmark` from a previous call.
2. The IoT Control Plane API validates the request shape (see the validation table above), resolves the owning device or device group (parsing the topic when no `clientId` was given), and checks Read permission on the resolved group(s) through [Resource Authorization (F03)](./feature-resource-authorization.md).
3. The API resolves the device's or device group's AWS region and selects the matching secondary index for the supplied filter combination.
4. The API decodes any supplied bookmark, then internally loops paged queries against the regional events store — fetching successive pages and their matching full records — until it has accumulated the configured page limit of records or the store reports no further matches.
5. Matching records are ordered by receive time (most recent first) and mapped to the response shape; a record carrying a custom-function-parsed field is mapped with that field included.
6. The caller receives **200** with the accumulated result set and an encoded `nextBookmark` (omitted/null once the store has no further matching records for the window).
7. **Upstream and asynchronous dependency:** the events being queried were written by an AWS Message Routing Rule's default storage action and had their retention expiration assigned asynchronously by the Events Stream Trigger (see [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)); harvesting does not wait on or require that asynchronous TTL assignment to have completed before a record is visible.

### Event and Message Harvesting Azure Query Workflow

1. The application calls `GET /iot/v2.1/messages` with a required `clientId`, a start and end date, and optionally a `nextBookmark` from a previous call.
2. The IoT Control Plane API validates the request shape, confirms the device exists, and checks Read permission on the device's group(s) and the device itself through [Resource Authorization (F03)](./feature-resource-authorization.md).
3. Any supplied bookmark is decoded and validated as a current-format cursor; a bookmark in the legacy numeric offset shape, or any other unparseable value, is rejected.
4. The API queries the Azure events collection for the device's `clientId` within the receive-time range, applying the decoded cursor as an additional filter when present, and requests one more record than the configured page size to detect whether a further page exists without a separate count query.
5. If more records exist than the page size, the API trims to the page size and encodes a new cursor bookmark from the last returned record's receive time and identifier; otherwise it returns all matching records with no further bookmark.
6. The caller receives **200** with the result set and the encoded `nextBookmark` (omitted/null once exhausted).
7. **Upstream and asynchronous dependency:** the messages being queried were written into the Azure events collection by the Azure inbound capture path fed by Azure Routes and their storage capture; Azure retention is enforced by a fixed collection-level index rather than a per-record asynchronous step.

### Event and Message Harvesting Cloud-Parity Nuance (Key QA Distinction)

The two harvesting endpoints are not a single feature with two transports; they differ in what they read and how pagination behaves underneath an outwardly similar bookmark parameter:

- **What is read:** AWS harvesting reads events written by AWS Message Routing Rules' default storage action ([F08](./feature-aws-message-routing-rules.md)). Azure harvesting reads messages written by Azure Routes' capture path (the Azure equivalent of F08, covered in its own feature document). A record never routed/captured on the respective cloud is never harvestable, regardless of how the query is formed.
- **What the bookmark actually encodes:** both endpoints present the same outward contract — an opaque, base64-looking `nextBookmark` string the caller must echo back unmodified. Internally, the AWS bookmark encodes a store-native continuation key tied to the selected secondary index, while the Azure bookmark encodes a stable sort cursor (receive time plus record identifier) marking where the previous page stopped. Despite the plan-level shorthand of calling Azure's scheme "offset pagination," the verified current behavior is a forward-only opaque cursor on both clouds, not a caller-supplied numeric skip/take offset; Azure's implementation explicitly recognizes and rejects bookmarks in the older literal skip/take shape as invalid rather than honoring them. Treat any reference to Azure "offset" pagination as describing the legacy, now-rejected bookmark shape, not the current contract.
- **Filter shape:** AWS supports a `topic` filter (including AWS-reserved and platform error topics) in addition to `clientId`; Azure is `clientId`-only.
- **Region:** AWS resolves a region per device/group before querying; Azure has one events collection with no equivalent per-request region resolution.

## Event and Message Harvesting Error Handling and Edge Cases

- **Missing filter combination (AWS):** Neither `clientId` nor `topic` supplied returns a 400 validation error naming both fields.
- **Empty string filters:** An explicitly empty (not merely omitted) `clientId` or `topic` is rejected the same as an invalid value.
- **Invalid/unparseable dates, non-ISO format, start not before end, or window exceeding the configured maximum:** all return 400 validation errors with a message identifying which rule failed.
- **Invalid topic shape (AWS):** A topic that cannot be parsed into a known device or device-group pattern returns a 400 invalid-topic error.
- **Unresolvable device or device group:** Raises a not-found condition; see the uncertainty flag in the API Contracts section above for the exact HTTP status QA should confirm.
- **Malformed, foreign, or (Azure) legacy-shape bookmark:** Returns a 400 invalid-bookmark error rather than silently restarting from the first page.
- **Authorization failure:** Returns 403 when the caller lacks Read permission on the resolved device group(s) (and, where applicable, the device).
- **Underlying store failure:** Returns 500 for unexpected store-level errors (for example a request rejected by the store as malformed, surfaced by the API as a validation error only in the specific case of an invalid bookmark being passed straight through).
- **Known accepted limitation:** harvesting can return a record whose asynchronous TTL assignment (AWS) has not yet completed; this is expected and does not indicate a defect, since read visibility does not depend on that asynchronous step.
- **Not evaluated here:** behavior of either harvesting endpoint under Core or message-flow disaster-recovery mode was not verified while researching this document; do not assume it follows the AWS Message Routing Rules DR-blocking pattern without separate confirmation, since harvesting is a read-only query rather than a provisioning write.

## Event and Message Harvesting QA Considerations

### Event and Message Harvesting Positive Scenarios

- Harvest AWS events by `clientId` only, by `topic` only, and by both together; confirm the correct secondary index path is exercised by varying which filter is supplied.
- Harvest AWS events for each supported reserved-topic shape (device shadow/presence/subscription topics, the platform error topic pattern, and an ordinary group-scoped topic) and confirm correct device/group resolution.
- Harvest Azure messages for a device shortly after a message was captured by Azure Routes, and again after the maximum retention window, confirming cloud-parity on the documented 30-day retention and 24-hour query-window limits.
- Page through a result set on both clouds by repeatedly echoing the returned `nextBookmark` until it comes back null/omitted, confirming no record is skipped or duplicated across pages.
- Harvest an AWS event that was processed by the Telemetry Processor and confirm the validation annotation (schema-valid flag, error count) is present; harvest one not yet processed and confirm its absence is not treated as an error.
- Harvest an AWS event produced by a rule with a Custom Function action and confirm the parsed field is present in the harvested record.

### Event and Message Harvesting Negative Scenarios

- Omit both `clientId` and `topic` on the AWS endpoint; omit `clientId` on the Azure endpoint.
- Supply an empty-string `clientId` or `topic`.
- Supply non-ISO-format dates, an end date before the start date, and a window wider than the configured maximum (both clouds).
- Supply an unparseable `topic` on the AWS endpoint (one that matches none of the known topic shapes).
- Supply a `clientId` for a device that does not exist, and (AWS) a `topic` whose derived group does not exist.
- Supply a corrupted or foreign `nextBookmark` on each endpoint.
- Supply a legacy-shape, plain numeric skip/take bookmark against the Azure endpoint and confirm it is rejected rather than silently accepted.
- Call either endpoint for a device/group the caller is not authorized to read.

### Event and Message Harvesting Boundary Scenarios

- Query windows of exactly the configured maximum interval, one unit over it, and a zero-length window.
- A result set that lands exactly on the internal page-size boundary (default 20 on both clouds), confirming the bookmark correctly signals whether a further page exists.
- A record harvested at the edge of its retention window: just before and just after the expected 30-day boundary, on both clouds.
- An AWS record harvested in the narrow window between its insert and the Events Stream Trigger's asynchronous retention patch completing, confirming it is still returned.
- Reusing a bookmark returned from one filter combination (for example a `topic`-only query) against a different filter combination on a subsequent call.

### Event and Message Harvesting Integration and Asynchronous Scenarios

- Publish a device message, confirm it becomes harvestable on AWS only after the owning [F08](./feature-aws-message-routing-rules.md) rule's storage action has written it (not before), and separately confirm its retention expiration is eventually patched by the Events Stream Trigger.
- Publish a device message captured by an Azure Route and confirm it becomes harvestable only once the Azure inbound capture path has persisted it.
- Disable or misconfigure a rule's/route's storage action and confirm the message never becomes harvestable even though delivery to other actions still succeeds.
- Cross-check a harvested AWS telemetry event's validation annotation against the Last-Known-State outcome described in [Telemetry Validation and Last-Known-State (F13)](./feature-telemetry-validation-lks.md) for the same payload.

### Event and Message Harvesting Regression Hotspots

- The Azure bookmark format migration: any client still caching an older plain numeric skip/take bookmark across a deployment boundary will now receive a validation error instead of a page of results, which is a deliberate behavior change worth explicit regression coverage.
- The AWS internal multi-page aggregation loop (looping underlying store queries until the configured page limit is reached) can mask an underlying partial failure as simply "fewer records than expected" rather than surfacing an error; validate against a known record count.
- The eventual-consistency retry/backoff in the Events Stream Trigger's retention patch step; a record that is being queried right after ingest should never be blocked by that in-flight retry.
- Divergence between the AWS and Azure filter surfaces (topic support on AWS only) being assumed as symmetric by integrators; validate both independently rather than by analogy.

## Related Knowledge Base Documents

- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md)
- [Azure Routes and Event Hubs (F09)](./feature-azure-routes-event-hubs.md)
- [Telemetry Validation and Last-Known-State (F13)](./feature-telemetry-validation-lks.md)
- [Resource Authorization and IAM Migration (F03)](./feature-resource-authorization.md)
- [Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md)
