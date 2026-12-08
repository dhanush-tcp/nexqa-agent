---
id: feature-device-connectivity-mqtt-access
title: Trimble IoT Device Connectivity and MQTT Access Control
category: feature
domain: security
services:
  - Custom Authorizer
  - IoT Control Plane API
  - Rollback Handler
  - System Topic Message Processor
  - Error Handler
  - Replay Event Processor
status: draft
last_updated: 2026-12-05
tags:
  - mqtt
  - x509
  - mtls
  - custom-authorizer
  - open-policy
  - custom-policy
  - shared-subscriptions
  - region-binding
  - multi-group
---

# Trimble IoT Device Connectivity and MQTT Access Control

## Device Connectivity and MQTT Access Overview and Scope

Device Connectivity and MQTT Access Control decides who can connect to the IoT broker and which MQTT topics they can publish to, subscribe to, and receive from. It covers two kinds of client: field **devices** and consuming **applications**.

- **AWS:** Devices connect either with X.509 mutual TLS (mTLS) or with a TID token that the **Custom Authorizer** validates. Applications connect only with TID tokens through the Custom Authorizer. Topic access comes from the group's open policy, an optional per-device custom policy, and policies that the Custom Authorizer generates when the client connects.
- **Azure:** Devices authenticate natively to Azure IoT Hub with a self-signed X.509 certificate registered by thumbprint at activation. The Custom Authorizer, open policy, and custom policy don't apply. Group open-policy and device custom-policy operations on Azure resources return **405**. Each device can hold at most **5 simultaneous topic subscriptions**, a hard IoT Hub limit (see [Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)).
- **Regions:** Applies in every IoT region. The Custom Authorizer binds each token connection to the region of the target device or group.
- **Exclusions:** How certificates are issued and rotated is covered in [Bootstrap Provisioning and Certificate Rotation](./feature-bootstrap-certificate-rotation.md). Publish features such as QoS, retain, and MQTT 5 properties are covered in [Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md). Telemetry topics created by rules are covered in [AWS Message Routing Rules](./feature-aws-message-routing-rules.md).

## Device Connectivity and MQTT Access Actors and Dependencies

| Actor / Service / Feature | Role in Device Connectivity and MQTT Access | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Field device | Connects with an X.509 certificate or a TID device token, then publishes and subscribes within its granted topics. | Not applicable. |
| Consuming application | Connects with a TID application token for a specific group and receives lifecycle, shadow, error, replay, and telemetry topics. | Not applicable. |
| Custom Authorizer | Validates the token, applies region binding, checks permissions for applications, and returns the connection's MQTT policies. | All token-based connections are denied (fail-closed). X.509 connections aren't affected. |
| TID (token-signing keys) | Provides the public keys the Custom Authorizer uses to verify token signatures. | Token connections are denied. |
| IAM / Profiles-Authz | Answers application permission checks (see [Resource Authorization](./feature-resource-authorization.md)). | Application connections are denied. |
| AWS IoT Core | Authenticates X.509 clients, enforces the policies, and applies the refresh and disconnect intervals returned by the Custom Authorizer. | No connectivity. |
| Azure IoT Hub | Authenticates Azure devices by certificate thumbprint. | Azure devices can't connect. |
| IoT Control Plane API | Manages the group open policy and the per-device custom policy. | Policy changes can't be made, and existing access stays as it is. |
| Rollback Handler | Runs compensating steps when a policy-change workflow fails part-way. | A failed policy change can leave the cloud and the database out of step. |
| [F01 Device Group Lifecycle](./feature-device-group-lifecycle.md) | Creates the group policy (open by default) and decides whether delivery uses MQTT topics. | No group policy, so devices have no topic access. |
| [F02 Device Activation](./feature-device-activation-lifecycle.md) | Registers the certificate and thing, and records group membership, including multi-group membership. | Devices can't connect, or don't get the policy union. |
| [F03 Resource Authorization](./feature-resource-authorization.md) | Authorizes policy operations made through the API. | Over-grants or blocks policy changes. |

## Device Connectivity and MQTT Access Functional Capabilities

- **Device connect with X.509 mTLS** (Synchronous at connect, AWS and Azure): the broker validates the registered certificate. On AWS, topic access comes from the policies attached to the device's group and to the device's certificate.
- **Device connect with a TID device token** (Synchronous at connect, AWS only): the Custom Authorizer returns the group policies, plus a shared platform shadow policy.
- **Application connect with a TID application token** (Synchronous at connect, AWS only): the Custom Authorizer checks the application's permission on the group and returns a policy built from the group's consumer groups and rules.
- **Region binding** (Synchronous at connect, AWS only): the endpoint host the client connects to must belong to the same region as the target device or group.
- **Multi-group policy union** (Synchronous at connect, AWS only, controlled by a feature flag): a device token connection receives the policies of every group the device belongs to.
- **Get group open policy** (Synchronous, AWS only): returns whether the group's open topic access is enabled.
- **Update group open policy** (Synchronous, AWS only): turns open topic access on or off by replacing the group policy. Creating or deleting an open policy as a separate operation isn't implemented.
- **Create or update a device custom policy** (Synchronous, AWS only): grants a device extra publish and subscribe topics under its group's topic namespace.
- **Get or delete a device custom policy** (Synchronous, AWS only).

## Device Connectivity and MQTT Access Business Rules, Limits, and State Transitions

### Group Open Policy Rules

- Every AWS group is created with the open policy **enabled**.
- **Open policy enabled:** devices can publish, subscribe to, and receive any topic under the group's own namespace (`{groupId}/*`), and can publish retained messages there. They can also subscribe to and receive the group's platform-events namespace, and use their own OTA job and stream topics.
- **Open policy disabled:** devices keep only their OTA job and stream topics. All other topic access must come from a device custom policy.
- Updating to the value the group already has makes no change and returns the current state.
- Reading the open policy of a group that doesn't exist returns not found. Updating the open policy of a group that doesn't exist returns a validation error (400).

### Device Custom Policy Rules

- A custom policy can be created only when the device's group has the open policy **disabled**. If the open policy is enabled, the request is rejected with a validation error.
- At least one publish topic or one subscribe topic is required. Topic values can't be empty, and duplicates within publish or within subscribe aren't allowed (case-insensitive).
- Each topic level may contain letters, digits, `-`, `_`, `:`, and the AWS wildcards `*` and `?`. Subscribe topics may also use `+` and `#`, but `#` only as the last level. A whole level may instead be an AWS policy variable such as the client-ID variable. Platform documentation states that in custom policies `+` and `#` are treated as literal characters with no MQTT wildcard meaning, and that `*` (any characters) and `?` (single character) should be used to describe multiple topic suffixes `[Requires Clarification: whether a subscribe topic containing '+' or '#' grants wildcard matching or only the literal topic, since validation accepts them]`.
- Every topic is placed under the group's namespace (`{groupId}/…`). Publish topics also get retained-publish permission. Receive is always granted on `{groupId}/*`.
- If the generated policy is 2048 characters or longer, the request is rejected with 400 ("too many topics").
- The first save creates the device's policy and attaches it to the device's certificate. Later saves create a new policy version, make it the default, and remove inactive versions.
- Deleting when no custom policy is attached returns a validation error.
- When the multi-group feature flag is on, a device that belongs to more than one group can't have its custom policy changed. A device that has a custom policy can't be added to a second group (see [F02](./feature-device-activation-lifecycle.md)).

### Custom Authorizer Connection Rules

| Rule | Device Token Flow | Application Token Flow |
| --- | --- | --- |
| Target identifier in the MQTT username | Device identifier | Group identifier |
| Token validation | Signature verified against TID keys. Audience isn't checked. | Same |
| Identity check | Token identity type must be device, and the token subject must equal the device identifier. | Token identity type must be application. |
| Resource check | Device must exist as a device and have at least one group association. | Group must exist and have at least one consumer group. |
| Permission check | None (identity match only). | IAM-origin groups need Consume on Events. Profiles-origin groups need Read on the group in Authz. |
| Policies returned | Shared shadow policy plus the group policy (all groups when multi-group is on). | Connect, plus receive and shared-subscription subscribe on the group's delivery topics. |

- **Fail-closed:** a missing username or password, an unknown identity type, a region mismatch, an invalid token, a missing group policy, or any internal error returns a deny-all policy.
- **The password** carries the TID token. Base64-encoded and raw tokens are both accepted. `[Requires Clarification: exact username format and authorizer name clients must use]`
- **Region binding:** the zone (us, eu, ap) is taken from the TLS server name the client connects to and compared with the region recorded for the target device or group. If no zone appears in the server name, as in some lower environments, the check is **skipped**. A target with no record or no region is denied.

### Application Topic Access Rules

- An application can receive messages on the group's lifecycle, shadow, error, and replay-telemetry topics, and on one telemetry topic per rule in the group (named after the rule).
- An application can subscribe **only through shared subscriptions** named after one of the group's consumer groups. A direct subscription to the same topics isn't granted.
- Applications aren't granted publish access through the token flow.
- Consumer groups per group default to **2**, and shared subscriptions per group to **100** (see [Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)).

## Device Connectivity and MQTT Access End-to-End Workflows

### Device Connectivity Workflow: X.509 Device Connect

1. The device is activated (see [F02](./feature-device-activation-lifecycle.md)) and holds its certificate.
2. **AWS:** the device opens an mTLS connection to its group's AWS IoT endpoint. AWS IoT Core checks that the certificate is registered and active, then applies the group policy and shared shadow policy inherited through group membership, plus any custom policy on the certificate.
3. **Azure:** the device connects to its group's IoT Hub. IoT Hub matches the certificate thumbprint registered at activation.
4. Connection and subscription lifecycle events are delivered asynchronously to the group's consumers (on AWS by the System Topic Message Processor). See [Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).

### Device Connectivity Workflow: Device Token Connect (AWS)

1. The device gets a TID device token and connects to the AWS IoT endpoint, putting its device identifier in the username and the token in the password.
2. The Custom Authorizer verifies the token signature and confirms that the identity type is device.
3. Region binding compares the endpoint's zone with the device's region.
4. The device record must exist, the token subject must equal the device identifier, and at least one group association must exist.
5. With multi-group off, only the first associated group's policy is returned. With multi-group on, every group's policy is returned. The shared shadow policy is always included.
6. AWS IoT Core accepts the connection with the combined policies and re-authorizes it when the refresh interval elapses.
- **Difference from X.509:** a device custom policy is attached to the certificate, so a device connecting with a token **doesn't** get its custom policy topics.

### Device Connectivity Workflow: Application Token Connect (AWS)

1. The application gets a TID application token and connects, putting the group identifier in the username.
2. The Custom Authorizer verifies the token and checks region binding against the group's region.
3. Permission check: IAM-origin groups (including any group when the deployment is IAM-origin) need Consume on Events in IAM. Profiles-origin groups need Read on the group in Authz. The Profiles lookup fallback in [F03](./feature-resource-authorization.md) doesn't apply here.
4. The group, its consumer groups, and its rules are loaded. A group with no consumer group is denied.
5. The returned policy allows connect, receive on the group's delivery topics, and shared-subscription subscribe for each consumer group.
6. The application gets messages published asynchronously by background services: lifecycle and shadow (System Topic Message Processor), errors (Error Handler), replay (Replay Event Processor), and telemetry (rules, see [F08](./feature-aws-message-routing-rules.md)).

### Device Connectivity Workflow: Disable Group Open Policy and Add a Custom Policy (AWS)

1. An authorized caller sets the group's open policy to disabled ([F03](./feature-resource-authorization.md): Update on Groups).
2. The API detaches and deletes the old group policy, creates the new restricted policy, attaches it, and saves the new state. The caller gets the result synchronously.
3. Devices now have only their OTA topics. An authorized caller saves a custom policy for a device (Update on Devices).
4. The API validates the topics, builds the policy under the group namespace, checks the length limit, creates the policy (or a new version), attaches it to the certificate, and saves it.
5. **On failure:** completed steps are compensated in reverse order (for example, the new policy is deleted or the old one is re-created and re-attached). See [Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).
- **Azure:** both operations return 405.

## Device Connectivity and MQTT Access Failure Handling, Rollback, and Disaster Recovery Behaviour

- **Custom Authorizer:** every failure returns a deny-all policy. Nothing is retried and nothing is dead-lettered. The client sees the connection refused.
- **Open policy update:** a multi-step workflow. If a step fails, compensation restores the previous group policy. The step that saves the database record is the last step, so a failure there triggers compensation of the cloud steps.
- **Custom policy update:** compensation deletes a newly created policy, detaches a newly attached one, or restores the previous default version. The database-save step itself has no reverse action. `[Requires Clarification: expected state if compensation itself fails]`
- **Dead-letter handling:** compensation that keeps failing goes to the rollback dead-letter queue (see [Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)).
- **Disaster recovery:** open-policy and custom-policy changes aren't on the DR write allowlist and return **403** during DR. Existing connections and topic access continue. See [Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md).

## Device Connectivity and MQTT Access Runtime and Environment Behaviour

- **Synchronous:** connection authorization and policy management finish within the call. Lifecycle and subscription notifications reach consumers asynchronously and may arrive more than once (at-least-once delivery).
- **Token session lifetime:** the Custom Authorizer returns a refresh interval and a forced-disconnect interval to AWS IoT Core. The code defaults are 10 seconds each, and the deployed values come from configuration. `[Requires Clarification: production refresh and disconnect intervals]`
- **Feature flag:** the multi-group policy union is controlled by a feature flag that each Custom Authorizer instance reads once and caches. A flag change takes effect only when instances are recycled. `[Requires Clarification: per-environment multi-group flag state]`
- **No authorization caching:** each connection looks up the IoT stores again and calls IAM or Authz again.
- **Policy propagation:** during an open-policy update the group briefly has no policy attached, between the detach and the re-attach. `[Requires Clarification: whether connected devices are denied during this window]`
- **Connect scope:** the application-flow policy allows connecting with any client identifier.
- **Throttling:** `[Requires Clarification: Custom Authorizer concurrency, timeout, and IAM/Authz rate limits under connection storms]`

## Device Connectivity and MQTT Access QA Considerations

### Device Connectivity and MQTT Access Positive Scenarios

- An X.509 device in an open-policy group publishes to and subscribes to `{groupId}/anything` and receives retained messages there.
- A device token connection succeeds when the subject matches the device and the endpoint zone matches the device's region.
- An application with a consumer group receives lifecycle, shadow, error, and replay messages through a shared subscription.
- With the open policy disabled, a custom policy lets the device publish only to the listed topics.
- An Azure device connects with its registered certificate and subscribes to up to 5 topics.

### Device Connectivity and MQTT Access Negative Scenarios

- A device token whose subject is a different device is denied. An application token whose identity type isn't application is denied.
- An expired or wrongly signed token, or an empty password, is denied with a deny-all policy.
- A token for an EU device used against the US endpoint is denied.
- An application using a group with no consumer group is denied. An application subscribing directly (not through a shared subscription) is refused.
- A custom policy on an open-policy group, with duplicate topics, with a `#` that isn't the last level, or with an empty topic list, returns 400.
- Open-policy or custom-policy operations on Azure resources return 405. Deleting a custom policy that doesn't exist returns 400.

### Device Connectivity and MQTT Access Boundary Scenarios

- A custom policy just under and just at 2048 characters (the second is rejected).
- A sixth simultaneous subscription on an Azure device.
- Shared subscriptions beyond 100 per group, and consumer groups beyond the per-group limit.
- An application's telemetry topics after a rule is added or removed (the change applies at the next connection or refresh).

### Device Connectivity and MQTT Access Integration and Asynchronous Scenarios

- Multi-group flag on: a token-connected device can use the topics of both groups. Flag off: only the first group's topics.
- IAM-origin versus Profiles-origin application permission (Consume on Events versus Read in Authz).
- Disable the open policy while devices are connected, then observe access after the policy refreshes.
- Lifecycle and subscription events reach the consumers after each connect and disconnect.

### Device Connectivity and MQTT Access Regression Hotspots

- Token-connected devices don't get their custom policy, because custom policies are attached only to certificates.
- Region binding matches zone text in the server name and is skipped when no zone appears. Custom domains could be mis-detected.
- The device token flow doesn't check the device's active state or IAM permission; only identity match and group association. `[Requires Clarification: whether inactive devices must be denied on the token flow]`
- Rule display-name changes alter applications' telemetry topic grants.

## Device Connectivity and MQTT Access Items Requiring Clarification

- `[Requires Clarification: exact MQTT username format and authorizer name clients must use]`
- `[Requires Clarification: production refresh and disconnect intervals returned by the Custom Authorizer]`
- `[Requires Clarification: per-environment multi-group flag state]`
- `[Requires Clarification: whether connected devices are denied while an open-policy update briefly leaves the group without a policy]`
- `[Requires Clarification: expected state when policy-workflow compensation fails]`
- `[Requires Clarification: Custom Authorizer concurrency, timeout, and IAM/Authz rate limits]`
- `[Requires Clarification: whether inactive devices must be denied on the token flow]`
- `[Requires Clarification: whether token-connected devices are expected to receive custom policy topics]`
- `[Requires Clarification: whether skipping region binding when no zone is detected is acceptable in production]`
- `[Requires Clarification: what the shared platform shadow policy grants]`

## Related Knowledge Base Documents

- [Authentication and Authorization](../foundation/authentication-and-authorization.md)
- [Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [Services and Components](../foundation/services-and-components.md)
- [Platform Dependencies](../foundation/platform-dependencies.md)
- [Resource Authorization and IAM Migration](./feature-resource-authorization.md)
- [Device Group Lifecycle and Delivery Topology](./feature-device-group-lifecycle.md)
- [Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)
- [Bootstrap Provisioning and Certificate Rotation](./feature-bootstrap-certificate-rotation.md)
- [Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md)
- [AWS Message Routing Rules](./feature-aws-message-routing-rules.md)
