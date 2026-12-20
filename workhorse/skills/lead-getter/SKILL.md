---
name: lead-getter
description: Use to build a compliant prospect dataset from approved sources or user-provided exports and prepare cold-email-ready records. Never sends anything.
---

# Lead-Getter (v0.1; adapted from Agent-Harness-Lab workflows/lead-getter.md)

## Objective
Build a compliant prospecting dataset from approved web sources, user-provided lists and Apify exports, then prepare lead records for review.

## Required inputs
- Target customer profile: industry, geography, company size, buyer roles, exclusions.
- Approved source list and any export file paths.
- Compliance constraints: jurisdiction, opt-out language, suppression list, daily limits.
- Qualification rubric: must-have signals, disqualifiers, confidence threshold.

## Steps
1. Confirm scope and prohibited sources. Skip any source whose terms prohibit automated access and record why.
2. Import raw leads from approved CSV/JSON only. No scraping in v0.1.
3. Normalize to: company, website, contact name, role, email, source URL, fit signals, confidence, notes.
4. Deduplicate by domain and email.
5. Enrich only from permitted sources.
6. Score each record against the rubric.
7. Export reviewed CSV and a source-attributed summary.

## Outputs
`leads_normalized.csv`, `leads_review.md`, `suppression_checked.csv`, personalization notes by segment.

## Hard stops
- **Never send email.** Sending is an `approval_actions` item; output is a draft package only.
- Low email confidence: mark for manual review.
- Consent or jurisdiction unclear: exclude from outbound.
- Paid enrichment APIs are blocked by the $0 cap.
