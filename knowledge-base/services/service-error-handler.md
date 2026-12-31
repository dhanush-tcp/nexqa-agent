---
id: service-error-handler
title: Trimble IoT Error Handler Service
category: service
domain: iot
services:
  - Error Handler
status: draft
last_updated: 2026-12-30
tags:
  - aws
  - cloudwatch-logs
  - error-handling
  - sqs
  - mqtt-topics
  - multi-group
  - fan-out
  - lambda
  - python
---

# Trimble IoT Error Handler Service

## Error Handler Service Overview and Ownership

The Error Handler runs as a Python AWS Lambda deployable in the IoT background-services repository. It has no public HTTP surface and is invoked only by its CloudWatch Logs trigger.

The Error Handler belongs to a single owning feature: [System Event and Error Notifications (F14)](../features/feature-system-event-error-notifications.md), specifically the IoT error-log notification fan-out described there. This service document is the integration-contract companion to that feature document: F14 covers the business narrative and QA scenarios for all four of its notification fan-outs, while this document covers only the Error Handler's own trigger, processing, failure, and observability contract in depth.

In plain-language terms, the Error Handler is the platform's bridge between AWS IoT Core's own internal error logging and the Device Groups that own the devices those errors are about. AWS IoT Core writes rule-execution and device-connectivity error records to its own CloudWatch Logs log group rather than raising them as system topic events. The Error Handler consumes batches of those log records, works out which device and which Device Group(s) each error belongs to, and re-delivers each error as a structured notification on the owning group's error SQS queue or error MQTT topic — the same per-group error channel used by the platform's other error-related fan-outs.

**Distinguishing this service from the Failure Message Handler:** The Error Handler and the [Failure Message Handler](./service-failure-message-handler.md) both sit in the platform's AWS error-handling surface, but they react to two different kinds of failure and are not interchangeable:

| Aspect | Error Handler (this document) | Failure Message Handler |
| --- | --- | --- |
| Owning feature | [System Event and Error Notifications (F14)](../features/feature-system-event-error-notifications.md) | [AWS Message Routing Rules (F08)](../features/feature-aws-message-routing-rules.md) |
| What it reacts to | AWS IoT Core's own internal rule-execution and device-connectivity error log entries (connection errors, authorization failures, protocol errors, job/shadow errors, and similar) | A specific IoT Rule **action** that failed to deliver (a consumer queue send, an events-table write, an archival-stream write, or a function invocation) |
| Trigger mechanism | CloudWatch Logs subscription filter on AWS IoT Core's error log group | Two shared, platform-wide SQS error queues that every AWS Message Routing Rule's error action targets |
| What it does with the failure | Resolves the affected device's owning group(s) and re-delivers a structured error notification to that group's error channel | Replays the originally failed rule action against its original target (the same queue, table, stream, or function) |
| Output destination | The owning Device Group's error SQS queue or error MQTT topic | The same destination the failed rule action originally targeted |

## Error Handler Trigger Contract

- **Trigger source:** A CloudWatch Logs subscription filter on AWS IoT Core's error log group. `[Requires Clarification: the specific log group name, the subscription filter pattern, and whether any log-level or event-type filtering happens at the subscription-filter layer itself rather than inside the Lambda; this configuration lives in external infrastructure not present in the inspected application repository]`
- **Delivery model:** Batch delivery. A single invocation receives one gzip-compressed, Base64-encoded CloudWatch Logs payload that can contain multiple individual log entries. The handler iterates every log entry in the batch sequentially. There is no partial-batch-failure reporting: the handler does not report per-entry success or failure back to the CloudWatch Logs delivery mechanism, so the invocation as a whole either completes (regardless of how many individual entries it actually processed) or raises an unhandled exception very early (for example, if the payload cannot be decoded or decompressed at all). This is not a FIFO or ordered delivery mechanism; cross-entry ordering within or across batches is not guaranteed and is not relied on by the handler.
- **Expected payload shape:** Each log entry in the batch carries the fields AWS IoT Core recorded for that error: an event type, a log level, a status, a protocol, a reason, free-text details, the MQTT topic involved (when applicable), and — for most event types — a trace identifier and the publishing client's identifier. Shadow-related error entries may omit an explicit client identifier and instead carry a shadow name field that the handler falls back to. The entry's timestamp, as recorded by CloudWatch Logs itself, is also carried through to the outgoing notification.

## Error Handler Upstream Dependencies

- **Producer:** AWS IoT Core's own internal error-logging path, independent of any specific IoT Rule or rule action. AWS IoT Core writes an entry to its error log group whenever it detects a connectivity error (such as an authorization failure, a protocol violation, or a publish/subscribe failure) or a job/shadow-related rule-execution error, regardless of whether a customer-configured IoT Rule or route is involved. This is a materially different producer from the per-rule error-action queues that feed the [Failure Message Handler](./service-failure-message-handler.md).
- **Preconditions for the trigger to arrive:** AWS IoT Core must have written a qualifying error entry to its error log group, and the CloudWatch Logs subscription filter watching that log group must forward it to this Lambda. `[Requires Clarification: whether the subscription filter applies any pattern-based inclusion/exclusion before forwarding, which would mean not every error log group entry reaches this handler]`

## Error Handler Processing Steps

On a successful run, the Error Handler performs the following for the batch received in a single invocation:

1. Decode the Base64 payload and decompress the gzip-compressed CloudWatch Logs batch into its individual log entries.
2. For each log entry in the batch, in sequence:
   1. Resolve a trace identifier for the entry. If the entry already carries a non-empty trace identifier, that value is used as-is. If it does not, and the entry's event type is on a configured fallback list (a small set of AWS IoT Jobs-related event types by default, overridable by configuration), a new trace identifier is generated for the entry. Otherwise the entry has no usable trace identifier and is skipped entirely (logged, not retried).
   2. Skip the entry without further processing if it is classified as an internal rule-execution error against the platform's own default storage/delivery actions; these are intentionally handled through the separate error path described in [AWS Message Routing Rules (F08)](../features/feature-aws-message-routing-rules.md), not through this fan-out.
   4. Resolve the failing device's client identifier: use the entry's own client identifier field when present and valid; otherwise, for a shadow-related error, derive it from the device identifier segment of the shadow topic path, or from an explicit shadow name field on the entry when the topic itself is not available. An identifier that is empty or shorter than a device identifier's expected length causes the entry to be dropped and logged.
   5. Look up the device record for the resolved client identifier, then the device's platform resource record. An unresolvable device causes the entry to be dropped and logged.
   6. Look up the device's owning Device Group relation(s). A device with no resolvable owning group causes the entry to be dropped and logged.
   7. Select the target group(s) for delivery using the Multi-Group fan-out rule (see [System Event and Error Notifications (F14)](../features/feature-system-event-error-notifications.md) for the full rule): when Multi-Group delivery is off, only the device's first resolved group is used; when it is on and the error's own topic path contains a segment matching one of the device's owning groups, delivery narrows to that single matched group; when it is on and no topic-scoped group match is found, delivery fans out to every group the device belongs to.
   8. For each target group, look up that group's region, delivery endpoint type (SQS or Topics), and recorded error channel from its platform resource record. If either the region or the error channel cannot be resolved, delivery to that specific group is skipped and logged, without affecting delivery to any other target group from the same entry.
   9. Build the structured error notification (trace identifier, client identifier, event time, and the original error's topic, reason, status, log level, protocol, and detail text), and deliver it to the resolved group's error SQS queue (region-adjusted) or publish it to the resolved group's error MQTT topic, depending on that group's delivery endpoint type.
3. There is no cloud-provider or region-specific branching in this processing beyond the per-group region lookup used to address the correct regional SQS endpoint; this service has no Azure counterpart (see [System Event and Error Notifications (F14)](../features/feature-system-event-error-notifications.md) for why this fan-out is AWS-only).

## Error Handler Downstream Outputs and Side Effects

- **Per-group error SQS queue:** Receives the structured error notification when the target Device Group's delivery endpoint type is SQS. The message is sent to that group's recorded error queue, address-adjusted for the group's own region.
- **Per-group error MQTT topic:** Receives the same structured error notification, published instead of enqueued, when the target Device Group's delivery endpoint type is Topics.
- **Notification content delivered to consumers:** The delivered notification carries a trace identifier, the event time, the device's client identifier, an event type marking it as an error, and an embedded error detail payload (the original topic name, the AWS-classified error/event type, log level, status, reason, and protocol). This is the same general error-notification shape documented for consumers of the platform's error channel; see the platform's published error-event message reference for the full field-by-field description of what a consuming application receives.
- **No independent store of record:** This service does not own, read, or write any logical entity or store fields beyond the device and group lookups it performs to resolve a delivery target. It does not persist the error log entry or the notification anywhere; the notification exists only as the message placed on the group's queue or published to the group's topic. This mirrors the "no independent persistence" behavior documented for the sibling System Topic Message Processor in [System Event and Error Notifications (F14)](../features/feature-system-event-error-notifications.md).
- **Consumers:** Any application or service holding a consumer subscription on the owning Device Group's error SQS queue or error MQTT topic. The platform also supports shared MQTT subscriptions on a group's error topic for load-balanced consumption across multiple backend clients, consistent with [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md).

## Error Handler Failure, Retry, and Dead-Letter Behavior

- **Outer batch-level exception handling:** The handler wraps its entire decode-decompress-iterate sequence for a batch in a single outer exception handler that logs the failure and does not re-raise it. This means a failure that occurs while decoding the batch itself (for example, malformed Base64 or gzip data) is logged but does not fail the Lambda invocation back to CloudWatch Logs, and a failure partway through processing one log entry in the batch can prevent any entries after it in the same batch from being processed, while the invocation still completes without an error.
- **No dedicated dead-letter destination:** No application-level dead-letter queue, table, or stream dedicated to this service was found in the inspected source. A log entry dropped for any of the reasons in the Processing Steps above (missing trace identifier, unresolvable client identifier, unresolvable device, no owning group, missing error channel) is logged and then gone; it is not held, redriven, or queued for retry from within this service.
- **No per-entry retry:** Unlike queue-based processors, this service has no underlying redelivery mechanism of its own for an individual log entry once that entry has been read out of the decoded batch; retry, if any, would have to come from CloudWatch Logs' own subscription-filter delivery retry behavior on an entire failed invocation. `[Requires Clarification: CloudWatch Logs subscription filter retry/backoff behavior on a Lambda invocation failure, and whether a repeatedly failing batch is eventually dropped; this is AWS-managed delivery behavior external to the application code]`
- **Self-healing / suppression:** This service has no self-healing or false-positive-suppression logic (unlike, for example, the Azure Outbound DL Processor's resolved-delivery suppression, or the Certificate Due Manager's dead-letter routing).
- **Per-group delivery gaps are silent:** A target group whose error channel or region cannot be resolved is skipped and logged rather than failing the entry's processing; other target groups for the same log entry are unaffected, but this can hide a silently broken error channel for one group. See [System Event and Error Notifications (F14)](../features/feature-system-event-error-notifications.md) for the related QA guidance on detecting this.

## Error Handler Idempotency and Ordering

- **Reprocessing safety:** Reprocessing the same CloudWatch Logs batch (or the same individual log entry) is not inherently deduplicated by this service. A duplicate delivery produces a second, visibly duplicate notification on the target group's error queue or topic, consistent with the platform's at-least-once delivery model described in [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md). The service performs no idempotency key check, deduplication window, or conditional write against any store before delivering a notification.
- **Order does not matter for correctness, but is not preserved either way:** Each log entry in a batch is processed independently based on its own device, group, and error context; the handler does not depend on seeing error entries for the same device or topic in their original chronological order. Delivery to the per-group SQS queue or MQTT topic is best-effort ordered, not strictly ordered, since the handler does not use FIFO queues or set a message group identifier.

## Error Handler State Owned and Observable

- This service owns no logical entity or store fields of its own. It only reads device and Device Group records to resolve a delivery target; it does not write to either.
- A QA engineer verifying this service's behavior without source access should check:
  - The target Device Group's error SQS queue (for an SQS-delivery group) or subscribe to the group's error MQTT topic (for a Topics-delivery group) and confirm the structured error notification arrives with the expected trace identifier, client identifier, and embedded error detail fields.
  - The absence of an expected notification, combined with an "unable to process," "device not found," "device group not found," or "error queue not found" style log line, as the primary signal that an entry was dropped rather than delivered.
  - The CloudWatch Logs source log group directly, to confirm whether AWS IoT Core actually logged the expected error in the first place, before assuming this service failed to act on it.
- `[Requires Clarification: whether dedicated metrics or alarms exist for this Lambda's invocation error rate, batch processing duration, or per-reason drop counts, since the inspected source relies entirely on log-line output for these signals]`

## Error Handler Multi-Region, Multi-Group, and DR Behavior

- **Region:** The handler resolves each target group's own region from that group's platform resource record and addresses the regional SQS endpoint accordingly when the group's delivery endpoint type is SQS, so a single invocation's fan-out can span multiple AWS regions if the device's owning groups are provisioned in different regions.
- **Multi-group:** Governed by the same platform-wide Multi-Group delivery flag described in [System Event and Error Notifications (F14)](../features/feature-system-event-error-notifications.md): with the flag off, only the device's first resolved group receives the notification; with the flag on, delivery narrows to a single topic-scoped group when the error's own topic path names one of the device's groups, or broadcasts to every owning group otherwise. This flag is read live (subject to the handler's own per-warm-container caching behavior) rather than cached per notification, so a flag change can produce different fan-out behavior for the same multi-group device across separate invocations.
- **Disaster Recovery:** This service has no synchronous write path and does not participate in Core DR write-blocking. Its ability to resolve a device's owning group(s) still depends on the device and relation records that DR-blocked operations would otherwise produce or change; see [IoT Disaster Recovery and Quotas](../foundation/disaster-recovery-and-quotas.md). This fan-out is AWS-only; Azure IoT Hub's own error-event path is handled by a separate Azure-only processor, not this service, as noted in [System Event and Error Notifications (F14)](../features/feature-system-event-error-notifications.md).

## Related Knowledge Base Documents

- [System Event and Error Notifications (F14)](../features/feature-system-event-error-notifications.md)
- [Trimble IoT Failure Message Handler Service](./service-failure-message-handler.md)
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
- [AWS Message Routing Rules (F08)](../features/feature-aws-message-routing-rules.md)
