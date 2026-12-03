# EcoMonitor

Background task execution, status tracking, and KYC verification for EcoMonitor.

## Language

**Task**:
A unit of background or user-tracked work owned by a user, progressing forward through `Pending`, `Processing`, and `Completed`.
_Avoid_: Job, work item

**AuditLog**:
An immutable record of a **Task**'s creation or status transition, capturing `previous_status` and `new_status`.
_Avoid_: History, event log

**KYCDocument**:
A user-submitted identity document payload evaluated during a verification **Task**.
_Avoid_: Doc data, verification payload
