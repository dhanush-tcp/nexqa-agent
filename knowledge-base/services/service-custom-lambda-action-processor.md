---
id: service-custom-lambda-action-processor
title: Trimble IoT Custom Lambda Action Processor Service Integration Contract
category: service
domain: iot
services:
  - Custom Lambda Action Processor
status: draft
last_updated: 2026-12-31
tags:
  - aws
  - custom-function
  - sqs
  - lambda
  - dataocean
  - provisioning
  - rules
---

# Trimble IoT Custom Lambda Action Processor Service Integration Contract

## Custom Lambda Action Processor Service Overview and Ownership

The Custom Lambda Action Processor is an AWS Lambda function that runs in the `iot-bg-services` repository. It has no public HTTP surface and is triggered only by an Amazon SQS queue that the IoT Control Plane API feeds. The queue's production name and destination (standard vs. FIFO, batch size, visibility timeout, redrive policy) are read from a configuration key resolved at deploy time; no infrastructure-as-code defining these values was found in either inspected repository. `[Requires Clarification: production queue name, batch size, visibility timeout, and redrive/DLQ policy; not defined in the application repositories]`

This service belongs to one feature area: **Custom Functions**, the capability that lets a consuming application register a customer-supplied parser Lambda and attach it to an [AWS Message Routing Rule](../features/feature-aws-message-routing-rules.md) so the rule's routed output is enriched by the function's response. **As of this writing, Custom Functions (tracked as F22 in the feature backlog) has no published Knowledge Base feature document**; see the [Feature Knowledge Index](../features/README.md) for current publication status. In the interim, the functional context a QA engineer needs is summarized directly in this document, and the one related, published feature document — [Trimble IoT AWS Message Routing Rules (F08)](../features/feature-aws-message-routing-rules.md) — is linked throughout, since Custom Functions exist only to be linked to rules.

**Custom Functions feature context (summarized for this document, pending its own feature document):** A consuming application registers a Custom Function by supplying a name, an AWS region, a supported runtime identifier, a handler name, a download URL for the function's packaged code (DataOcean in the inspected code path), optional environment variables, and optional input/output validation test cases. The registration request is validated against a platform-supplied list of supported runtimes, a per-region allow-list, and a per-group function limit before the API saves a `CREATE_PENDING` record and enqueues the provisioning work this processor performs. Once a function reaches `SUCCESS`, it can be referenced by at most one action on at most one AWS Message Routing Rule belonging to the **same Device Group** (see [F08](../features/feature-aws-message-routing-rules.md) for the rule-side validation and the rule's permission-granting step). A function cannot be deleted while any rule still references it, while it is still `CREATE_PENDING`, or without first removing the underlying AWS Lambda if one exists; deletion is a synchronous IoT Control Plane API operation and does **not** go through this processor or its queue.

In plain functional terms, the Custom Lambda Action Processor is the asynchronous worker that turns a newly registered Custom Function record from `CREATE_PENDING` into a usable (`SUCCESS`) or failed (`FAILURE`) state. It downloads the customer-supplied function package from DataOcean, creates and configures the backing AWS Lambda function (including a VPC placement derived from the function's region), runs any caller-supplied validation test cases against the newly created Lambda, and writes the final outcome — including the provisioned function's identifier (ARN) when successful — back to the same record that the IoT Control Plane API exposes to applications.

## Custom Lambda Action Processor Trigger Contract

- **Trigger source:** A single Amazon SQS queue, populated exclusively by the IoT Control Plane API's Custom Function registration workflow. `[Requires Clarification: production queue name and whether it is standard or FIFO]`
- **Delivery model:** The Lambda handler receives a batch of SQS records per invocation and processes every record in the batch sequentially, each independently and fully (download, provision, validate, persist) before moving to the next. The handler does not report partial-batch-item failures back to the SQS trigger; if a record in the batch throws an exception, that exception is caught and converted into a `FAILURE` status write for that one record rather than propagating out of the handler, so the native per-record isolation this gives in practice is a side effect of the processor's own exception handling rather than an explicitly configured partial-batch-failure reporting setting. `[Requires Clarification: whether partial-batch-failure reporting is configured at the event-source-mapping level outside this repository]`
- **Ordering guarantees:** No evidence of a FIFO queue or message-group/deduplication IDs was found for this flow; each message is scoped to one Custom Function record by its own identifier, and the processor does not rely on message order for correctness.
- **Polling vs. push:** Lambda's native SQS event-source polling triggers the function; this is a push-style invocation from the Lambda service's perspective.
- **Expected payload shape:** Each message body is the full Custom Function record as saved at registration time. The fields that matter functionally are: the function's unique service identifier, the owning Device Group identifier, the AWS region, the function name (already made globally unique by the API before the message is sent), the DataOcean download URL for the packaged code, and a nested function-configuration block carrying the runtime identifier, the handler name, an optional set of environment variables, and an optional list of validation test cases (each with an input payload, an expected output payload, and an event name).

## Custom Lambda Action Processor Upstream Dependencies

- **What produces the trigger:** The IoT Control Plane API's Custom Function registration endpoint. When an application registers a Custom Function, the API validates the request (runtime allow-list, region allow-list, per-group function limit, and name uniqueness), persists the function record in `CREATE_PENDING` status, and only then sends one message describing that record to the provisioning queue.
- **Conditions under which the trigger does *not* fire:** If registration validation fails — an unsupported runtime, an unsupported region, the per-group function limit already reached, or a function name that already exists for the group — the API rejects the request before the record is saved and before any message is queued. No provisioning work is ever enqueued for a request that never reaches a saved `CREATE_PENDING` record.
- **Preconditions that must hold for the trigger to arrive at all:** The Custom Function record must already be durably saved before the message is sent. The queue send itself can still fail independently of that write; if it does, the function record remains `CREATE_PENDING` with no in-flight message, and no processor invocation will ever occur for it. `[Requires Clarification: whether a stuck CREATE_PENDING record from a failed queue send is detected or remediated anywhere]`

## Custom Lambda Action Processor Processing Steps

For each SQS message received, the processor performs the following steps on a successful run:

1. Parses the Custom Function record from the message body.
2. Downloads the function's packaged code from the DataOcean URL carried in the record to local Lambda storage.
3. Resolves a regional AWS Lambda client for the function's own region, and resolves region-specific VPC subnet IDs and a security group ID from configuration keyed by that region.
4. Creates the backing AWS Lambda function with: the downloaded package as the function code, a platform-configured execution role, a platform-configured timeout and memory size, the caller-supplied runtime and handler, the resolved VPC subnet and security group placement, and the caller-supplied environment variables when any were provided.
5. Confirms the newly created Lambda has finished initializing by repeatedly checking its configuration state, waiting between checks, until the state is no longer "pending." If the Lambda's state resolves to "failed," provisioning fails at this step. **There is no maximum number of polling attempts or overall timeout on this wait loop in the inspected code; it continues until the state leaves "pending" or the surrounding Lambda invocation itself times out.** `[Requires Clarification: whether an upper bound on this polling loop exists via the function's own Lambda timeout configuration, and what happens to the SQS message if that timeout is hit mid-poll]`
6. For each caller-supplied validation test case, invokes the newly created Lambda with the test case's input payload and compares the actual output to the test case's expected output. Any case that does not match the expected output (including when the invocation itself reports a function error) fails provisioning at this step; no further validation cases are attempted once one fails.
7. Determines overall success only if the Lambda was created, its state resolved to usable, and every validation test case matched; any exception at any step (download, Lambda creation, state confirmation, or validation) is caught and treated as a failure for that message.
8. Regardless of outcome, writes the final outcome back to the same Custom Function record: on success, status `SUCCESS` together with the provisioned Lambda's ARN and the downloaded package's file size; on failure, status `FAILURE` together with a short failure-reason string describing which step failed.
9. Always deletes the locally downloaded package file from Lambda storage as a last step, whether the run succeeded or failed.

There is no cloud-provider branching logic (the feature is AWS-only end to end) and no explicit DR-mode branching within this processor; the only region-based branching is step 3's lookup of region-specific VPC subnet and security group configuration and the region-specific Lambda client used to create the function.

## Custom Lambda Action Processor Downstream Outputs and Side Effects

- **Store written:** The shared Core Resource Store (`iotcore`) Custom Function record, keyed by the function's unique service identifier. Once registration hands the record off to this processor, the processor is the sole owner of: the final status value (`SUCCESS` or `FAILURE`), the provisioned Lambda's ARN, the downloaded package's file size, and the failure-reason text when the run fails.
- **Resources created:** An AWS Lambda function in the customer-targeted region, placed in a platform-configured VPC subnet and security group, with the caller-supplied runtime, handler, and environment variables. No other AWS resource (no S3 object, no stream, no additional queue) is created by this processor.
- **Messages or events emitted:** None. The processor does not publish any follow-up queue message or notification. A consuming application learns the outcome only by polling the Get Custom Function endpoint on the IoT Control Plane API until the status leaves `CREATE_PENDING`.

## Custom Lambda Action Processor Failure, Retry, and Dead-Letter Behavior

- **Failures that are swallowed and recorded as `FAILURE` (no SQS-level retry):** Every failure mode observed in the processing routine — a download failure, a Lambda-creation call that does not return a "created" result, a Lambda state that resolves to "failed," and a validation test case that does not match — is caught inside the processing routine. In every one of these cases the Custom Function record is still saved with status `FAILURE` and a failure-reason string, so the Lambda invocation for that message completes without throwing for that record, and the message is treated as successfully processed by the queue (it is not redelivered) **as long as the batch is processed without an unhandled exception for an unrelated reason** (for example, a malformed message body that cannot be deserialized at all, which is not caught and will propagate).
- **Failures that propagate and *do* cause a retry:** A message body that cannot be deserialized into a Custom Function record at all throws before the surrounding failure-handling logic has a record to operate on, so no status write happens and the exception propagates out of that message's processing. Depending on whether partial-batch-item-failure reporting is configured at the event-source-mapping level (unconfirmed — see the Trigger Contract clarification), this can cause the standard SQS-Lambda at-least-once redelivery to apply either to that one message or to the remaining unprocessed messages in the same batch.
- **Retry count, visibility timeout, batch size, and dead-letter queue destination:** `[Requires Clarification: no AWS infrastructure-as-code defining the queue's redrive policy, maximum receive count, visibility timeout, or batch size was found in either repository inspected; these are managed outside the application repositories]`
- **Self-healing or reconciliation logic:** None observed. There is no suppression of false-positive dead-letter entries and no scheduled job that reconciles Custom Function records stuck in `CREATE_PENDING`.
- **Partial cleanup on failure:** The processor does not delete a partially created AWS Lambda function if a later step (state confirmation or validation) fails after the function was already created. A function that failed state confirmation or a validation case can be left behind in AWS while the Custom Function record shows `FAILURE`. `[Requires Clarification: whether any cleanup job removes orphaned Lambda functions left by a failed-after-creation run]` The downloaded local package file is always deleted at the end of a processing attempt regardless of outcome.
- **Poison-message / partial-batch behavior:** Because every caught failure path results in a status write rather than a re-throw, a poison message in the ordinary sense (one that always fails the same way) is more likely to permanently settle as a `FAILURE`-status record than to be redelivered indefinitely — unless the failure happens before a record can be parsed from the message body, in which case normal SQS-Lambda redelivery semantics apply to that message.

## Custom Lambda Action Processor Idempotency and Ordering

- **Reprocessing safety:** Reprocessing the same message is **not safely idempotent** with respect to side effects. Each run that reaches the Lambda-creation step issues a `CreateFunction` call using the Custom Function's own (already-unique) name; a duplicate delivery of a message whose first attempt already succeeded would attempt to create a second AWS Lambda function with the **same name**, which AWS Lambda itself is expected to reject as a naming conflict rather than silently reuse the existing function. `[Requires Clarification: the exact AWS error and the processor's resulting status outcome when CreateFunction is called against an already-existing function name]` The final status write to the Custom Function record is a last-write-wins overwrite, so whichever delivery's write lands last is what a QA engineer will observe.
- **Ordering:** Message order does not affect correctness because each message is scoped to one independent Custom Function identifier, and nothing in the queue or the processor enforces or depends on ordering across different functions' messages.

## Custom Lambda Action Processor State Owned and Observable

- **Authoritative fields owned only by this processor:** On the Custom Function record in the Core Resource Store: the final status (`SUCCESS` or `FAILURE`), the provisioned Lambda's ARN, the downloaded package's file size, and the failure-reason text. The IoT Control Plane API writes the initial `CREATE_PENDING` status and all of the caller-supplied registration fields at registration time but never writes `SUCCESS`, `FAILURE`, the ARN, or the file size itself.
- **How a QA engineer can verify success or failure without source access:**
  - Call the Get Custom Function endpoint on the IoT Control Plane API and poll the status field until it leaves `CREATE_PENDING`. A transition to `SUCCESS` or `FAILURE` confirms the processor ran to completion for that message.
  - If the status never leaves `CREATE_PENDING`, that is the primary externally observable signal that the message was never delivered, is still retrying after an unparseable message, or was lost before reaching the queue; check the queue's visible and in-flight message counts and any associated dead-letter queue (destination currently unconfirmed — see the clarification above) for that function's message.
  - For a `SUCCESS` record, confirm the AWS Lambda function exists in the function's own region under the registered function name, and that its configuration (runtime, handler, environment variables) matches what was registered.
  - A `FAILURE` record may or may not have a corresponding AWS Lambda function present, since the processor does not clean up a Lambda created before a later step failed; checking for the function's existence alongside the failure-reason text on the record helps a QA engineer distinguish "failed before creation" from "created but failed validation."
  - Attempting to attach a `CREATE_PENDING`, `FAILURE`, or otherwise non-`SUCCESS` function to an AWS Message Routing Rule is rejected by rule validation (see [F08](../features/feature-aws-message-routing-rules.md)), which is an additional, API-level way to confirm a function has not yet reached a usable state.

## Custom Lambda Action Processor Multi-Region, Multi-Group, and DR Behavior

- **Region behavior:** The processor always operates in the Custom Function's own AWS region — the region chosen at registration time, constrained by a platform region allow-list — for the Lambda client, the created function's placement, and the VPC subnet/security-group lookup. The region value is read from the Custom Function record itself, not re-derived elsewhere.
- **Multi-group behavior:** The record carries the owning Device Group identifier, but the processor itself does not re-resolve or validate group ownership during processing; group-scoped validation (a function belonging to the same group as the rule that references it) is enforced by the rule-side validation in [F08](../features/feature-aws-message-routing-rules.md), not by this processor.
- **Disaster recovery behavior:** The processor itself contains no DR-mode-specific branching logic (no check for a Core-DR or message-flow-DR mode was found in this service). `[Requires Clarification: whether Custom Function records are replicated to a paired DR region by the Disaster Resource Manager; not confirmed for this resource type in the inspected code]` If they are not replicated, a regional failover would leave no Custom Function record for this processor to act on in the DR region, and no equivalent provisioned Lambda there either — the same inherited pattern documented for OTA firmware in [Trimble IoT OTA Firmware Processor Service Integration Contract](./service-ota-firmware-processor.md).

## Related Knowledge Base Documents

- [Trimble IoT AWS Message Routing Rules (F08)](../features/feature-aws-message-routing-rules.md)
- [Trimble IoT OTA Firmware Processor Service Integration Contract](./service-ota-firmware-processor.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [Background Service Knowledge Index](./README.md)
