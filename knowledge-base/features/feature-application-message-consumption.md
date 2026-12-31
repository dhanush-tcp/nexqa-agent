---
id: feature-application-message-consumption
title: Trimble IoT Application Message Consumption and Access Credentials (F10)
category: feature
domain: messaging
services:
 - IoT Control Plane API
 - Disaster Resource Manager
status: draft
last_updated: 2026-12-28
tags:
 - access-keys
 - consumer-groups
 - sqs
 - shared-subscriptions
 - event-hubs
 - sts
 - disaster-recovery
 - aws
 - azure
---

# Trimble IoT Application Message Consumption and Access Credentials (F10)

## Application Message Consumption Overview and Scope

This feature covers how a consuming application obtains the credentials it needs to read device messages, and how it isolates its own read cursor from other consumers of the same stream. It has two parts:

- **Access Credentials.** An Access Keys capability that issues short-lived AWS STS credentials for polling a group's SQS queues, or Azure Event Hub session tokens/connection strings for reading a group's Event Hubs. On AWS, the capability also resolves which region's credentials to hand out (primary or secondary) as part of disaster recovery failover and failback.
- **Consumer Groups.** A capability that lets an application register a named, isolated consumer identity against a Device Group (AWS) or against a Device Group's routes and platform Event Hubs (Azure), so that multiple independent applications — or multiple instances of the same application — can each read the same message stream without competing over the same cursor.

Together, these two capabilities answer "how do I authenticate to read messages" and "how do I read independently of other consumers," for every channel a Device Group can deliver messages on: AWS SQS queues, AWS MQTT shared-subscription topics, and Azure Event Hubs.

- **Cloud scope:** AWS and Azure. Both access credential issuance and consumer-group registration exist on both clouds, but the underlying mechanics differ significantly (see the business rules and workflow sections).
- **In scope:** issuing/rotating AWS SQS credentials and Azure Event Hub credentials, selecting primary vs. secondary region credentials for DR, creating/getting/listing/deleting AWS and Azure consumer groups (both the current and legacy route families), and the functional behavior of consuming messages through SQS, AWS MQTT shared-subscription topics, and Azure Event Hubs.
- **Out of scope (linked):** the Device Group's delivery endpoint choice and its SQS/MQTT topic shapes ([Device Group Lifecycle and Delivery Topology](./feature-device-group-lifecycle.md)), AWS rule definitions that decide what gets routed to those queues/topics ([AWS Message Routing Rules](./feature-aws-message-routing-rules.md)), Azure Route definitions ([Azure Routes and Event Hubs](./feature-azure-routes-event-hubs.md)), and the broader regional failover orchestration that puts a region into DR mode in the first place ([Disaster Recovery and Regional Failover](./feature-disaster-recovery-regional-failover.md)).

## Application Message Consumption Actors and Dependencies

| Actor / Service / Feature | Role in Application Message Consumption | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Consuming application | Requests access credentials and creates/uses consumer groups; performs the actual SQS polling, MQTT subscription, or Event Hub read outside the platform. | Not applicable. |
| IoT Control Plane API | Validates requests, issues/caches credentials, and provisions or records consumer groups. | No credential issuance or consumer-group CRUD. |
| AWS Security Token Service (STS) | Issues the temporary access key, secret key, and session token for SQS consumption, scoped by an inline policy to the requesting group's queues. | Access Keys requests for AWS groups fail. |
| AWS IoT Core (MQTT broker) | Distributes messages published to a shared-subscription topic filter across whichever MQTT clients are currently subscribed under the same consumer-group name. | Shared-subscription message distribution stops; a plain subscription would instead deliver duplicates to every client. |
| Azure Event Hubs / Azure IoT Service | Holds the Event Hub namespace primary key used to mint session tokens, and physically creates/deletes Azure consumer groups on the target Event Hub. | Azure Access Keys and Azure Consumer Group CRUD fail. |
| [Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md) | Parent resource. Its delivery endpoint (SQS vs. Topics) decides whether Access Keys are even supported for an AWS group. Its region decides AWS vs. Azure and which cloud credential path applies. Its Lifecycle/Shadow/Error queue or Event Hub endpoints are the targets platform-event consumer groups attach to. | A Topics-delivery AWS group rejects Access Keys entirely. A missing group rejects both capabilities. |
| [AWS Message Routing Rules](./feature-aws-message-routing-rules.md) | Owns the per-rule SQS queue or MQTT telemetry topic that an AWS consumer group's shared subscription ultimately reads from. | No telemetry channel to consume from, independent of credentials being valid. |
| Azure Routes and Event Hubs (F09, not yet documented) | Owns the Event Hub a Device-Message-type Azure consumer group attaches to. | A consumer group request for a missing route fails validation. |
| Disaster Recovery and Regional Failover (F18, not yet documented) | Puts a region into Core DR or Message-Flow DR mode and drives which region is "active" for a given zone. | Access Keys' primary/secondary resolution and consumer-group write-blocking both depend on this state. See [Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md). |
| Disaster Resource Manager | Replicates Device Group and Consumer Group records (both stored in the Core Resource Store) to the paired DR region. | The DR region lacks consumer-group metadata after failover. |

## Application Message Consumption Functional Capabilities

- **Get Access Keys — legacy/existing-customer form** (synchronous; AWS and Azure). `GET` by group ID and credential type. Always strips the primary/secondary indicator from the response.
- **Get Access Keys — current form** (synchronous; AWS and Azure). `POST` with the group ID in the body, credential type and an optional primary/secondary mode in the query string. Includes the primary/secondary indicator.
- **Create a consumer group** (synchronous; AWS and Azure; current and legacy route families). AWS registers a logical name only. Azure also provisions a real consumer group on an Event Hub.
- **Get a consumer group** (synchronous; AWS and Azure; current and legacy route families).
- **List consumer groups for a group** (synchronous; AWS and Azure; current and legacy route families). Page sizes 1–100 (default 100), bookmark paging.
- **Delete a consumer group** (synchronous; AWS and Azure; current and legacy route families). Azure additionally removes the real consumer group from its Event Hub.
- **Consume messages** (asynchronous, external to the platform). SQS polling with temporary AWS credentials, MQTT shared-subscription reads with the group's existing TID-authorized MQTT connection, or Azure Event Hub reads with a session token or connection string.

## Application Message Consumption Business Rules, Validations, and State Transitions

### Access Credentials Request Validations

| Rule | Verified Behavior |
| --- | --- |
| Group identifier | Required. On the current (`POST`) form, a missing group ID returns a validation error; a non-GUID group ID also returns a validation error. The group must exist; otherwise a not-found error. |
| Credential type | `Default` (SQS temporary credentials on AWS; an Event Hub session token on Azure) or `ConnectionString` (Azure only — a non-expiring Event Hub connection string). |
| Mode parameter | Optional, AWS only in effect. Accepts `primary` or `secondary`, case-insensitive; a value containing digits or any other value is rejected with an explicit "invalid mode" error listing the allowed values. Azure's handler accepts the parameter but ignores it — Azure has no primary/secondary distinction. |
| AWS Topics-delivery groups | Access Keys are rejected outright (not supported) for any AWS Device Group whose delivery endpoint is Topics rather than SQS — there is no queue to issue credentials for. |
| Legacy vs. current response shape | The legacy (`GET`) endpoint always nulls out the primary/secondary indicator before returning, even though the underlying credential-issuance logic computes it the same way as the current (`POST`) endpoint. |
| Authorization | Same group-scoped check on both endpoints: for an IAM-origin Device Group, the caller needs a "consume events" permission on the group; for a Profiles-origin (legacy) group, a "read groups" permission. |

### AWS Access Credentials Issuance and Caching

| Rule | Verified Behavior |
| --- | --- |
| Credential source | AWS STS, via an assumed role scoped by an inline policy restricting the permitted SQS actions (receive, delete single/batch, change visibility single/batch, get queue URL, get queue attributes) to queue names matching the requesting group's queue-name prefix, in the resolved target region. |
| Credential lifetime | 1 hour, driven by a configured session-duration value. Matches the platform-documented 1-hour SQS temporary-credential validity. |
| Mode resolution | If no mode is given, it defaults to Primary when the group's home region is currently DR-active, otherwise Secondary. The target region is then resolved from the region's primary/secondary pairing. |
| Caching | A freshly issued credential set is cached on the Device Group record. A later request is served from cache instead of calling STS again as long as the cached credential's expiry is still more than 30 minutes away. |
| Caching and DR | Caching and persistence only occur for the region that is currently active for the group's zone. A request explicitly asking for the *inactive* region's credentials (for example, draining a secondary queue after failback) always calls STS fresh and is never cached or written back to the group record, so it never risks overwriting the active region's cached credentials. |
| `usePrimary` meaning | Reflects whether the group's home region is currently the active (primary) region in DR terms — it does **not** indicate which region's credentials were actually returned. A caller requesting secondary-region credentials during an active primary region still gets `usePrimary = true`. |

### Azure Access Credentials Issuance and Caching

| Rule | Verified Behavior |
| --- | --- |
| Credential source | The Event Hub namespace's "ListenPolicy" primary key, fetched live from Azure and used to either build a Shared-Access-Signature session token or format a full connection string. |
| Credential lifetime | Session token: 1 hour (configurable, 3600 seconds in the inspected configuration). Connection string: non-expiring — it embeds the raw shared access key rather than a time-bound token. |
| Caching | A session token is cached on the Device Group record the same way AWS credentials are, with the same 30-minute-before-expiry reuse window. The connection-string path is not cached (it is derived fresh on every request, since it never expires there is no staleness risk). |
| No DR mode | Azure's credential service ignores the `mode` parameter entirely and has no primary/secondary branching — Azure Access Keys are not DR-aware in the way AWS Access Keys are. |

### Consumer Groups Creation Validations

| Rule | Verified Behavior |
| --- | --- |
| Name | Required, 1–10 characters, must start and end with an alphanumeric character, and may otherwise contain letters, digits, `.`, `-`, and `_`. |
| Route family | Two parallel API route families exist: a current one (tied to IAM-origin Device Groups) and a legacy one (tied to Profiles-origin legacy Device Groups). Each stores its consumer group under a distinct resource type and a distinct parent relation, so current and legacy consumer groups never collide with each other even if named identically. |
| Default consumer group name collision (Azure only) | The requested name cannot contain the Event Hub platform's default consumer-group name as a substring (case-insensitive). |
| Route ID vs. event type (Azure only) | Exactly one of a Route ID or a platform event type (Lifecycle, Twin/Shadow, Error) must be supplied — supplying both, or neither, is rejected. |
| Event type forcing (AWS) | AWS ignores any requested event type and always treats the consumer group as a device-message (telemetry) consumer group — AWS has no equivalent to Azure's Lifecycle/Twin/Error platform consumer groups. |
| Name uniqueness | Both clouds check the generated, group-prefixed internal name (`iot-{groupId}-cg-{requestedName}`) against a region-scoped secondary index before saving; a collision returns a conflict. Because the stored name embeds the group ID, this is effectively a per-group uniqueness check even though the index itself is keyed by region rather than by parent group. |
| Quota — AWS | The number of existing consumer groups (current or legacy, counted separately) under the parent group is checked against a configured per-group limit (default 2, matching the platform's documented AWS consumer-group limit). Exceeding it is rejected. |
| Quota — Azure, device-message type | Counted against the specific Route (not the whole group), against a configured per-route limit (default 5, matching Azure's platform-enforced 5-consumer-groups-per-Event-Hub limit). |
| Quota — Azure, platform-event type | Counted against the whole group's device-message-and-platform-event relation bucket, filtered down to just the matching event type, walking every page of that relation rather than trusting a single page — because device-message and platform-event consumer groups share the same parent relation. |
| Route existence (Azure, device-message type) | The referenced Route must exist; otherwise the request fails validation before any Azure or database call is made. |

### Application Message Consumption Lifecycle States

An Access Key credential has no persisted lifecycle of its own — it is either freshly issued, served from cache, or expired and due for re-issuance on the next request; there is no API to revoke one early. A Consumer Group has only two states, created and deleted; there is no update capability (no `PUT`/`PATCH` endpoint is exposed, and the underlying update method is unimplemented).

## Application Message Consumption Data and Persistence Behavior

- **Access Key credentials are not their own entity.** They are cached as a nested field on the owning Device Group's Core Resource Store record: a session token and expiry on both clouds, plus an access key, secret key, and resolved target region on AWS. No separate credential table exists, and no optimistic-locking check guards this write — see the Core Resource Store's lost-update risk in [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md). Concurrent Access Keys requests for the same group can race on this cache write.
- **A Consumer Group is its own Core Resource Store entity**, keyed by a newly generated service ID, carrying the display name, the generated group-prefixed internal name, the stored event-type string, the owning application, and create/update timestamps. Current and legacy consumer groups use distinct resource types.
- **Relationship edges:** every consumer group links back to its parent Device Group (or legacy Device Group). An Azure device-message consumer group additionally links to its parent Route — meaning it has two parent relation edges, one to the group and one to the route.
- **No TTL on consumer-group records.** Only the cached credential fields expire; expiry is a comparison made at read time, not an automatic deletion.
- **Azure's underlying Event Hub namespace key is never persisted** by this feature — only the session token or connection string derived from it is cached or returned.

## Application Message Consumption End-to-End Workflows

### AWS Access Credentials Workflow

1. The application calls either Access Keys endpoint with a group ID and credential type, and optionally a mode.
2. The IoT Control Plane API authorizes the request, loads the Device Group, and rejects it immediately if the group's delivery endpoint is Topics rather than SQS.
3. The requested (or defaulted) mode resolves to a target region, which is compared against the group's currently-active region.
4. If the target region is the active region and a cached, not-nearly-expired credential exists, it is returned as-is.
5. Otherwise, the API calls AWS STS to assume a role scoped to the group's queue name pattern in the target region, and returns the new credentials. If the target region is the active region, the new credentials are also cached on the group record; inactive-region credentials are returned but never cached.
6. The caller receives the credentials. The legacy `GET` endpoint strips the primary/secondary indicator before returning; the current `POST` endpoint keeps it.

### Azure Access Credentials Workflow

1. The application calls either Access Keys endpoint with a group ID and credential type (mode, if supplied, is ignored).
2. The IoT Control Plane API authorizes the request and loads the Device Group.
3. For `ConnectionString`, it fetches the Event Hub namespace's listen key and returns a formatted connection string immediately — no caching, no expiry check.
4. For `Default`, it checks the cached session token's expiry (30-minute buffer); if still fresh, it returns the cached token. Otherwise it fetches the namespace key, builds a new SAS session token, caches it on the group record, and returns it.

### AWS Consumer Group Create Workflow (No Cloud Resource Provisioned)

1. The application asks to create a consumer group under a Device Group (current or legacy route family), supplying a name.
2. The API authorizes the request (Update-level permission on the group), validates the name, forces the event type to device-message, checks the group's consumer-group quota, and checks name uniqueness.
3. The API saves the consumer group record and its relation to the parent group, then returns **201** with the generated name.
4. **No AWS API call is made.** The application is responsible for independently configuring its MQTT client to subscribe using the returned consumer-group name in a shared-subscription topic filter; AWS IoT Core has no awareness that this "consumer group" was ever registered.

### Azure Consumer Group Create Workflow (Real Event Hub Resource Provisioned)

1. The application asks to create a consumer group under a Device Group, supplying a name and either a Route ID or a platform event type.
2. The API authorizes the request, validates the name and the route-ID/event-type exclusivity rule, and loads the parent Device Group.
3. For a device-message request, the API loads the referenced Route and uses its name as the target Event Hub; for a platform-event request, it uses the group's own Lifecycle, Shadow/Twin, or Error Event Hub endpoint (the same endpoints returned at group activation).
4. The API checks the appropriate quota (per-route for device-message, per-group-and-event-type for platform events) and then checks name uniqueness.
5. The API calls Azure to physically create the consumer group on the resolved Event Hub.
6. The API saves the consumer group record and its relation(s) — one relation to the Route for device-message type (plus a second relation to the group), or one relation to the group for platform-event types.
7. The caller receives **201** with the generated name and, for device-message consumer groups, the resolved Route ID in the body.

### Consumer Group Delete Workflows

1. **AWS:** the API confirms the consumer group exists and its relation points back to the path's group ID, then deletes the record and the relation. **201/204** outcome has no corresponding AWS cloud action — there was never a cloud resource to remove.
2. **Azure:** the API confirms the consumer group exists and resolves its true parent group (walking the relation store, since the consumer group record itself does not store the parent ID directly). It then re-derives which Event Hub the consumer group lives on (the Route's event hub for device-message type, or the matching Lifecycle/Twin/Error endpoint otherwise), calls Azure to delete the real consumer group there, and only then deletes the database record and its relation(s).
3. Neither delete path, nor either create path, has a recorded rollback/compensation step. Unlike Device Groups, Rules, and Routes (see [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)), a failure partway through (for example, the Azure cloud delete succeeding but the subsequent database delete failing) leaves no automatic cleanup path.

### Runtime Message Consumption Workflows (External to the Control Plane)

1. **AWS SQS:** the application uses its Access Keys credentials to call SQS `ReceiveMessage`/`DeleteMessage` directly against the group's or rule's queue URL (obtained from the group or rule APIs). When the 1-hour credential expires mid-poll, further SQS calls fail with an AWS authentication error; the control plane does not push new credentials — the application must call the Access Keys API again and resume polling with the new credentials.
2. **AWS MQTT shared subscription:** the application's existing TID-authorized MQTT connection subscribes to a shared-subscription topic filter built from its registered consumer-group name and the relevant telemetry/lifecycle/shadow/error topic. AWS IoT Core distributes messages across every MQTT client currently subscribed under that same consumer-group name on that topic filter, so independent application instances sharing a name split the load rather than each receiving a full copy. Access Keys play no role in this channel; authentication is the group's normal MQTT authorization (see [Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)).
3. **Azure Event Hub:** the application opens an Event Hub receiver using its session token or connection string, scoped to the created consumer group's name against the resolved namespace and Event Hub. A session token expiring mid-read fails the next Event Hub SDK call with an authentication error, requiring a fresh token from the Access Keys API; a connection string does not expire, trading that failure mode for a longer-lived static secret.

## Application Message Consumption Error Handling and Edge Cases

| Scenario | Verified Behavior |
| --- | --- |
| Invalid `mode` value | Rejected with a validation error naming the allowed values (`primary`, `secondary`). |
| Access Keys on a Topics-delivery AWS group | Rejected outright — not supported for that delivery endpoint. |
| Missing/invalid group ID on the current Access Keys endpoint | Rejected as a validation error before any group lookup happens. |
| Group not found (either capability) | Resource-not-found error. |
| Azure device-message consumer group referencing a missing Route | Rejected as a validation error, even though the underlying lookup is a "not found" at the data layer. |
| Consumer group name collision | Rejected as a conflict. |
| Consumer group quota exceeded (either cloud) | Rejected as a limit-exceeded error. |
| Mismatched parent relation on get/delete | A consumer group whose stored relation does not point back to the group ID in the request path is treated as not found, even though the record itself exists — this guards against guessing another group's consumer-group ID. |
| DR write-blocking | Consumer-group create and delete are configuration writes, not allowlisted live-messaging writes, so they are blocked during Core DR and (region-scoped) Message-Flow DR the same way group, rule, and route writes are; reads (get/list) remain available. See [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md). |
| Credential expiry mid-consumption | Purely client-pull based: nothing server-side notifies or re-pushes credentials; the next downstream call simply fails authentication until the application re-requests credentials. |
| Azure session-token cache vs. out-of-band key rotation | If the Event Hub namespace's listen key is rotated directly in Azure outside the IoT platform, a still-"fresh" cached session token derived from the old key could be handed out again until its cached expiry passes — the cache has no hook tied to out-of-band Azure key rotation. Flagged for QA verification rather than confirmed as a failure in practice. |
| AWS consumer group with no backing cloud resource | Accepted as a known platform behavior: correctness depends entirely on the application using the exact registered name in its shared-subscription topic filter; there is nothing on the AWS side to reconcile against if the application gets the name wrong. |
| No rollback for consumer-group or access-key operations | Accepted as a known gap relative to other resources (Groups, Rules, Routes), which do record compensating steps. |

## Application Message Consumption QA Considerations

### Application Message Consumption Positive Scenarios

- Request Access Keys for an AWS SQS-delivery group with `type=Default` and verify the access key, secret key, session token, and 1-hour expiry; repeat for an Azure group with `type=Default` and verify the session token and namespace; then repeat Azure with `type=ConnectionString` and verify the connection string shape.
- Request Access Keys twice in quick succession for the same group and verify the second response reuses the cached credential set (same values) rather than minting a new one.
- Create an AWS consumer group and verify only the record and relation are created (no AWS-side resource); create an Azure device-message consumer group against an existing Route and verify both the database record and the real Azure consumer group exist.
- Create an Azure platform-event consumer group for each of Lifecycle, Twin, and Error, and verify each attaches to the correct platform Event Hub endpoint.
- List and get consumer groups through both the current and legacy route families and verify each only returns consumer groups created through its own family.
- Delete an Azure consumer group and verify the live Azure consumer group is removed before the database record disappears.

### Application Message Consumption Negative Scenarios

- Request Access Keys with `mode=tomorrow`, `mode=primary1`, or any value containing digits; expect the validation error listing allowed values.
- Request Access Keys for a Topics-delivery AWS group; expect a not-supported rejection.
- POST Access Keys with a missing or non-GUID group ID in the body.
- Create a consumer group with a name over 10 characters, a name starting or ending with a non-alphanumeric character, or (Azure) a name containing the platform default consumer-group name.
- Create an Azure consumer group with both a Route ID and an event type, or with neither.
- Create a device-message Azure consumer group against a Route ID that does not exist.
- Create a duplicate-named consumer group in the same group/route.
- Get or delete a consumer group ID that exists but belongs to a different parent group than the one in the request path.

### Application Message Consumption Boundary Scenarios

- The 2nd and 3rd AWS consumer group in a group (default quota 2), and the same against a group with a raised quota override.
- The 5th and 6th Azure consumer group on the same Route, and the 5th and 6th platform-event consumer group of the same event type on the same group.
- Access Keys requested exactly at, just before, and just after the 30-minute cache-reuse boundary relative to the cached credential's expiry.
- List page sizes of 0, 1, 100, and 101 for consumer groups.

### Application Message Consumption Integration and Asynchronous Scenarios

- Simulate DR failover: confirm Access Keys for the AWS group's home region switch from being served/cached normally (active region) to being issued fresh and never cached (inactive region) once the region is no longer active, and that `usePrimary` reflects the region's DR state rather than which credentials were actually returned.
- After failback, request Access Keys with `mode=secondary` to drain any pending secondary-region messages, and verify fresh, uncached secondary-region credentials are returned without disturbing the primary region's cached credentials.
- Force an AWS consumer-group create to be followed by a simulated downstream failure and confirm there is no compensation — the record may be left in whatever partial state the failure produced.
- Force an Azure consumer-group delete to fail after the Azure Event Hub consumer group is removed but before the database record is deleted, and confirm the orphaned record remains (no rollback).
- Verify consumer-group records replicate to the paired DR region through the Disaster Resource Manager the same way other Core Resource Store entities do.
- Turn on Core DR and Message-Flow DR and verify consumer-group create/delete are blocked (403) while get/list remain available, consistent with other configuration-write endpoints.

### Application Message Consumption Regression Hotspots

- The asymmetry between AWS consumer groups (logical record only) and Azure consumer groups (real cloud resource) — tests or tooling written against one cloud's behavior can give false confidence about the other.
- The Azure platform-event consumer-group quota, which must paginate through a relation bucket shared with device-message consumer groups and filter by event type — a page boundary landing in the middle of mixed event types is a likely place for undercounting.
- `usePrimary` describing DR region state rather than which credential set was returned — easy to misinterpret in client code or test assertions.
- The legacy Access Keys endpoint silently dropping the primary/secondary indicator, which could mask a DR-mode issue from callers still using that endpoint.
- No rollback for consumer groups or Access Keys cache writes, unlike every other orchestrated resource in the platform.
- The region-scoped (rather than group-scoped) consumer-group name-uniqueness index, which depends on the generated name's group-ID prefix to behave as a per-group check.

## Related Knowledge Base Documents

- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md)
- [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md)
- [Azure Routes and Event Hubs (F09)](./feature-azure-routes-event-hubs.md)
- [Disaster Recovery and Regional Failover (F18)](./feature-disaster-recovery-regional-failover.md)
- [Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)
- [Resource Authorization and IAM Migration](./feature-resource-authorization.md)
