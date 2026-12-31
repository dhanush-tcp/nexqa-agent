---
id: service-custom-authorizer
title: Trimble IoT Custom Authorizer Service Integration Contract
category: service
domain: iot
services:
  - Custom Authorizer
status: draft
last_updated: 2026-12-28
tags:
  - custom-authorizer
  - mqtt
  - aws-iot-core
  - tid
  - iam
  - authz
  - region-binding
  - multi-group
  - fail-closed
---

# Trimble IoT Custom Authorizer Service Integration Contract

## Custom Authorizer Service Overview and Ownership

The Custom Authorizer is an **AWS Lambda function written in Python**. It lives in the `iot-bg-services` repository, alongside the other IoT background processors. Unlike most of the other background processors cataloged in [Services and Components](../foundation/services-and-components.md), it has no queue, stream, or scheduled trigger: AWS IoT Core invokes it synchronously, in the connection path, every time a client attempts a token-based MQTT or HTTP connection.

This service has two owning features:

- [Device Connectivity and MQTT Access Control (F04)](../features/feature-device-connectivity-mqtt-access.md): the Custom Authorizer is the component that authenticates and authorizes every AWS token-based device and application connection, region-binds the connection, and returns the MQTT policy that AWS IoT Core enforces for the session.
- [Resource Authorization and IAM Migration (F03)](../features/feature-resource-authorization.md): for application connections, the Custom Authorizer reuses the same IAM-origin/Profiles-origin permission model that the IoT Control Plane API uses for HTTP requests, calling the same IAM and legacy Authz permission-check services.

In plain terms, the Custom Authorizer is the gatekeeper for every AWS IoT Core connection that identifies itself with a Trimble Identity (TID) bearer token rather than an X.509 client certificate. It decides, on every connect (and on every periodic re-authorization AWS IoT Core performs while the connection stays open), whether the caller is a legitimate device or application, whether the connection is reaching the correct region, whether the caller is permitted to use the target device or group, and exactly which MQTT topics the resulting session may connect to, publish to, subscribe to, and receive on. It never authenticates X.509 mTLS connections, and on Azure it is not used at all.

## Custom Authorizer Trigger Contract

- **Trigger source:** An AWS IoT Core custom authentication request, invoked directly by AWS IoT Core as part of its device/application gateway authentication flow. There is no queue, stream, or event bus between the client connection attempt and this Lambda; AWS IoT Core calls the Lambda inline and blocks the connection (or re-authorization) on its response.
- **Delivery model:** Single-invocation, synchronous, request/response. Each MQTT connect attempt, and each subsequent periodic re-authorization that AWS IoT Core performs while the session is open, is a separate, independent invocation. There is no batching, no partial-batch-failure reporting, and no ordering guarantee or requirement across invocations, because each invocation evaluates one connection attempt in isolation.
- **Payload shape (functional):** The invocation event describes either an MQTT connection or an HTTP-based connection:
  - **MQTT connection:** carries a username containing the target identifier (a device identifier or a group identifier, read as a query-style parameter on the username) and a password carrying the caller's TID bearer token (accepted either base64-encoded or as plain text).
  - **HTTP-based connection:** carries an `Authorization` header with the bearer token, a required client-identifier header, and either a group identifier or a device identifier header naming the target.
  - The event also carries the TLS server name the client connected to (used for region binding) and a connection identifier used only for logging.
  - If neither a usable token nor a usable target identifier can be extracted from the event, the invocation is treated as a failure and denied.

## Custom Authorizer Upstream Dependencies

- **AWS IoT Core** is the sole producer of the trigger. It invokes the Custom Authorizer whenever a client (device or application) attempts to connect using TID-token-based credentials instead of an X.509 client certificate, and again on each periodic re-authorization while the connection remains open.
- **The trigger does not fire** for X.509 mutual-TLS connections (those are authenticated directly by AWS IoT Core against the registered certificate) and does not fire at all on Azure, where devices authenticate natively to Azure IoT Hub by certificate thumbprint. See [Device Connectivity and MQTT Access Control](../features/feature-device-connectivity-mqtt-access.md).
- **Preconditions for the trigger to arrive:** the client must present credentials in the MQTT username/password fields or the expected HTTP headers; AWS IoT Core itself decides, based on how the client connects, whether to invoke a custom authorizer at all. Devices and applications that never attempt a token-based connection never reach this service.
- **Within a single invocation**, the Custom Authorizer itself depends on:
  - **Trimble Identity (TID)**, to supply the JSON Web Key Set used to verify the bearer token's signature. See [Authentication and Authorization](../foundation/authentication-and-authorization.md) and [Platform Dependencies](../foundation/platform-dependencies.md).
  - **Trimble IAM**, to answer the application permission check for IAM-origin groups, and to supply the service's own machine-to-machine access token used to call IAM.
  - **Legacy Profiles/Authz**, to answer the application permission check for Profiles-origin groups.
  - **IoT data stores** (the core resource store and the relations store described in [Platform Dependencies](../foundation/platform-dependencies.md)) for device/group lookups, region attributes, device-to-group relations, consumer-group relations, and rule relations.
  - **Configuration parameters** resolved through the platform's parameter store at invocation or cold-start time: the IAM permission identifiers, the multi-group delivery flag, the IAM-origin deployment flag, and connection session timing values.

## Custom Authorizer Processing Steps

The Custom Authorizer runs one of two distinct flows depending on whether the token identifies a device or an application. Both flows share the same entry sequence:

1. Extract the bearer token and the target identifier (device identifier or group identifier) from the MQTT username/password or the HTTP headers. If either is missing, the connection is denied.
2. Determine whether the token identifies a **device** or an **application** from a claim inside the token. If the identity type is anything else (or cannot be determined), the connection is denied.
3. **Region binding** (applies to both flows): extract the region zone from the TLS server name the client connected to. If no recognizable zone appears in the server name (expected in some lower environments), region binding is skipped for that invocation. Otherwise, the target device's or group's recorded region is looked up, and the connection is denied if the record is missing, the record has no region recorded, or the recorded region does not match the zone the client connected to.
4. Delegate to the device flow or the application flow based on the identity type determined in step 2.

**Device flow:**

5. Confirm the target identifier resolves to an existing device record of the correct resource type; deny otherwise.
6. Confirm the token's own subject claim equals the target device identifier (self-identity match); a token for a different device, or any non-device token, is denied.
7. Look up the device's device-to-group relations. A device with no group relation is denied.
8. Resolve which group(s) the session's policy should cover: if the multi-group delivery flag is enabled, every related group is included; otherwise only the first related group is used. See the Multi-Region, Multi-Group, and DR Behavior section below.
9. Retrieve the AWS IoT policy documents by name: a shared device-shadow policy plus one policy per resolved group (the policy name is expected to match the group identifier). If any expected policy document cannot be retrieved, the connection is denied.
10. Return the combined policy documents as the session's MQTT policy.

**Application flow:**

5. Check the caller's permission on the target group. The permission authority used depends on whether the group is IAM-origin or Profiles-origin, resolved the same way as in [Resource Authorization](../features/feature-resource-authorization.md): IAM-origin groups (including every group when the deployment is configured as IAM-origin) are checked against IAM; all other groups are checked against legacy Authz. A denial from either authority denies the connection.
6. Load the group record, its consumer groups, and its rules. A group that cannot be found, or that has no consumer groups, is denied.
7. Build the session's policy documents in-memory: a common policy granting connect and receive access on the group's lifecycle, shadow, error, and replay-telemetry topics plus one receive topic per rule, and one subscribe policy per consumer group granting shared-subscription access to the same topic set.
8. Return the generated policy documents as the session's MQTT policy.

Any unhandled exception at any step in either flow is caught and treated as a failure, resulting in a deny-all response rather than letting the error propagate.

## Custom Authorizer Downstream Outputs and Side Effects

- **No data store writes.** The Custom Authorizer is read-only with respect to every store it consults (device/group records, relations, permissions). It owns no persisted fields, tables, or collections, and leaves no row, item, or record behind after it runs.
- **No messages or events emitted.** It does not publish to a queue, topic, or event bus, and no other service consumes output from this Lambda. Its only output is the authorization response returned synchronously to AWS IoT Core for that single invocation.
- **The authorization response itself** is the sole side effect: it tells AWS IoT Core whether the connection is authenticated, the forced-disconnect and re-authorization interval AWS IoT Core should apply to the session, a randomly generated per-invocation principal identifier, and the MQTT policy document(s) (Connect, Subscribe, and Receive statements) that AWS IoT Core attaches to and enforces on the resulting session.
- **Logging only observable trace.** Invocation details (identity type, target identifier, deny reasons) are written to the Lambda's CloudWatch Logs; there is no other audit trail specific to this service.

## Custom Authorizer Failure, Retry, and Dead-Letter Behavior

- **Fail-closed on every failure path.** An unparseable or missing token, a missing target identifier, an unrecognized identity type, a region mismatch, a device or group that cannot be found, a permission denial, a missing underlying AWS IoT policy, a missing consumer group, or any unhandled internal exception all produce the same outcome: a deny-all policy document (denying Connect, Subscribe, and Receive) returned as an unauthenticated response. The client's connection attempt is refused by AWS IoT Core.
- **No retry.** There is no retry logic inside the Lambda and no automatic re-invocation by AWS IoT Core for a denied connection; the client must retry the connection attempt itself.
- **No dead-letter pair.** This service has no paired dead-letter queue, table, or processor, and none is applicable to its runtime model: it is invoked synchronously per connection attempt, with no queue in front of it to redrive failed invocations into. A QA engineer should not expect to find a dead-letter entry for a denied connection anywhere; the only observable outcome of a failure is the refused connection itself (and the corresponding log entry).
- **No self-healing or reconciliation logic.** A transient upstream failure (for example, a momentarily unavailable permission-check call) is not distinguished from a hard denial; both deny the connection on that attempt. The client's own reconnect behavior is what recovers the session once the transient condition clears.
- **Partial-batch / poison-message behavior is not applicable**, because invocations are never batched.

## Custom Authorizer Idempotency and Ordering

- **Idempotent by design.** Because the service performs no writes and holds no invocation-scoped state beyond the current request, reprocessing (re-invoking) the authorizer for the same connection attempt with the same inputs produces the same decision and the same policy content, with one exception: the randomly generated principal identifier differs on every invocation, which is expected and does not affect the authorization decision itself.
- **Ordering is not meaningful across invocations.** Each MQTT connect attempt or periodic re-authorization is evaluated independently; there is no shared mutable state across connection attempts for different clients, and no sequence in which invocations must occur relative to one another.
- **One process-lifetime exception:** the multi-group delivery flag is read from the platform parameter store once per warm Lambda execution environment and cached in that environment's memory for the life of that environment. A flag change does not retroactively affect invocations already being served by a warm environment; it only takes effect once a new (cold) execution environment picks it up. This mirrors the same caching behavior described in [Device Connectivity and MQTT Access Control](../features/feature-device-connectivity-mqtt-access.md). No other authorization result (including the IAM-origin/Profiles-origin determination) is cached; every invocation re-evaluates it from the stores.

## Custom Authorizer State Owned and Observable

- **No authoritative state.** This service does not own any field, table, or collection in any store; it is a pure decision function over state owned by other services (the core resource store's device/group/region records, the relations store's group/consumer-group/rule relations, and the IAM-group registry used to resolve IAM-origin versus Profiles-origin).
- **How a QA engineer can verify success or failure without source access:**
  - The most direct signal is the MQTT (or HTTP-based) client connection outcome itself: a successful token-based connection versus a connection refused at the broker.
  - AWS IoT Core's own connection and subscription lifecycle events (delivered asynchronously and fanned out by the System Topic Message Processor; see [Services and Components](../foundation/services-and-components.md)) reflect whether a connection was actually established.
  - CloudWatch Logs for the Custom Authorizer Lambda record the identity type, target identifier, and the specific reason for a denial (for example, a region mismatch, a missing device-group relation, or a failed permission check), which is the primary way to distinguish one failure cause from another.
  - For an authorized connection, the effective MQTT topic access the client actually has can be cross-checked against the expectations in [Device Connectivity and MQTT Access Control](../features/feature-device-connectivity-mqtt-access.md) (for example, whether a multi-group device received the union of its groups' topics).

## Custom Authorizer Multi-Region, Multi-Group, and DR Behavior

- **Region binding:** every invocation (both device and application flows) compares the region zone embedded in the TLS server name the client connected to against the recorded region of the target device or group. A mismatch denies the connection. When the server name carries no recognizable zone text (observed in some lower environments), the check is skipped rather than denied, which means region binding is not uniformly enforced across every environment. See the related QA note on this behavior in [Device Connectivity and MQTT Access Control](../features/feature-device-connectivity-mqtt-access.md).
- **Multi-group policy union:** for the device flow only, whether a multi-group device's token-based connection receives the policies of every group it belongs to (instead of only its first associated group) is controlled by the multi-group delivery flag described above. The application flow does not have a multi-group concept; an application connection is always scoped to the single group named in its credentials.
- **Disaster recovery:** no Replication-Mode-aware or DR-specific branching was found in this service's logic; the Custom Authorizer's decision does not change based on whether the paired region is in a DR state. `[Requires Clarification: whether the Custom Authorizer is expected to behave differently (for example, deny all connections or switch region-binding behavior) during a DR failover or while the paired region's Disaster Resource Manager is replicating, since no such branching is implemented]`.

## Custom Authorizer Related Knowledge Base Documents

- [Device Connectivity and MQTT Access Control](../features/feature-device-connectivity-mqtt-access.md)
- [Resource Authorization and IAM Migration](../features/feature-resource-authorization.md)
- [Authentication and Authorization](../foundation/authentication-and-authorization.md)
- [Platform Dependencies](../foundation/platform-dependencies.md)
- [Services and Components](../foundation/services-and-components.md)
- [Background Service Knowledge Index](./README.md)
