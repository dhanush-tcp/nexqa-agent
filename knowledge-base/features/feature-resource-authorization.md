---
id: feature-resource-authorization
title: Trimble IoT Resource Authorization and IAM Migration
category: feature
domain: security
services:
  - IoT Control Plane API
  - Bootstrap Certificate API
  - Custom Authorizer
  - Events Listener
  - Disaster Resource Manager
status: draft
last_updated: 2026-12-05
tags:
  - authorization
  - iam
  - profiles
  - authz
  - migration
  - account-level-authorization
  - privileged-callers
  - multi-group
  - security
---

# Trimble IoT Resource Authorization and IAM Migration

## Resource Authorization Overview and Scope

Resource Authorization decides whether a caller holding a Trimble Identity (TID) token may perform an action (read, activate, update, delete, publish, and so on) on a Device Group or Device through the IoT Control Plane API. This document builds on the trust-boundary model in [Authentication and Authorization](../foundation/authentication-and-authorization.md) and adds the per-request decision flows, the privileged callers, and the QA scenarios.

- **Cloud scope:** Cloud-agnostic. The same decision logic runs for AWS and Azure groups and devices because the decision depends on the resource's **origin** (IAM or legacy Profiles), not on the cloud.
- **Regions:** Applies in every region the IoT Control Plane API serves. Region binding for MQTT is covered in [Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md).
- **Origin model:** A group is treated as **IAM-origin** when it appears in the IoT platform's IAM-group registry, or when the whole deployment is configured as IAM-origin. Every other group is **Profiles-origin** and is authorized by legacy Profiles/Authz.
- **Exclusions:** MQTT connection authorization by the Custom Authorizer is covered in [Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md). How the Bootstrap Certificate API authenticates devices with device-signed tokens is covered in [Bootstrap Provisioning and Certificate Rotation](./feature-bootstrap-certificate-rotation.md).

## Resource Authorization Actors and Dependencies

| Actor / Service / Feature | Role in Resource Authorization | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Upstream API gateway | Expected to validate the TID token's signature and expiry before requests reach the IoT Control Plane API. | The API reads token claims without checking the signature, so forged or expired tokens could get through. `[Requires Clarification: gateway JWT enforcement per environment]` |
| Trimble Identity (TID) | Issues the user, application, and device tokens. The API reads the subject, authorized-party, identity-type, and issuer claims. | Callers can't get tokens. A token whose issuer doesn't match the configured issuer is rejected with 403. |
| Trimble IAM | Answers permission checks on a group, an account, or the IoT application. Supplies a device's current account for account-level checks. | Authorization fails for IAM-origin resources. IAM throttling is returned to the caller as 429. |
| Profiles / Authz (legacy) | Answers permission checks for Profiles-origin groups and devices. Profiles also supplies device and certificate data when the fallback is enabled. | Authorization fails for Profiles-origin resources, and the live-sync fallback can't recover. |
| IAM-group registry (IoT store) | Records which groups are IAM-origin and whether each group has the Profiles lookup fallback enabled. | An IAM group missing from the registry is authorized through Profiles/Authz, which usually results in a denial. |
| Events Listener | Service identity that deletes devices when legacy Profiles deletion events arrive. | Orphaned devices remain after Profiles deletions. |
| Disaster Resource Manager | Calls an API instance running in Replication Mode, which skips authorization. | DR replicas drift from the primary region. See [Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md). |
| [F01 Device Group Lifecycle](./feature-device-group-lifecycle.md), [F02 Device Activation](./feature-device-activation-lifecycle.md), [F07 Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md), [F06 Firmware/OTA](./feature-firmware-ota-updates.md), [F08 Routing Rules](./feature-aws-message-routing-rules.md) | Every non-list operation in these features calls this authorization step first. | A regression here blocks or over-grants access across almost every feature. |
| [F05 Bootstrap Provisioning](./feature-bootstrap-certificate-rotation.md) | Uses a privileged application identity to create, update, and read devices in IAM-origin groups. | Certificate rotation can't update the IoT device. |

## Resource Authorization Functional Capabilities

- **Origin resolution per request** (Synchronous, AWS and Azure): finds out whether the target group is IAM-origin and whether the Profiles lookup fallback applies, then reuses that answer for the rest of the request.
- **IAM group-level authorization** (Synchronous, AWS and Azure): checks the caller's IAM permission on the group for the requested action. For multi-group devices, the group permission checks run in parallel and the first group that allows the action becomes the request's group context.
- **IAM combined group-and-account authorization** (Synchronous, AWS and Azure): for **user** callers on device-scoped operations, the device's current IAM account is looked up and the group and account permission checks run in parallel. Either one allowing the action is enough.
- **Account-only device authorization** (Synchronous, internal enriched device lookup): grants access only if the caller has the permission on the device's current IAM account. Introduced with account-level authorization (May 2026 release). `[Requires Clarification: release note confirming the May 2026 scope]`
- **Legacy Profiles/Authz authorization** (Synchronous, AWS and Azure): checks the caller's permission on the group (or on the device, for device permissions) in Authz.
- **Profiles lookup fallback during IAM live-sync delays** (Synchronous, AWS and Azure): when a group has fallback enabled, device, certificate, and device-to-group association lookups that IAM can't find are retried against Profiles.
- **Privileged caller handling** (Synchronous): service identities and special cases that bypass the normal checks or use alternative ones. They are listed in the business rules below.
- **List scoping** (Synchronous): list operations that don't name a group skip external authorization and return only resources owned by the calling application.

## Resource Authorization Business Rules, Limits, and State Transitions

### Resource Authorization Decision Order

The IoT Control Plane API evaluates the following rules in order. The first rule that matches decides the outcome.

1. **Replication Mode instance:** if the API instance is deployed in Replication Mode, the request is allowed. Replication Mode is a property of the deployment and can't be switched on per request.
2. **List action:** if the operation is a list with no group filter, the request is allowed and results are limited to the calling application.
3. **Events Listener service admin:** if the caller's subject is the configured Events Listener identity, the request is allowed for both IAM-origin and Profiles-origin resources.
4. **Origin check:** the group from the request (or the device identifier when no group is given) is looked up. If the group is IAM-origin, rules 5 to 9 apply. Otherwise rule 10 applies.
5. **Bootstrap origin (IAM only):** if the caller is the configured privileged Bootstrap application and the operation is a device create, update, or read, the request is allowed.
6. **Device self-access (IAM only):** if the caller holds a *device* token whose subject equals the target device identifier, the request is allowed for read, activate, and update on the device itself. Self-access doesn't cover shadows, messaging, or other device permissions.
7. **Privileged service admins (IAM only):** if the caller is the license-events service admin or the device-block consumer admin, the permission is checked against the IoT application in IAM rather than against a group. This allows cross-account writes to the reserved license and device-block shadows, whose behaviour belongs to F12 Device State Management (not yet documented as a feature document).
8. **Group-only check (IAM):** if the operation doesn't carry a device identifier, or the caller isn't a user (applications and devices), only the IAM group permission is checked.
9. **Group or account check (IAM):** user callers on device-scoped operations pass if either the group permission or the device's current account permission allows the action.
10. **Profiles/Authz:** the caller's permission on the group (or on the device, for device permissions) is checked in Authz.

A denial at any rule returns **403** ("Not allowed to perform this action").

### Resource Authorization Permission Mapping Rules

| Operation Family | IAM-origin Permission | Profiles-origin Permission |
| --- | --- | --- |
| Device activation by an application or user | Activate on Devices, checked against the group | Update on Devices, checked against the device |
| Device activation by the device itself | Activate on Devices for the device (allowed through self-access) | Update on Devices |
| Device read, update, delete, and custom policy | Read, Update, or Delete on Devices (group, or group or account) | Same action on Devices, checked against the device |
| Group read, update, and open policy | Read or Update on Groups | Same action on Groups |
| Shadow read, write, and delete (standard and named) | Publish on Topics | The original action on Groups (for example, Read) |
| Reserved license-notification shadow | Publish on Topics first, then Assign on Licenses as a fallback | Read on Groups (no fallback) |
| Reserved device-block shadow | Publish on Topics first, then NotifyStatus on Devices as a fallback | Read on Groups (no fallback) |
| Device logs | Read on DeviceLogs | Read on Groups (Authz has no device-logs resource) |

- IAM permissions are configured per environment. If a permission is missing from the configuration, or IAM doesn't recognise it, the check returns 403 instead of a server error. `[Requires Clarification: whether NotifyStatus on Devices and Read on DeviceLogs are configured in every environment]`

### Resource Authorization Multi-Group Rules

- When a device belongs to more than one group (see [F02 Device Activation](./feature-device-activation-lifecycle.md)), device read and delete require a group context. A group the device doesn't belong to returns 403.
- When no group is named, permission on **any** of the device's groups is enough. The first group that allows the action becomes the request's group context, which later steps use for shadow and delete scoping.

### Resource Authorization Privileged and Special Callers

| Caller | Rule | Scope |
| --- | --- | --- |
| Events Listener service admin | Bypasses all resource authorization | IAM-origin and Profiles-origin resources |
| Bootstrap privileged application | Allowed to create, update, and read devices | IAM-origin groups only. Other device operations go through the normal checks. |
| Device token (self-access) | Allowed to read, activate, and update itself | IAM-origin groups only, device operations only |
| License-events service admin | Checked against the IoT application in IAM. Its outbound messages are classified separately from other platform events. | IAM-origin groups only |
| Device-block consumer admin | Checked against the IoT application in IAM | IAM-origin groups only. Device-block shadow writes. |
| Onboarding admins | Only the configured onboarding application identities may submit or read Azure IoT Hub onboarding requests. Other callers get an authorization error. | Azure onboarding ([F01](./feature-device-group-lifecycle.md)) |
| Allowed portal applications for device SKU icons | Only **user** tokens whose authorized-party is on the Product Catalog Service allow-list may fetch SKU icons. Everything else gets 403. | Internal SKU icon proxy |

### Resource Authorization Origin and Fallback Caching Rules

- A **positive** IAM-origin lookup, and the group's fallback flag, are cached in each API instance's memory with a **one-hour sliding expiry**, so the entry stays valid for as long as the group keeps being used. Profiles-origin results aren't cached, so they're looked up again on every request.
- No cache invalidation was observed. A group moved to IAM, or a change to the group's fallback flag, takes effect per instance only after the entry has gone unused for an hour or the instance restarts.
- Within a request, the origin decision is computed once and reused by all later checks.

### Resource Authorization Profiles Fallback Rules

- The fallback is enabled **per IAM-origin group** in the IAM-group registry. The lookup key is the group identifier, or the device identifier when the request has no group.
- When the fallback is enabled, only three IAM lookup failures switch to Profiles: device not found in IAM, certificate thumbprint not found in IAM, and device not associated with the group in IAM. Any other IAM error, such as throttling or a server error, is returned to the caller.
- Code-verified: the fallback changes **device, certificate, and association lookups** during activation, update, and serial-number search. It does **not** change the permission check, which still goes to IAM for IAM-origin groups. `[Requires Clarification: the foundation documents describe the fallback as routing authorization itself to Profiles/Authz; code shows that only lookups fall back]`

### Resource Authorization Token and Claim Rules

- A missing Authorization header, or a token that can't be parsed, returns **401**.
- A token whose issuer claim doesn't match the configured TID issuer, or that lacks the subject or application claims, returns **403**.
- The owning application is the token's subject for application tokens, or the token's authorized-party for user and device tokens. An optional application-identifier request header that contains a valid GUID **overrides** the owning application. A header value that isn't a GUID returns 403. `[Requires Clarification: whether the gateway strips or sets the application-identifier header]`

## Resource Authorization End-to-End Workflows

### Resource Authorization Workflow: IAM-Origin Device Read by a User

1. A user calls the API with a TID user token to read a device, optionally naming a group.
2. The API reads the token claims and resolves the owning application.
3. The API loads the device's group associations. A multi-group device with no group named is rejected, and a group the device doesn't belong to returns 403.
4. The origin lookup finds the group in the IAM-group registry, either from the cache or from the store.
5. The device's current account is fetched from IAM, and the group and account permission checks run in parallel.
6. The first check that allows the action grants access and sets the group context. If both deny, the caller gets 403.
7. The device is returned. Everything is synchronous, and no background service is involved.
- **AWS and Azure:** Identical. Only the device data returned differs by cloud.

### Resource Authorization Workflow: Profiles-Origin Group Operation

1. An application calls a group-scoped operation, such as reading the group or updating its open policy.
2. The group isn't in the IAM-group registry, so it's treated as Profiles-origin (this result isn't cached).
3. The API sends Authz the caller's subject, the group object, and the action, using a service token.
4. If Authz returns not authorized, the caller gets 403. If Authz throttles, the caller gets 429.
- **AWS and Azure:** Identical.

### Resource Authorization Workflow: Activation During IAM Live-Sync Delay

1. The device is registered in IAM but hasn't finished syncing (see [F02 Device Activation](./feature-device-activation-lifecycle.md)).
2. The application activates the device into an IAM-origin group that has the fallback enabled. The IAM Activate permission check on the group passes.
3. During validation, IAM reports the device, certificate thumbprint, or group association as not found.
4. Because the fallback is enabled, the device and certificate are checked against Profiles instead. If Profiles confirms them, activation continues.
5. Alternate flow: with the fallback disabled, the IAM lookup error goes straight back to the caller and activation fails.
- **AWS:** The fallback runs during device validation. **Azure:** The fallback runs in the Azure device create and update path. Both have the same rules.

### Resource Authorization Workflow: Account-Level Internal Device Lookup

1. A caller (user, application, or device token) requests the enriched internal view of a device.
2. The device record is loaded **before** authorization, so a device that doesn't exist returns not found rather than 403.
3. The device's current account is fetched from IAM. If the device has no current account, the caller gets 403.
4. The caller's permission on that account is checked. If IAM doesn't allow it, the caller gets 403.
5. None of the bypasses apply on this path: replication, Events Listener, Bootstrap, self-access, and privileged admins.

### Resource Authorization Workflow: Reserved Device-Block Shadow Update

1. The device-block consumer writes the device-block shadow of a device in an IAM-origin group.
2. The Publish on Topics permission check on the group runs first. If it denies, the API retries with NotifyStatus on Devices.
3. Because the caller is the device-block consumer admin, the check runs against the IoT application rather than the customer's group, which allows writes across accounts.
4. The shadow document is then validated and written under F12 Device State Management rules (AWS only).

## Resource Authorization Failure Handling, Rollback, and Disaster Recovery Behaviour

- **Authorization runs before any write:** permission checks complete before any cloud or database step starts, so a denial leaves nothing to roll back. For later workflow failures, see [Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).
- **IAM and Authz outcomes:** throttling is returned as 429. IAM's "permission not found" and "bad request" responses are returned as 403. Other IAM or Authz errors surface as server errors. `[Requires Clarification: exact status code for IAM/Authz 5xx]`
- **Account lookup failures:** for a user on a device-scoped operation, if the device isn't found in IAM the request fails even when group permission alone would have allowed it. A device with no current account may produce a server error instead of 403 on the combined group-or-account path. `[Requires Clarification: expected outcome when an IAM device has no current account]`
- **Disaster recovery:** the DR filter blocks non-allowlisted writes with 403 independently of authorization. A Replication Mode instance skips authorization and rollback compensation. See [Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md).
- **Dead-letter handling:** none. Authorization is synchronous and has no queue.

## Resource Authorization Runtime and Environment Behaviour

- **Synchronous only:** every decision completes within the API request, and no background service takes part.
- **Parallel checks:** group checks for multi-group devices, and the group and account checks, run at the same time. The first one to allow wins. Latency depends on the slowest check only when every check denies.
- **Service-to-service tokens:** the API calls IAM and Authz with its own service token, not the caller's token.
- **Per-instance cache:** each API instance caches origin results separately, so a recent change can produce different outcomes on different instances for up to an hour.
- **Deployment-wide IAM-origin flag:** when the deployment is configured as IAM-origin, every group is treated as IAM-origin and the registry isn't consulted. `[Requires Clarification: per-environment state of the deployment-wide IAM-origin setting]`
- **Routes that skip token parsing:** health checks, API documentation, CORS preflight requests, and internal routes skip token parsing. The internal device lookup and internal SKU icon routes are the exceptions and are parsed. The exclusion matches on text in the request path, so any path containing the health-check or documentation keywords also skips token parsing. `[Requires Clarification: network isolation protecting internal routes]`
- **No in-API signature validation:** the API decodes the token without verifying its signature, audience, or expiry. Only the issuer claim is compared. See [Authentication and Authorization](../foundation/authentication-and-authorization.md).

## Resource Authorization QA Considerations

### Resource Authorization Positive Scenarios

- An application with Read on an IAM group can read the group, list its devices, and read a device in it.
- A dealer user with permission only on the device's **account**, and none on the group, can read and update the device.
- A business-unit user with permission only on the **group** can read a device whose account they have no access to.
- A device token activates, reads, and updates only itself in an IAM group.
- The Bootstrap privileged application can create, update, and read devices in an IAM group that it holds no group permission on.
- An onboarding admin application can submit an Azure onboarding request and read its status.
- A portal user whose authorized-party is on the allow-list can fetch a device SKU icon.

### Resource Authorization Negative Scenarios

- A token from Account A can't read or update a device or group belonging to Account B, for both IAM-origin and Profiles-origin resources. Expect 403.
- A device token can't read another device, and can't write shadows or publish under self-access.
- The Bootstrap privileged application can't delete devices or modify groups.
- An application token (not a user) with only account-level permission is denied, because only group permission counts for applications.
- A request with no Authorization header returns 401. A token from the wrong issuer returns 403. An application-identifier header that isn't a GUID returns 403.
- A non-admin application gets an authorization error on Azure onboarding. Application tokens, and user tokens from non-allow-listed applications, get 403 on SKU icons.

### Resource Authorization Boundary Scenarios

- Multi-group device: with permission on only the second group, access is granted and the group context is the second group. With a group named that the device isn't in, the caller gets 403.
- Origin cache: add a group to the IAM-group registry, or toggle its fallback, and observe the old behaviour until the cache entry has gone unused for an hour or the instance restarts.
- Account-only lookup on a non-existent device returns not found, not 403.

### Resource Authorization Integration and Asynchronous Scenarios

- IAM live-sync: with fallback on, activation succeeds while IAM lags. With fallback off, the same activation fails.
- IAM throttling during a permission check returns 429. Verify the clients retry.
- Profiles deletion events processed by the Events Listener delete IoT devices without any per-group permission.
- The DR replication path writes in the paired region without authorization. Verify the Replication Mode instance isn't reachable externally.

### Resource Authorization Regression Hotspots

- Owner-scoped lists and onboarding-admin checks rely on the owning application, which an application-identifier header can override. Verify the gateway's handling of that header.
- Path-text exclusions from token parsing: a route or identifier containing the health-check or documentation keywords skips token parsing.
- The 403-to-fallback pattern on reserved shadows: changes to the IAM permission map can silently break license or device-block flows.
- A multi-group change that skips setting the group context breaks shadow and delete scoping.

## Resource Authorization Items Requiring Clarification

- `[Requires Clarification: whether the upstream gateway enforces TID token signature, expiry, issuer, and audience validation for every route]`
- `[Requires Clarification: whether the gateway strips, sets, or validates the application-identifier header that overrides the owning application]`
- `[Requires Clarification: the foundation describes the fallback as routing authorization to Profiles/Authz; code shows that only device, certificate, and association lookups fall back]`
- `[Requires Clarification: release-note scope and date of account-level device authorization (May 2026)]`
- `[Requires Clarification: whether NotifyStatus on Devices and Read on DeviceLogs are configured in every environment]`
- `[Requires Clarification: status code returned for IAM/Authz server errors]`
- `[Requires Clarification: expected outcome when an IAM device has no current account on the combined group-or-account path]`
- `[Requires Clarification: per-environment state of the deployment-wide IAM-origin setting]`
- `[Requires Clarification: network isolation protecting internal routes that skip token parsing]`
- `[Requires Clarification: whether the origin cache should be invalidated on registry changes rather than relying on the one-hour sliding expiry]`

## Related Knowledge Base Documents

- [Authentication and Authorization](../foundation/authentication-and-authorization.md)
- [Platform Dependencies](../foundation/platform-dependencies.md)
- [Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [Services and Components](../foundation/services-and-components.md)
- [Device Group Lifecycle and Delivery Topology](./feature-device-group-lifecycle.md)
- [Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)
- [Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)
- [Bootstrap Provisioning and Certificate Rotation](./feature-bootstrap-certificate-rotation.md)
- [Cloud-to-Device Messaging](./feature-cloud-to-device-messaging.md)
