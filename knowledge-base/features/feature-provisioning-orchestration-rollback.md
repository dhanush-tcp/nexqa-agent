---
id: feature-provisioning-orchestration-rollback
title: Trimble IoT Provisioning Orchestration and Rollback Compensation (F19)
category: feature
domain: iot
services:
 - IoT Control Plane API
 - Rollback Handler
status: draft
last_updated: 2026-12-28
tags:
 - orchestration
 - rollback
 - compensation
 - saga
 - dead-letter
 - remediation
 - aws
 - azure
---

# Trimble IoT Provisioning Orchestration and Rollback Compensation (F19)

## Provisioning Orchestration and Rollback Compensation Overview and Scope

Provisioning Orchestration and Rollback Compensation is the generic, cross-cutting mechanism the Trimble IoT Control Plane API uses for every multi-step cloud provisioning write. It is not a feature with its own public endpoints; it is the shared engine that [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md), [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md), [Device Connectivity and MQTT Access Control (F04)](./feature-device-connectivity-mqtt-access.md), [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md), and [Azure Routes and Event Hubs (F09)](./feature-azure-routes-event-hubs.md) each build on for their create, update, and delete workflows. This document is the canonical reference for the generic model; the using features' own documents describe their specific ordered steps and link back here instead of repeating the mechanism.

- **Cloud scope:** AWS and Azure. Both clouds use the same generic pipeline-and-compensation engine and the same asynchronous dispatch and dead-letter path. What differs between clouds, and between features on the same cloud, is which individual steps are paired with a genuine reversing action versus an intentionally empty one (see the Business Rules and End-to-End Workflows sections).
- **In scope:** how a provisioning write operation is modeled as an ordered sequence of steps, how each step's undo action is recorded, what happens when a step fails partway through the sequence, how the resulting compensation work is queued and executed, the dead-letter path for compensation that cannot complete, and what remediation of dead-lettered compensation means in practice.
- **Out of scope (linked):** the field-level validations, business rules, and happy-path API behavior of each using feature (described in their own documents); the platform-wide asynchronous transport model that this mechanism is one instance of (see [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)); Disaster Recovery write-blocking and Replication Mode behavior generally (see [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)).
- **Role in the platform:** this mechanism is what keeps the IoT Control Plane's cloud resources, Device records, and relation edges consistent when a provisioning write fails after already making some real-world changes. Without it, a failed multi-step request would leave orphaned cloud resources, orphaned database records, or both.

## Provisioning Orchestration and Rollback Compensation Actors and Dependencies

| Actor / Service / Component | Role in Provisioning Orchestration and Rollback Compensation | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| IoT Control Plane API | Builds the ordered step pipeline for each create, update, or delete request; runs the steps synchronously within the request; on failure, assembles the outstanding compensation actions and dispatches them to the rollback queue before returning the error to the caller. | Provisioning requests either complete inconsistently with no recovery path queued, or the caller never learns a failure occurred. |
| Rollback Handler | Consumes rollback queue messages; executes each compensation action with bounded retries; stops processing a message's remaining actions on the first unrecoverable failure; always removes the processed message from the rollback queue; forwards any unresolved actions to the rollback dead-letter queue. | Partially provisioned resources and orphaned cloud resources accumulate with no automated cleanup. |
| AWS cloud APIs (IoT Core, SQS, IAM-style policies, Lambda permissions, Kinesis Firehose delivery streams) | Targets of both the forward (execute) and reverse (compensate) actions for AWS-hosted using features. | A failing AWS dependency can fail both the forward step and its later compensation attempt. |
| Azure cloud APIs (IoT Hub, Event Hubs) | Targets of both the forward and reverse actions for Azure-hosted using features. | Same as above, for Azure. |
| Feature persistence stores (resource records and relation edges owned by each using feature) | Written and deleted by dedicated steps in the pipeline (save/delete a resource record, save/delete a relation edge). | A step failure here can leave a resource record or relation edge saved or missing out of step with the cloud resources it describes. |
| [Using feature: Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md) | Defines the ordered steps for group activation, update, and delete on both clouds. | — |
| [Using feature: Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md) | Defines the ordered steps for device activation, certificate rotation, and delete on both clouds. | — |
| [Using feature: Device Connectivity and MQTT Access Control (F04)](./feature-device-connectivity-mqtt-access.md) | Defines the ordered steps for the group's open MQTT policy and a device's custom MQTT policy updates. | — |
| [Using feature: AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) | Defines the ordered steps for AWS rule create, update, and delete, including the Custom Function permission step. | — |
| [Using feature: Azure Routes and Event Hubs (F09)](./feature-azure-routes-event-hubs.md) | Defines the ordered steps for Azure route create, update, and delete. | — |
| Disaster Resource Manager / Replication Mode | When the IoT Control Plane API is processing a replicated write from the paired DR region, compensation dispatch is bypassed entirely regardless of step outcome. | Not applicable to normal (non-replicated) requests; see [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md). |

## Provisioning Orchestration and Rollback Compensation API Contracts and Inputs

This mechanism has no public API surface of its own; it adapts the template's API section accordingly:

- **Trigger:** invoked synchronously, in-process, whenever a using feature's create, update, or delete request handler runs. There is no separate "start orchestration" call; the using feature's own endpoint (documented in its own feature document) is the entry point.
- **Input to the engine:** the ordered list of steps the using feature defines for the operation being performed, where each step pairs a forward action with a designated compensating action and the entity data each of those two actions needs.
- **Output on success:** nothing extra is produced; the using feature's normal success response is returned once every step in the pipeline has completed.
- **Output on failure:** one rollback-queue message per failed request, containing the correlation identifier for the original request and the ordered list of compensation actions still outstanding for that request. The using feature's normal error response is returned to the caller at the same time; the compensation work that follows is entirely asynchronous from the caller's point of view.
- **Cloud-specific differences:** none at the contract level — both AWS and Azure using features produce the same message shape and use the same rollback queue and dead-letter queue. Differences are confined to which steps each feature registers and whether each step's compensating action is a genuine reversal (see below).

## Provisioning Orchestration and Rollback Compensation Business Rules, Validations, and State Transitions

### Provisioning Orchestration and Rollback Compensation Pipeline and Failure Rules

| Rule | Verified Behavior |
| --- | --- |
| Step ordering | Steps always run in the exact order the using feature defines for the operation. The engine does not reorder or parallelize steps. |
| Fail-fast on first failure | The first step that fails stops the pipeline immediately. No later step in the pipeline runs; later steps are not attempted and are not individually marked as "skipped" — they simply never execute. |
| Compensation trigger condition | A compensation message is produced only if at least one step completed successfully before the failure. If the very first step fails, there is nothing to undo and no rollback message is sent. |
| Compensation ordering | Compensation actions run in the reverse of the order their forward steps completed in — the most recently completed step is compensated first. |
| Per-step compensation authoring | Each using feature chooses, per step, whether that step's compensating action is a genuine reversal of the forward action or an intentionally empty (no-op) action. The engine enforces ordering and dispatch; it does not require every step to have a real inverse. |
| Optional per-step compensation delay | A compensating action can be configured with a wait interval before it is attempted, intended for cases where the targeted cloud resource needs time to reach a stable state first. When several compensation actions are batched into one rollback message, the longest configured wait among them is applied to the whole message before the Rollback Handler is allowed to pick it up. |
| Replication Mode exception | While the IoT Control Plane API is processing a write that originated as DR replication from the paired region, compensation dispatch is bypassed entirely, win or lose. See [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md). |

### Provisioning Orchestration and Rollback Compensation Resource State During a Failure

There is no separate, persisted "awaiting rollback" or "needs compensation" status on the resource record itself. A using feature's resource lifecycle states (documented in that feature's own document) are unaffected by this mechanism — the resource is simply left in whatever state its already-completed steps put it in, and the only durable signal that cleanup is still outstanding is the existence of an unprocessed rollback-queue message or a dead-lettered compensation entry. This means a QA engineer cannot query a resource's own record to find out whether its workflow is "pending rollback"; the rollback queue and dead-letter queue are the only places that state is observable.

## Provisioning Orchestration and Rollback Compensation Data and Persistence Behavior

- **No dedicated orchestration-state store was found.** The mechanism does not maintain its own database table of in-flight workflows. The only durable artifacts tied to a failed workflow are the rollback-queue message (while compensation is pending) and the rollback dead-letter queue entry (if compensation could not fully complete).
- **Resource and relation records** created, updated, or deleted by pipeline steps belong to, and are documented by, the using feature (for example, a Device Group record and its relation edge are F01's, a Rule record and its relation edge are F08's). This mechanism only supplies the save/delete steps that touch them; it does not own their schema or retention.
- **Rollback message contents:** a correlation identifier tying the message back to the original request, and, for each outstanding compensation action, which step it corresponds to and the entity data that step needs to perform its undo action (for example, a resource identifier to delete, or a previous value to restore).
- **Lifecycle of a rollback message:** once the Rollback Handler has processed a rollback-queue message, that message is always removed from the primary rollback queue, whether every compensation action in it succeeded or not. Only the subset of actions that were still outstanding when processing stopped is carried forward, as a new batch, into the rollback dead-letter queue.

## Provisioning Orchestration and Rollback Compensation End-to-End Workflows and Asynchronous Events

### Provisioning Orchestration and Rollback Compensation Generic Provisioning Workflow

1. An integrating application calls a using feature's create, update, or delete endpoint (for example, activating a Device Group, registering a Device, saving an AWS rule, or saving an Azure route).
2. After the using feature's own validations pass, the IoT Control Plane API builds the ordered pipeline of steps defined for that operation and that cloud.
3. Each step runs in order. A step that succeeds is recorded as completed before the next step runs.
4. If every step completes, the using feature's normal success response is returned. The pipeline is finished; no compensation is ever generated for a fully successful run.
5. If a step fails, the pipeline stops immediately. The IoT Control Plane API walks the list of steps that completed before the failure, in reverse completion order, and builds one compensation action per completed step.
6. If at least one step had completed, the full set of compensation actions for this request is sent as a single message to the rollback queue. The using feature's normal error response is returned to the caller at this point — the caller does not wait for compensation to run.
7. If no step had completed before the failure, no rollback message is sent, because there is nothing to undo.

### Provisioning Orchestration and Rollback Compensation Rollback Execution Workflow

1. The Rollback Handler is triggered by messages arriving on the rollback queue.
2. For each message, it works through the compensation actions in the order they were recorded (already the reverse-of-execution order from the step above).
3. For each action, it attempts the compensating action, retrying a bounded number of times on failure before giving up on that action.
4. If an action succeeds, processing continues to the next action in the message.
5. If an action exhausts its retries, processing of that message's remaining actions stops; any actions after the failed one stay unresolved.
6. Regardless of whether all actions in the message succeeded, the original message is deleted from the rollback queue once processing finishes.
7. If any actions in the message were left unresolved, they are sent as a new batch to the rollback dead-letter queue.

### Provisioning Orchestration and Rollback Compensation Dead-Letter Routing and Remediation Workflow

1. A dead-lettered entry carries only the compensation actions that could not be completed, along with enough detail to identify the failing step and the affected resource.
2. No automated consumer or automatic replay process for the rollback dead-letter queue was identified; remediation is a manual operational process.
3. An operator inspects the dead-lettered entry, identifies the failing step and cloud resource, and resolves the underlying cause (for example, a cloud-side permission or availability problem, or an invalid entity state).
4. Once the root cause is addressed, the operator re-drives the entry back onto the rollback queue for another compensation attempt, validating that the message content is still compatible with the current deployment before doing so.
5. Entries that cannot be fixed (poison messages) are expected to be archived rather than repeatedly re-driven, to avoid masking a real incident with endless failed retries.

### Provisioning Orchestration and Rollback Compensation Model Summary

| Aspect | Behavior |
| --- | --- |
| Trigger | A using feature's create/update/delete step pipeline fails after at least one step has completed. |
| Dispatch | A single message per failed request, containing all outstanding compensation actions for that request. |
| Execution order | Reverse of the order the original steps completed in. |
| Retry | Each compensation action is retried a bounded number of times before being treated as unresolved. |
| Primary-queue cleanup | The original message is always deleted from the rollback queue after processing, independent of success or partial failure. |
| Dead-letter condition | Any compensation actions still unresolved when retries are exhausted for a message. |
| Dead-letter remediation | Manual: investigate, fix the root cause, re-drive to the rollback queue, or archive if unfixable. |
| Replication Mode | Compensation dispatch is bypassed entirely. |

### Provisioning Orchestration and Rollback Compensation Known Gaps in Per-Step Compensation Coverage

Because each using feature chooses its own steps' compensating actions, some steps across the using features are known, verified cases where the compensating action is intentionally empty rather than a genuine reversal. These are risk areas where a mid-pipeline failure can leave a cloud-side change in place with nothing to undo it.

| Using Feature | Cloud | Step With No Effective Compensation | Practical Risk |
| --- | --- | --- | --- |
| [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) | AWS | The Custom Function invoke-permission grant step. | A later step in the same create, update, or delete pipeline can still fail after this step completes, so a granted permission can be left in place with nothing to remove it. This is a currently exercisable gap. |
| [Device Group Lifecycle (F01)](./feature-device-group-lifecycle.md) | Azure | The IoT Hub update step, the group record save step, and the onboarding-request completion step, across create and update. | Because the record-save step is not the last step in the pipeline, a failure in a later step can leave the hub already updated and the group record already saved with neither undone. This is a currently exercisable gap, and is already documented as a known Azure rollback gap in F01's own document. |
| [Azure Routes and Event Hubs (F09)](./feature-azure-routes-event-hubs.md) | Azure | The route record save step and the route-to-group relation save step, across create, update, and delete. | Unlike F01, these particular steps are always the last ones in their respective pipelines, so there is no later step that could fail and need to trigger their (empty) compensation. The gap is present in how the step is wired, but is not currently exercisable in practice for routes, because nothing runs after it. |
| [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md) | AWS and Azure | None identified at the depth inspected. | Every step observed in the device create, update, and delete pipelines on both clouds is paired with a genuine inverse action. Absence of an identified gap here is not a guarantee that none exists beyond what was inspected. |
| [Device Connectivity and MQTT Access Control (F04)](./feature-device-connectivity-mqtt-access.md) | AWS | None identified at the depth inspected. | Every step observed in the group open-policy and device custom-policy update pipelines is paired with a genuine inverse action. The database-save step in these pipelines is the last step in its pipeline, matching the same "safe by placement" pattern described for F09. |

## Provisioning Orchestration and Rollback Compensation Error Handling and Edge Cases

- **Compensation retried, then abandoned:** a compensation action that keeps failing after its retry budget is exhausted stops further processing of that message; it does not block or delay compensation for other, unrelated failed requests, since each rollback message belongs to only one originating request.
- **Stale-state risk for "restore previous value" compensations:** some compensating actions work by reapplying a previous value to a cloud resource rather than by deleting something that was created. If the cloud resource has changed again in the meantime (for example, through a concurrent update), reapplying a captured previous value can conflict with the resource's current state. At least one using feature mitigates this by re-reading the resource's current state immediately before reapplying the compensating value; this mitigation is not confirmed to be applied uniformly across every compensating action that follows this pattern.
- **Message contract and versioning risk:** rollback messages currently carry embedded type information for each compensation action's entity payload. This couples the producer (the IoT Control Plane API) and the consumer (Rollback Handler) to compatible deployments and is flagged internally as a security and versioning risk, because unrestricted type information could expand unsafe-deserialization risk if queue write access were ever compromised. A more constrained, versioned message contract has been proposed internally but was not confirmed to be implemented as of this writing — treat this as an open architectural risk area rather than a resolved one.
- **Configuration alignment risk:** operational documentation notes that the rollback queue and dead-letter queue configuration consumed by the API side (when it dispatches a message) and the configuration consumed by the Rollback Handler side (when it processes messages) have been observed to live under different configuration paths. This creates a risk that the two sides can drift out of alignment across environments, which would show up as messages not reaching the Rollback Handler at all, or the Rollback Handler not finding its configured dead-letter destination.
- **No ordering guarantee between unrelated dead-lettered entries:** the rollback dead-letter queue does not preserve relative ordering between dead-lettered entries from different, unrelated failed requests. This is expected to be safe, since each entry is self-contained to its own originating request and does not depend on other requests' compensation outcomes.
- **No confirmed automated dead-letter consumer:** no automated process that drains, retries, or reprocesses the rollback dead-letter queue was identified. Any growth in dead-letter queue depth should be treated as requiring manual operator attention rather than something the platform resolves on its own.

## Provisioning Orchestration and Rollback Compensation QA Considerations

### Provisioning Orchestration and Rollback Compensation Positive Scenarios

- For each using feature (F01, F02, F04, F08, F09) on each supported cloud, force a cloud-side failure after the first step of a create workflow completes, and verify the Rollback Handler reverses exactly that one completed step and nothing more.
- Force a failure after several steps have completed, and verify the compensating actions run in the reverse of the order the forward steps completed in.
- Allow a full pipeline to succeed end to end and verify no rollback-queue message is produced for that request.
- Verify that a compensating action configured with a wait interval is not attempted immediately, and that the final cloud and database state is correct once the wait elapses and the action runs.

### Provisioning Orchestration and Rollback Compensation Negative Scenarios

- Force the very first step of a pipeline to fail and verify no rollback message is produced (nothing to undo).
- Force a compensating action itself to fail repeatedly and verify it is retried a bounded number of times before the remaining actions in that message are routed to the rollback dead-letter queue.
- Exercise each of the identified no-effective-compensation gaps directly (the F08 Custom Function permission step, and the F01 Azure Group hub/record/onboarding steps) and verify the documented leftover state actually results — a granted permission remaining for F08, and an updated hub or saved record remaining for F01.
- Attempt to exercise the F09 Azure route record/relation no-op compensation by forcing a failure after those steps would need to run, and confirm there genuinely is no later step available to trigger it (validating the "not currently exercisable" classification).

### Provisioning Orchestration and Rollback Compensation Boundary Scenarios

- Exactly one step completed before failure, versus the maximum number of steps a given using feature's pipeline defines, all completing before a failure on the final step.
- A compensation message containing a single outstanding action versus one containing the maximum number of actions a given using feature's pipeline can produce.
- Multiple compensation actions in the same message with different configured wait intervals; verify the longest applicable wait is what gates the whole message.

### Provisioning Orchestration and Rollback Compensation Integration and Asynchronous Scenarios

- Verify Replication Mode writes never produce a rollback-queue message even when a step fails, across at least one AWS and one Azure using feature.
- Cross-check that a using feature's own documented "on failure" narrative (in its own feature document) matches the generic reverse-order compensation behavior described here.
- Simulate a dead-lettered compensation entry, perform the documented manual remediation (identify, fix, re-drive), and verify the re-driven message is accepted and successfully completes compensation.
- Simulate a poison compensation message that can never succeed and verify it is distinguishable from a transient failure, to validate the "archive rather than re-drive" guidance.

### Provisioning Orchestration and Rollback Compensation Regression Hotspots

- The known no-effective-compensation gaps (F08 Custom Function permission; F01 Azure hub/record/onboarding steps) regressing silently if a future change reorders steps such that a currently "safe by placement" no-op (such as F09's or F04's database-save compensation) becomes exercisable because a new step is added after it.
- Configuration drift between the dispatching side and the consuming side of the rollback queue and dead-letter queue across environments.
- The rollback message contract's coupling between producer and consumer deployments, which can surface as deserialization failures if the two sides are deployed out of step.
- Growth in rollback dead-letter queue depth going unnoticed in the absence of a confirmed automated consumer or alert.

## Related Knowledge Base Documents

- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [Device Group Lifecycle and Delivery Topology (F01)](./feature-device-group-lifecycle.md)
- [Device Activation and Lifecycle (F02)](./feature-device-activation-lifecycle.md)
- [Device Connectivity and MQTT Access Control (F04)](./feature-device-connectivity-mqtt-access.md)
- [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md)
- [Azure Routes and Event Hubs (F09)](./feature-azure-routes-event-hubs.md)
