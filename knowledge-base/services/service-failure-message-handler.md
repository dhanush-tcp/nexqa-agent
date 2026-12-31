---
id: service-failure-message-handler
title: Trimble IoT Failure Message Handler Service
category: service
domain: iot
services:
  - Failure Message Handler
status: draft
last_updated: 2026-12-28
tags:
  - aws
  - sqs
  - iot-rules
  - error-handling
  - failure-recovery
  - firehose
  - dynamodb
  - lambda
  - message-routing
---

# Trimble IoT Failure Message Handler Service

## Failure Message Handler Service Overview and Ownership

The Failure Message Handler runs as an AWS Lambda deployable in the IoT background-services repository. It is packaged as a single function but exposes two independently triggered entry points — one for plain-text failure records and one for Base64-encoded failure records — so the same processing logic serves both the plain-text and the encoded platform error queues.

The Failure Message Handler belongs to a single owning feature: [AWS Message Routing Rules (F08)](../features/feature-aws-message-routing-rules.md). Every AWS Message Routing Rule (and every legacy AWS rule) that the feature creates or updates is automatically given an error action that targets this service's queues, so any device-publish rule in any Device Group can produce work for this service.

In plain-language terms, the Failure Message Handler is the platform's recovery path for AWS IoT Rule actions that failed on their first delivery attempt. When AWS IoT Core runs a rule's actions against a device-published message and one of those actions fails synchronously (for example, a consumer queue was unreachable, an events-table write failed, an archival-stream put failed, or a function invocation failed), AWS IoT Core forwards a diagnostic failure record to one of two shared platform error queues. This service consumes those records and replays each individually failed action against its original target, so a transient delivery failure does not permanently lose the message.

## Failure Message Handler Trigger Contract

- **Trigger source:** Two platform-wide, account/region-scoped standard (non-FIFO) Amazon SQS queues — a plain-text error queue and a parallel Base64-encoded error queue. Each queue drives its own Lambda entry point; both entry points share the same downstream processing logic and differ only in whether the carried payload is treated as already-decoded JSON or left Base64-encoded.
- **Delivery model:** Standard SQS batch delivery (multiple failure records can arrive in a single invocation). There is **no partial-batch-failure reporting** configured: each record in a batch is processed to completion and explicitly deleted from its queue before the handler moves to the next record. Delivery is at-least-once with best-effort ordering; these are not FIFO queues, so cross-record ordering is not guaranteed and is not relied on.
- **Expected payload shape:** Each failure record carries the name of the IoT Rule whose action failed, the inbound device topic that matched the rule, a trace identifier, the publishing client identifier (or a placeholder value when AWS IoT Core could not resolve one), the original message payload Base64-encoded, and a list of one or more individually failed actions. Each failed-action entry identifies the action type (a queue delivery, an events-table write, an archival-stream write, or a function invocation), the specific target resource for that action (the queue, table, stream, or function identifier), and a description of the error AWS IoT Core recorded when the action first ran.

## Failure Message Handler Upstream Dependencies

- **Producer:** AWS IoT Core's own rule-action error path. Every AWS Message Routing Rule created or updated through [F08](../features/feature-aws-message-routing-rules.md) — including legacy rules — is configured with this service's queue as its error action: the plain-text queue for ordinary rules, and the encoded queue for rules that have the Base64-encode flag enabled.
- **Preconditions for the trigger to arrive:** A device must publish a message that matches an active rule's topic selection, and at least one of that rule's configured actions must fail synchronously when AWS IoT Core attempts it — a per-rule consumer queue delivery, the platform events-store write, the archival-stream buffer write, or (for system lifecycle/shadow topics and customer parser functions) a function invocation. A rule's MQTT republish action is **not** one of the recognized failed-action types this service retries, so a republish failure does not land in either error queue in a form this service acts on (see [AWS Message Routing Rules — Failed Action Recovery Workflow](../features/feature-aws-message-routing-rules.md)).
- `[Requires Clarification: whether Disaster Recovery resource-replication failures — described in platform release documentation as being "published to Failure Queues in DynamoDB JSON format" for a "Failure Queue processor" — are delivered to these same two error queues or to a separate queue not covered by this service]`

## Failure Message Handler Processing Steps

On a successful run, the Failure Message Handler performs the following for every record in the batch:

1. Parse the failure record and decode the original Base64 payload.
2. Resolve the publishing client identifier and, where applicable, an event type. For an ordinary rule failure, the event type comes from the decoded payload's own event-type field when present. For the platform's dedicated shadow-events rule specifically, when the client identifier is missing or a placeholder, it is instead derived from the device identifier segment of the shadow topic, and the event type (for example, an update-delta or a delete-accepted event) is derived from the trailing segments of the shadow topic.
3. Compute the record's received time from the moment the error queue **first received** the failure — not from the device's original publish time — and assemble a canonical retry message carrying the client id, received epoch/UTC time, topic, trace id, the message payload (decoded or still-encoded, matching which queue triggered the run), and the resolved event type when one was found.
4. For each individually failed action listed in the record, replay it according to its type:
   - A failed queue delivery is retried by resending the canonical message to its original target consumer queue.
   - A failed events-table write is retried by writing a record to the named table. For a recognized platform license-notification topic specifically, the client id is derived from the topic path and the trace id is derived from an event identifier inside the decoded payload rather than from the record's own trace field.
   - A failed archival-stream write is retried by putting the canonical message to the named delivery stream.
   - A failed function invocation — whether a customer parser (Custom Function) or a system lifecycle/shadow event function — is retried by invoking the named function synchronously with the canonical message. The replay is treated as failed if the invocation call itself errors or if the invoked function reports an internal execution error.
   - A failed-action type the service does not recognize is logged as an error and skipped; it does not stop processing of the rest of the record.
5. Once every listed failed action for the record has been attempted (or skipped as unrecognized), the record is deleted from its source error queue.

There is no region- or feature-flag-driven branching in this processing beyond selecting the plain-text vs. encoded queue URL to delete the processed record from, which is determined by which of the two triggers invoked the run.

## Failure Message Handler Downstream Outputs and Side Effects

- **Per-rule/per-group consumer SQS queues:** Receive the replayed canonical message when the originally failed action was a queue delivery. This is the same queue a consuming application would have received the message on had the first delivery attempt succeeded.
- **Regional platform events table:** Receives a newly written record when the originally failed action was an events-table write. This service is the source of any "recovered" event row that exists only because the rule's first attempt to write it failed.
- **Archival delivery stream (Firehose):** Receives the replayed message as a new record when the originally failed action was a stream write. From there it follows the same downstream archival path (interim storage, then forwarding into DataOcean or File Service) as a successful first-attempt archival write.
- **Target AWS Lambda function:** Invoked synchronously when the originally failed action was a function invocation — either a customer parser function or the platform's own system lifecycle/shadow event processing function. This service does not inspect or forward whatever the invoked function itself produces, beyond checking whether that invocation reported an internal error.
- This service owns no independent store of its own; every output above is simply a second delivery attempt against the same destination the original rule action targeted.

## Failure Message Handler Failure, Retry, and Dead-Letter Behavior

- **Transient failure during replay:** If replaying any of the four recognized action types raises an error (for example, the target queue, table, stream, or function call itself fails), that error propagates out of the record's processing. The record is **not** deleted from its source error queue in that case, leaving it eligible for standard SQS redelivery governed by that queue's own visibility timeout and redrive configuration. `[Requires Clarification: configured visibility timeout, maximum receive count, and dead-letter queue/redrive target for the plain-text and encoded error queues; this is infrastructure configuration not present in the inspected application repositories]`
- **Partial-batch behavior:** This service does not use partial-batch-failure reporting. A single invocation processes multiple records sequentially, deleting each one individually as it completes successfully. If a later record in the batch throws during replay, the invocation itself fails; only the records that had **not yet been deleted** at that point become eligible for redelivery, while records already deleted earlier in the same invocation are not reprocessed.
- **Dead-letter destination:** No application-level dead-letter queue or table dedicated to this service was found in the inspected source or configuration; recovery from a persistently failing record depends entirely on the underlying error queue's own redrive policy. `[Requires Clarification: whether a secondary dead-letter destination exists once a message exhausts the error queue's redrive count]`
- **Self-healing / suppression:** This service has no self-healing or false-positive-suppression logic (unlike, for example, the Azure Outbound DL Processor's resolved-delivery suppression). Every failure record that reaches it is always replayed in full.
- **Unrecognized failed-action type:** Treated as a soft failure. It is logged as an error but does not throw, so the rest of the record's listed actions still run and the record is still deleted from the error queue afterward.

## Failure Message Handler Idempotency and Ordering

- **Reprocessing safety varies by action type.** Because the error queues are standard (non-FIFO) queues with at-least-once delivery, the same failure record can be delivered more than once, and each delivery independently replays its listed actions again:
  - A duplicate queue-delivery replay sends a second, visibly duplicate message to the consumer queue unless the consuming application de-duplicates on its own.
  - A duplicate function-invocation replay triggers a second invocation of the target function, with the same duplicate-handling burden placed on that function.
  - A duplicate events-table write replay is effectively self-correcting: each retried write for the same topic/client context reconstructs and overwrites the same logical record rather than creating an additional one.
  - A duplicate archival-stream replay produces an additional record in the stream (and ultimately an additional archived message), since stream puts are append-only.
- **Message order does not matter for correctness.** Each record is processed independently based on its own topic, client, and trace context; this service does not depend on seeing failures for the same device, rule, or topic in their original chronological order, and no ordering guarantee is provided by the underlying standard queues.

## Failure Message Handler State Owned and Observable

- This service owns no logical entity or store fields of its own. It only reconstructs the same record shape (client id, epoch time, received UTC time, topic, trace id, message, and event type when resolved) that the original rule action would have produced on a successful first attempt.
- A QA engineer verifying recovery should check the same destination the original rule action targeted:
  - For a recovered events-table write, check the regional events table for the expected record.
  - For a recovered archival-stream write, check the archival stream's downstream output (interim storage, then the DataOcean/File Service destination).
  - For a recovered queue delivery, check the target consumer queue for the replayed message.
  - For a recovered function invocation, check that invoked function's own observable side effects.
- Backlog or failure can be observed indirectly through the depth of the plain-text and encoded error queues, and through the absence of an expected record/message/invocation in the appropriate downstream destination. `[Requires Clarification: whether dedicated metrics or alarms exist for error-queue backlog depth or replay failure counts]`

## Failure Message Handler Multi-Region, Multi-Group, and DR Behavior

- **Region:** The plain-text and encoded error queues are account/region-scoped rather than per-Device-Group or per-rule scoped. Every AWS Message Routing Rule created in a given account and region shares the same two error queues, regardless of which Device Group owns the rule.
- **Multi-group:** Not applicable at this service's own level of behavior — the service does not resolve or fan the failure record out to multiple Device Groups; it only replays the single action/target already recorded in the failure envelope it received.
- **Disaster Recovery:** This service's recovery path is AWS-only; Azure IoT Hub Routes have no equivalent shared error-queue or replay mechanism. `[Requires Clarification: whether Disaster Recovery resource-replication failures, described in platform release documentation as routed to a "Failure Queue processor," are handled by this same service or by a separate processor]`

## Related Knowledge Base Documents

- [AWS Message Routing Rules (F08)](../features/feature-aws-message-routing-rules.md)
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
