# Automated KYC Verify

Background task execution, status tracking, and KYC verification for Automated KYC Verify.

## Language

**Task**:
A unit of background or user-tracked work owned by a user, progressing forward through `Pending`, `Processing`, and `Completed`.
_Avoid_: Job, work item

**AuditLog**:
An immutable record of a **Task**'s creation or status transition, capturing `previous_status` and `new_status`.
_Avoid_: History, event log

**KYCSubmission**:
An uploaded Aadhaar document plus the holder's claimed name, attached to a KYC **Task**. Stores only the last 4 Aadhaar digits. Kept permanently (not purged).
_Avoid_: KYCDocument, doc data, verification payload

**Verification provider**:
The online service that runs the UIDAI OTP consent flow (`surepass`, or the offline `mock`). Selected by `KYC_PROVIDER`.
_Avoid_: Vendor, KYC API

**Aadhaar KYC flow**:
Upload + number → provider sends OTP (**Task** `Pending`) → user submits OTP (`Processing`) → provider returns UIDAI profile, names compared (`Completed`, `verified` true/false).
