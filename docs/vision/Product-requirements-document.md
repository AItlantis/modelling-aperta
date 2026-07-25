# modelling-aperta, I2 Verification Pilot: Product Requirements Document

**Nature:** initial product specification for a bounded verification pilot, not a build brief for the OSM-to-Aimsun/SUMO layer as a whole
**Status:** Draft, to be validated by the aimsun-psp osmimporter pipeline owner and modelling-aperta maintainers
**Version:** 0.1, 25 July 2026
**Upstream document:** docs/vision/Business-need-design-brief.md
**Consistency matrix:** None exists for this doc set

---

## 1. Purpose and scope

This document translates the modelling-aperta Business Need and Design Brief into testable requirements for one bounded piece of work: an independently reviewed verification of the I2 full-city reverse-pair-deduplication assumption, plus the naming of the import-tooling boundary that blocks reproducing it. It forms a basis for the verification author's method, the aimsun-psp osmimporter pipeline owner's review, and the durable record this pilot produces.

It does not replace:

- the business-need / design brief, which explains the why and the journeys;
- any detailed architecture decisions for the OSM-to-Aimsun/SUMO layer, none of which this pilot is authorized to make;
- interface specifications, since this pilot has no UI deliverable (see §11 Non-functional requirements and the brief's §14);
- API contracts;
- technical test plans beyond what §14 (TEST) requires for this pilot's own verification;
- docs/handoff.md itself, which remains the source of the question this pilot answers, not the answer.

This PRD obligates only the bounded pilot the brief scopes. It does not obligate work on the other nine open handoff items, on reconciling the unmerged `codex/osm-network-components` branch, or on the core accessibility library, which needs no work from this brief.

---

## 2. Traceability to upstream documents

| Upstream document | Relevant sections | What this PRD obligates |
|---|---|---|
| Business-need-design-brief.md | §1, §3 | The bounded scope: verify I2 only, do not touch the other nine open items, do not extend the core library, no automated approval |
| Business-need-design-brief.md | §4, §5 | The two user journeys (pipeline owner, verification author) become FR and HITL requirements |
| Business-need-design-brief.md | §6, §7, §8 | The need-to-result cycle and verification-pilot structure become the INT and DATA requirements |
| Business-need-design-brief.md | §9, §10 | The AI-agent boundary and evidence/review rules become SEC and OBS requirements |
| Business-need-design-brief.md | §11, §14, §15 | Functional scope by user and expected deliverables become FR and TEST requirements |
| Business-need-design-brief.md | §12 | The parking lot becomes this document's §18 Current exclusions |
| Business-need-design-brief.md | §17 | The five open questions (OPN-001..005) become this document's §19 Blocking open decisions |

Every requirement below carries a **Source** field pointing back to one of these sections, or to an explicitly logged open question (see §19) when the upstream decision is not yet made.

---

## 3. Normative language

This document uses RFC 2119-style keywords. Each requirement statement uses **exactly one** keyword class to express its obligation:

- **MUST**: obligation required for acceptance of the scope concerned.
- **MUST NOT**: explicitly forbidden behavior.
- **SHOULD**: important requirement; deviation allowed only by documented decision.
- **MAY**: optional or progressive capability.

### Priority

| Priority | Interpretation |
|---|---|
| **P0** | Required for the I2 verification pilot to be accepted |
| **P1** | Important for a complete, well-documented pilot outcome |
| **P2** | Improvement that can be deferred without blocking pilot acceptance |

### Status-ladder discipline

- **CURRENT**: the requirement targets a capability that exists in the codebase or design today, but is not yet proven in production use.
- **OPERATIONAL**: the requirement targets a capability already proven in real use; only use this word when there is evidence, not aspiration.
- **EMERGING**: the requirement targets a capability under active but incomplete construction; the requirement text names the gap that keeps it from being CURRENT.
- **TARGET**: the requirement targets a capability planned but not yet started; the requirement text says so (e.g. "once the tooling boundary is named and workable, the system MUST...").
- **PROPOSED**: the requirement targets a capability that is only a candidate direction, not yet committed; treated with the same caution as an open decision (see §19).
- **DEFERRED**: named in the parking lot, out of this pilot's scope, kept visible so it is not mistaken for closed.
- **LEGACY**: not used in this document; no capability here is being retired.

Most requirements in this PRD are Emerging or Target, because the pilot itself has not yet run: the `reverse_pair_classifier` module and the Riyadh full-city data exist, but the verification, the durable record, and the tooling-boundary decision do not yet exist. Requirements are marked Operational only where the underlying capability (for example, the module's existence, or the antagonist-review documentation pattern) is already proven in this repo's own record.

---

## 4. Definitions and actors

| Term | Definition |
|---|---|
| I2 | The handoff's own identifier for the full-city reverse-pair-deduplication no-op assumption, the single largest of the ten open items in docs/handoff.md §9 |
| Verification record | The new, durable, dated, repo-owned document or entry this pilot produces, distinct from docs/handoff.md |
| Calculated result | What the `reverse_pair_classifier` logic actually did when run against real Riyadh full-city data, before any interpretation |
| Interpretation | Any reading of the calculated result as acceptable, concerning, or inconclusive, kept visibly distinct from the calculated result itself |
| Import-tooling boundary | The named decision on where the Riyadh import tooling (currently partly in an unversioned `C:\tmp` directory) should live: in modelling-aperta, in aimsun-psp, or at an explicit shared boundary |
| Sign-off | The aimsun-psp osmimporter pipeline owner's recorded acceptance or rejection of the verification result, carrying their identity and a date |

| Actor | Description |
|---|---|
| aimsun-psp osmimporter pipeline owner | The accountable reviewer; confirms data and method before the check runs, reviews the result, signs off |
| Verification author | Runs the I2 check, documents method and result, proposes the tooling boundary, submits for review |
| Transport modeller / accessibility analyst | Unaffected by this pilot; continues calling the core accessibility library as before |
| Assisting AI agent | Optional, single, visible assistant to the verification author; never an independent reviewer, never a decision authority (business-need brief §9) |

---

## 5. Requirement entry format

Every requirement below is an `### ID - Title` heading followed by, in order: a Statement (exactly one RFC-2119 keyword expressing a testable obligation), a Rationale (why this exists, linked to a risk or a cost of the status quo), a Source (a Business Need section, or a logged open question if not yet decided), a Priority (P0/P1/P2), Dependencies (other requirement IDs, or "None"), a Maturity (Current/Operational/Emerging/Target/Proposed, naming the blocking dependency if not Operational), a list of observable and testable Acceptance criteria, a Validation method, Related risks, Related architecture, Related plan items, and a Status. IDs are sequential within each family and are never renumbered across families.

---

## 6. Business requirements (BR)

Product-level obligations following directly from the business need: what this pilot must be organized around, what it must never do to the pipeline owner's authority, and what it must not conflate.

### BR-001 - I2 is the sole verification target

**Statement:** This pilot MUST scope its verification work to the I2 full-city reverse-pair-deduplication no-op assumption and MUST NOT extend to any of the other nine open items in docs/handoff.md §9 without a separate, explicit decision to do so.
**Rationale:** Bundling additional open items would dilute the evidence discipline the business-need brief requires (§3 Product boundaries: "must not reopen or attempt to close any of the other nine open items... as part of this pilot").
**Source:** Business Need §3, §12
**Priority:** P0
**Dependencies:** None
**Maturity:** Target; the pilot has not yet run, so this scoping discipline is a commitment, not yet an observed fact.

**Acceptance criteria:**
- The durable verification record produced by this pilot names exactly one handoff item (I2) as its subject.
- No commit or record produced under this pilot's authority closes, revises, or comments on the acceptance status of any of the other nine handoff items.
- Any request to widen scope during the pilot is logged as a separate decision, not silently absorbed.

**Validation method:** Manual review of the verification record's stated scope against docs/handoff.md §9's ranked list.
**Related risks:** Scope creep diluting the evidence discipline established for the first item.
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

### BR-002 - Core accessibility library remains untouched

**Statement:** This pilot MUST NOT modify, extend, or otherwise change any module of the core path-first accessibility library.
**Rationale:** The core library is already mature (844 test functions, published benchmark) and needs no work from this brief; touching it would exceed the pilot's mandate and risk destabilizing a proven capability for no verification benefit.
**Source:** Business Need §1, §3
**Priority:** P0
**Dependencies:** None
**Maturity:** Operational; the boundary itself is already true of the repo's structure (core library and OSM-to-Aimsun layer are separate module families) and this requirement only makes the existing separation binding on this pilot's conduct.

**Acceptance criteria:**
- No diff produced under this pilot touches any module outside the OSM-to-Aimsun/SUMO layer (`network_identity`, `network_entities`, `reverse_pair_classifier`, `junction_clustering`, `junction_setback`, `network_package`/`builder`, `aimsun_export`, `sumo_export`, `export_parity`, `sumo_shadow` family) and its verification/documentation artifacts.
- The pilot's durable record explicitly states the core library was not touched.

**Validation method:** Diff review against the module family list above.
**Related risks:** Maturity conflation (business-need brief §2.2, risk 3).
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

### BR-003 - Verification result does not imply layer-wide production readiness

**Statement:** The durable verification record MUST state explicitly that a confirmed I2 result applies only to the I2 assumption, and MUST NOT be represented, by any party, as evidence that the OSM-to-Aimsun/SUMO layer as a whole is production-proven.
**Rationale:** The business-need brief treats "very high" risk-level claims of layer-wide production readiness as entirely out of this pilot's authorization (brief §9.4); a single verified item must not be allowed to imply a broader claim it does not support.
**Source:** Business Need §3, §9.4
**Priority:** P0
**Dependencies:** None
**Maturity:** Target; this constraint applies to a record that does not yet exist.

**Acceptance criteria:**
- The verification record contains a stated boundary sentence limiting its finding to I2.
- No summary derived from this pilot (in a commit message, a status update, or elsewhere) claims or implies the OSM-to-Aimsun layer is production-proven as a whole.

**Validation method:** Text review of the verification record and any summary artifacts referencing it.
**Related risks:** Maturity conflation; overclaiming from a bounded result.
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

---

## 7. Functional requirements (FR)

User-facing capabilities mapped to the two journeys in the business-need brief §5: the pipeline owner's review journey and the verification author's execution journey.

### FR-001 - Run the I2 check against real full-city data

**Statement:** The verification author MUST run the reverse-pair-deduplication check using the `reverse_pair_classifier` module against the real Riyadh full-city GPKG and model rows already in hand (the 250,755-link full-city case referenced in docs/handoff.md), not against a smaller synthetic or partial-scale substitute.
**Rationale:** The handoff's own flagged gap is specifically that reverse-pair-dedup was verified only at smaller scale; a check against synthetic or partial data would not close it.
**Source:** Business Need §5.2 steps 2-3, §6.3
**Priority:** P0
**Dependencies:** None
**Maturity:** Emerging; the module and the data both exist today, but the specific full-city run this requirement describes has not yet been executed. The blocking dependency is scheduling the run itself, not a missing capability.

**Acceptance criteria:**
- The check is run against the 250,755-link full-city GPKG and model rows, not a smaller dataset.
- The code version checked (main or the unmerged `codex/osm-network-components` branch, per OPN-001) is recorded alongside the result.
- If the data in hand proves insufficient to check I2 conclusively, this is flagged plainly rather than proceeding on a weaker substitute without saying so (business-need brief §10).

**Validation method:** Inspection of the verification record for dataset identity, row counts, and code version, cross-checked against docs/handoff.md's own dataset description.
**Related risks:** Risk 1 in business-need brief §2.2 (unverified full-city assumption in active use).
**Related architecture:** `src/aperta/reverse_pair_classifier.py`.
**Related plan items:** None.
**Status:** Draft, to be validated

### FR-002 - Document method and result with file:line-level evidence

**Statement:** The verification author MUST document the check's method and result using file:line-level evidence, in the same style as the existing antagonist-reviewed handoff record.
**Rationale:** The business-need brief requires the same evidentiary rigor already established for the original handoff (§5.2 step 4), not a lighter-weight substitute.
**Source:** Business Need §5.2 step 4, §7
**Priority:** P0
**Dependencies:** FR-001
**Maturity:** Target; no such record yet exists for I2 specifically.

**Acceptance criteria:**
- The verification record cites specific file:line evidence for both the method used and the observed result.
- The record states whether the no-op assumption held, was revised, or requires a different approach.
- The calculated result is stated separately from any interpretation of what it means (business-need brief §6.5).

**Validation method:** Manual review of the verification record's evidentiary style against docs/handoff.md's existing pattern.
**Related risks:** Risk 2 in business-need brief §2.2 (non-reproducible verification).
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

### FR-003 - Pipeline owner reviews and accepts or rejects the result

**Statement:** The aimsun-psp osmimporter pipeline owner MUST review the verification record and record an explicit accept-or-reject decision before the I2 result is treated as closed.
**Rationale:** The pipeline owner is the sole accountable reviewer of the verification outcome (business-need brief §4); no result is closed by the verification author's own claim of success.
**Source:** Business Need §4, §5.1 steps 4 and 6
**Priority:** P0
**Dependencies:** FR-002
**Maturity:** Target; depends on FR-002 producing a record to review.

**Acceptance criteria:**
- The verification record carries a field recording the pipeline owner's decision (accept, reject, or needs revision).
- The decision carries the pipeline owner's identity and a date.
- No downstream artifact treats the I2 result as accepted before this field is populated.

**Validation method:** Field-presence check on the verification record; interview confirmation with the pipeline owner.
**Related risks:** Risk 4 in business-need brief §2.2 (stale evidence read as closed).
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

### FR-004 - Name the import-tooling boundary

**Statement:** The verification author MUST name, in the verification record, where the Riyadh import tooling that produced and would reproduce the full-city case should live: in modelling-aperta, in aimsun-psp, or at an explicit shared boundary, and the pipeline owner MUST confirm the named boundary is workable.
**Rationale:** Import tooling currently lives partly in an unversioned `C:\tmp` directory, which blocks reproducing this pilot's own verification; the business-need brief requires naming the boundary even if the move itself is not yet executed.
**Source:** Business Need §3, §5.1 step 5, §7
**Priority:** P0
**Dependencies:** None
**Maturity:** Target; the boundary decision has not yet been made. The blocking dependency is OPN-002 (business-need brief §17), which assigns the decision jointly to the pipeline owner and modelling-aperta maintainers.

**Acceptance criteria:**
- The verification record names one of the three candidate locations (in-repo, in aimsun-psp, or a named shared boundary) as the proposed target.
- The pipeline owner's confirmation that the named boundary is workable is recorded alongside the proposal.
- The record does not claim the move itself has been executed unless it has.

**Validation method:** Field-presence check on the verification record.
**Related risks:** Risk 2 in business-need brief §2.2 (non-reproducible verification).
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

---

## 8. Integration requirements (INT)

This pilot has no automated orchestration layer standing between the verification author and the pipeline owner (business-need brief §6.4: "there is no automated pipeline or orchestration layer standing between them for this pilot"). The requirements below cover the one integration boundary that does exist: modelling-aperta's relationship to aimsun-psp as the consumer of the OSM-to-Aimsun layer's output.

### INT-001 - modelling-aperta remains an ordinary one-way library dependency

**Statement:** This pilot MUST NOT have modelling-aperta or any code produced under it make or automate the decision of whether an Aimsun import is trusted; that decision remains aimsun-psp's, exercised by its osmimporter pipeline owner.
**Rationale:** modelling-aperta is reached indirectly through aimsun-psp's pipelines and is not an orchestration layer or independent decision-maker (business-need brief §3, §4 opening framing); the ecosystem's architecture record classifies this connection as an ordinary one-way library dependency.
**Source:** Business Need §3, §4
**Priority:** P0
**Dependencies:** None
**Maturity:** Operational; this is already the structural relationship between the two repos, and this requirement only binds this pilot's conduct to it.

**Acceptance criteria:**
- No code or record produced by this pilot causes an Aimsun import to proceed or be blocked automatically.
- The verification record's sign-off field is populated by the pipeline owner, not inferred from a passing check alone.

**Validation method:** Review of any code changes for automated trust decisions; confirmation the sign-off step in FR-003 is human-populated.
**Related risks:** None additional beyond BR-003.
**Related architecture:** aimsun-psp osmimporter pipeline (external to this repo).
**Related plan items:** None.
**Status:** Draft, to be validated

---

## 9. Data requirements (DATA)

### DATA-001 - Riyadh full-city data as the verification's evidence base

**Statement:** The verification MUST use the Riyadh full-city GPKG and model rows already referenced in docs/handoff.md as its primary evidence base, and MUST flag explicitly if additional data beyond what is already in hand proves necessary to check I2 conclusively.
**Rationale:** The business-need brief scopes this pilot to data already in hand (§1, §3); requiring new data collection would exceed the bounded mandate unless the existing data proves insufficient.
**Source:** Business Need §3, §7, §17 OPN-003
**Priority:** P0
**Dependencies:** FR-001
**Maturity:** Current; the data itself already exists and is referenced in docs/handoff.md, though whether it suffices for a conclusive I2 check is an open question (OPN-003) the verification author must resolve during the run.

**Acceptance criteria:**
- The verification record identifies the exact GPKG and model-row dataset used, matching or explicitly extending what docs/handoff.md references.
- If the existing data proves insufficient, this is stated plainly in the record rather than silently substituting a weaker dataset.

**Validation method:** Cross-check of the verification record's stated dataset against docs/handoff.md's dataset description.
**Related risks:** Risk 1 in business-need brief §2.2.
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

### DATA-002 - Verification record as a distinct, durable artifact

**Statement:** The verification record MUST be persisted as a new, dated, repo-owned document or entry, distinct from docs/handoff.md, and MUST remain traceable back to the specific handoff item (I2) it answers.
**Rationale:** The business-need brief requires a durable record distinct from the dated handoff document, so a reader can tell "open" still means open until this record supersedes it for I2 specifically (§2.1, §2.3, §7).
**Source:** Business Need §2.3, §7, §10
**Priority:** P0
**Dependencies:** FR-002
**Maturity:** Target; this record does not yet exist.

**Acceptance criteria:**
- The verification record lives at a distinct, named location in the repo, not as an edit to docs/handoff.md itself.
- The record links back explicitly to the I2 item in docs/handoff.md §9's ranked list.
- The record carries a date and the verification author's identity.

**Validation method:** File-existence and cross-reference check.
**Related risks:** Risk 4 in business-need brief §2.2 (stale evidence read as closed).
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

---

## 10. Security requirements (SEC)

### SEC-001 - AI agent write-boundary confinement during verification

**Statement:** Any AI agent assisting the verification author MUST NOT modify the `reverse_pair_classifier` module, or any other OSM-to-Aimsun code, as part of assisting with the verification.
**Rationale:** The business-need brief explicitly prohibits "silently modify[ing] the reverse_pair_classifier module or any other OSM-to-Aimsun code as part of 'verifying' it" (§9.3); modifying the code under test would invalidate the verification.
**Source:** Business Need §9.3, §12
**Priority:** P0
**Dependencies:** None
**Maturity:** Target; no verification run has yet occurred for this AI boundary to be tested against.

**Acceptance criteria:**
- No commit attributed to an assisting AI agent during this pilot touches `src/aperta/reverse_pair_classifier.py` or any other OSM-to-Aimsun module.
- The verification record states explicitly that the code under test was not modified during the check.

**Validation method:** Diff review of any AI-attributed changes during the pilot's timeframe.
**Related risks:** Trust and traceability risk (business-need brief §12 parking-lot table, "silent modification" row).
**Related architecture:** `src/aperta/reverse_pair_classifier.py`.
**Related plan items:** None.
**Status:** Draft, to be validated

### SEC-002 - No unilateral AI approval of the verification result

**Statement:** No AI agent MUST declare the I2 assumption confirmed, revised, or closed on its own authority; only the aimsun-psp osmimporter pipeline owner's recorded sign-off may close the item.
**Rationale:** Direct restatement of the business-need brief's prohibited-actions list (§9.3) and its Very High risk-control row (§9.4), which places "declaring the OSM-to-Aimsun layer production-proven" and any autonomous closure decision entirely outside this pilot's AI authorization.
**Source:** Business Need §9.3, §9.4
**Priority:** P0
**Dependencies:** FR-003
**Maturity:** Target; enforced by process discipline once the verification record exists, not yet exercised.

**Acceptance criteria:**
- No verification record is treated as accepted, in any downstream reference, without the pipeline owner's populated sign-off field (per FR-003).
- Any AI-drafted summary of the result is labeled as a proposed finding, not an accepted decision, until sign-off occurs.

**Validation method:** Review of the verification record's sign-off field and any AI-drafted summaries preceding it.
**Related risks:** Risk of AI overreach into a human-reserved decision.
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

---

## 11. Non-functional requirements (NFR)

### NFR-001 - No new interface design required

**Statement:** This pilot MUST NOT require new UI, wireframes, prototypes, or a design decision matrix; its deliverable is a durable, repo-owned document or equivalent structured record.
**Rationale:** The business-need brief states explicitly that this pilot's output is a document, not a screen or dashboard (§14), and that no wireframes are warranted (§15).
**Source:** Business Need §14, §15
**Priority:** P0
**Dependencies:** None
**Maturity:** Operational; this is a scoping constraint on the pilot's deliverable form, true by definition once the pilot is understood as document-only.

**Acceptance criteria:**
- No UI mockup, wireframe, or design decision matrix is produced as part of this pilot's deliverables.
- The verification record is a document or structured record, not a rendered screen.

**Validation method:** Review of the pilot's deliverable list against the business-need brief §15.
**Related risks:** None.
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

### NFR-002 - Cost and effort baseline captured

**Statement:** The verification author SHOULD record the time and effort this first I2 verification cost, as a baseline for judging whether the same process is worth repeating for the other nine open handoff items.
**Rationale:** The business-need brief frames this pilot's outcome as partly establishing a baseline, not only closing I2 itself (§2.3, §13, §15 deliverable 5).
**Source:** Business Need §2.3, §13, §15
**Priority:** P1
**Dependencies:** FR-002
**Maturity:** Target; no baseline yet exists because the pilot has not run.

**Acceptance criteria:**
- The verification record or an accompanying note states the elapsed time and effort spent on the I2 verification.
- This baseline is stated in a form a future reader could compare against a later handoff-item verification.

**Validation method:** Presence check on the verification record's cost/effort statement.
**Related risks:** None additional.
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

---

## 12. Observability requirements (OBS)

### OBS-001 - Traceable link from verification record to handoff item

**Statement:** The verification record MUST make it possible to identify which specific item from docs/handoff.md's ranked open-gap list it answers.
**Rationale:** Without this link, a future reader cannot tell whether a given verification record closes I2 specifically or some other item; the business-need brief requires this traceability explicitly (§10, §11 cross-cutting capabilities).
**Source:** Business Need §10, §11
**Priority:** P0
**Dependencies:** DATA-002
**Maturity:** Target; depends on DATA-002's record existing.

**Acceptance criteria:**
- The verification record cites the I2 item by its handoff-document reference (docs/handoff.md §9, biggest-assumption ranking).
- A reader can navigate from the verification record to the original handoff finding and back.

**Validation method:** Cross-reference check.
**Related risks:** Risk 4 in business-need brief §2.2 (stale evidence read as closed).
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

### OBS-002 - Calculated result kept distinct from interpretation and decision

**Statement:** The verification record MUST visibly distinguish three things: the calculated result of running the reverse-pair-dedup check, any interpretation (AI-assisted or otherwise) of what that result means, and the pipeline owner's accepted decision.
**Rationale:** This three-way distinction is a named, repeated requirement across the business-need brief (§6.5, §9.5, §10) and mirrors the ecosystem's general pattern of not letting a calculated result silently become a decision.
**Source:** Business Need §6.5, §9.5, §10
**Priority:** P0
**Dependencies:** FR-002, FR-003
**Maturity:** Target; no record yet exists to check this against.

**Acceptance criteria:**
- The verification record has separately labeled sections or fields for the calculated result, any interpretation, and the pipeline owner's decision.
- No section presents an interpretation as if it were the calculated result itself, or a proposed finding as if it were the accepted decision.

**Validation method:** Structural review of the verification record's sections.
**Related risks:** Risk of conflating a proposed finding with an accepted decision.
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

---

## 13. Human-in-the-loop requirements (HITL)

### HITL-001 - Pipeline owner confirms data and method before the check runs

**Statement:** The aimsun-psp osmimporter pipeline owner MUST confirm the dataset and method to be used before the verification author runs the I2 check.
**Rationale:** Confirming data and method up front means the result cannot later be disputed on the grounds of using the wrong evidence (business-need brief §8 step 3, §5.1 step 2).
**Source:** Business Need §5.1 steps 1-2, §8 step 3
**Priority:** P0
**Dependencies:** DATA-001
**Maturity:** Target; no confirmation has yet occurred because the pilot has not started.

**Acceptance criteria:**
- A recorded confirmation from the pipeline owner (of dataset and method) exists and predates the check's execution timestamp.
- If the pipeline owner is unavailable, the pilot does not proceed on an unconfirmed substitute without flagging it (see OPN-004).

**Validation method:** Timestamp comparison between the confirmation record and the check's execution record.
**Related risks:** Dispute risk over evidence validity.
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

### HITL-002 - Explicit sign-off gates acceptance

**Statement:** The I2 verification result MUST NOT be treated as accepted, in any repo record or downstream reference, until the aimsun-psp osmimporter pipeline owner's explicit sign-off is recorded.
**Rationale:** This is the pilot's central human-authority guarantee; the business-need brief states the pipeline owner is the "sole accountable reviewer of the verification outcome" (§4) and that no AI agent or automated process may decide this on its own (§3, §9.3).
**Source:** Business Need §3, §4, §9.3
**Priority:** P0
**Dependencies:** FR-003, SEC-002
**Maturity:** Target; this gate has not yet been exercised.

**Acceptance criteria:**
- No downstream artifact (a status update, a follow-on decision, a future handoff reference) treats the I2 result as closed before the sign-off field (FR-003) is populated.
- The sign-off carries the pipeline owner's identity and a date, not an inferred or assumed approval.

**Validation method:** Audit of the verification record's sign-off field and any downstream references to the I2 result.
**Related risks:** Risk 4 in business-need brief §2.2; AI overreach risk.
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

### HITL-003 - Verification author cannot unilaterally close the item

**Statement:** The verification author MUST submit the I2 result to the pipeline owner for review and MUST NOT declare the item closed unilaterally.
**Rationale:** The business-need brief's authority matrix (§4) explicitly limits the verification author to proposing a finding, not approving it; the journey (§5.2 step 6) ends in submission, not self-declared closure.
**Source:** Business Need §4, §5.2 step 6
**Priority:** P0
**Dependencies:** FR-002
**Maturity:** Target; not yet exercised.

**Acceptance criteria:**
- The verification record's status field, prior to pipeline-owner sign-off, reads as "proposed" or equivalent, never "closed" or "accepted."
- No commit message or record attributed to the verification author alone declares the I2 item resolved.

**Validation method:** Text review of the verification record's status field and commit history.
**Related risks:** Risk of the verification author's own claim of success being mistaken for acceptance.
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

---

## 14. Verification requirements (TEST)

### TEST-001 - Verification record completeness check

**Statement:** Before the pipeline owner's sign-off is sought, the verification record MUST be checked against the minimum content list in the business-need brief §7: the specific claim verified, the real data used, the method, the result, the reviewer's identity and sign-off field, and the record's location in the repo.
**Rationale:** A record missing any of these elements cannot support an accountable sign-off decision.
**Source:** Business Need §7, §15
**Priority:** P0
**Dependencies:** FR-002, DATA-002
**Maturity:** Target; no record yet exists to check.

**Acceptance criteria:**
- All six minimum elements from business-need brief §7 are present in the verification record before it is submitted for sign-off.
- Any missing element blocks submission rather than being silently omitted.

**Validation method:** Checklist review against business-need brief §7's list, performed before submission to the pipeline owner.
**Related risks:** Risk of an incomplete record being mistaken for a complete one.
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

### TEST-002 - Reverse-pair-dedup module behavior verified against real, not synthetic, data

**Statement:** The verification MUST confirm that the check exercised the `reverse_pair_classifier` module's actual behavior against real full-city Riyadh rows, distinguishing this from the existing 250k-row real run and 100k-row synthetic sanity run already on record, per docs/handoff.md.
**Rationale:** The handoff record itself distinguishes real-data runs from synthetic sanity checks; this pilot's value depends on running (or explicitly reusing, with justification) the real full-city case, not quietly substituting the synthetic one.
**Source:** Business Need §5.2 step 3; docs/handoff.md open-items record (research finding, open gap 10)
**Priority:** P0
**Dependencies:** FR-001
**Maturity:** Emerging; the module exists and prior real/synthetic runs exist, but the specific full-city verification run this pilot requires has not yet been executed or distinguished in a new record.

**Acceptance criteria:**
- The verification record states explicitly whether the run used real full-city data, the existing 250k-row real subset, or another dataset, and why.
- If the run reuses a prior dataset rather than executing a new one, this is stated plainly, not implied.

**Validation method:** Cross-check of the verification record's stated dataset against docs/handoff.md's description of prior runs.
**Related risks:** Risk 1 in business-need brief §2.2.
**Related architecture:** `src/aperta/reverse_pair_classifier.py`.
**Related plan items:** None.
**Status:** Draft, to be validated

### TEST-003 - Distinction between calculated result, interpretation, and decision is testable

**Statement:** The test for OBS-002's distinction MUST be a reviewable checklist item during pipeline-owner sign-off, not left to informal judgment.
**Rationale:** Making the three-way distinction (calculated result / interpretation / decision) a checked item, not an assumed property, is the only way to make OBS-002 and HITL-002 jointly enforceable.
**Source:** Business Need §6.5, §9.5, §10
**Priority:** P1
**Dependencies:** OBS-002, HITL-002
**Maturity:** Target; not yet exercised.

**Acceptance criteria:**
- The sign-off step includes an explicit checklist confirming the three elements are present and distinguishable.
- The pipeline owner's sign-off record references having checked this distinction.

**Validation method:** Review of the sign-off checklist against the verification record's structure.
**Related risks:** Risk of conflating a proposed finding with an accepted decision.
**Related architecture:** None.
**Related plan items:** None.
**Status:** Draft, to be validated

---

## 15. Minimal traceability

The expected traceability chain is:

```text
Business need
-> Shared concept
-> Requirement
-> Architecture component
-> Delivery batch
-> Acceptance criterion
-> Test
-> Controlled risk
```

For this pilot, "delivery batch" is a single unit: the I2 verification run and its durable record. Every P0 requirement above links to a section of the business-need brief, an owner (the verification author or the pipeline owner), the `reverse_pair_classifier` module where applicable, an acceptance criterion, and a risk named in the business-need brief §2.2 or §9.4.

---

## 16. Definition of Ready for a requirement

A requirement is **Ready** when:

- its statement uses exactly one clear normative modality (MUST / MUST NOT / SHOULD / MAY);
- the source and owner are identified, and it traces to a business-need section or a logged open question;
- dependencies and risks are known;
- the acceptance criteria are testable;
- the necessary business decisions are made, or explicitly flagged as blocking (§19);
- its Maturity field is set and, if not Operational, names the blocking dependency;
- the impact on permissions, audit, and accessibility is analyzed.

## 17. Definition of Done for a requirement

A requirement is **Done** when:

- the implementation is delivered in the target environment;
- the acceptance criteria are satisfied;
- the applicable automated and manual tests pass;
- the necessary logs and metrics exist;
- the user and technical documentation is updated;
- approved deviations are recorded;
- the owner accepts the result.

For this pilot, "Done" for a P0 requirement means the verification record exists, carries the pipeline owner's sign-off, and satisfies every acceptance criterion listed above; no requirement in this document is Done as of this PRD's publication.

---

## 18. Current exclusions

Out of the normative scope of this version:

- Verification, revision, or closure of any of the other nine open items in docs/handoff.md §9 (junction-consolidation tolerance, lane/speed default attribution, turning validity after consolidation, bridge/tunnel geometry as real z-geometry, wrong-name-kept frequency at merges, lanes:forward/backward capacity risk, UTF-8-codec backward compatibility, city-scale performance of `collapse_reverse_pairs`, and the live-Aimsun setNbLanes(1) clobber question).
- Reconciliation of the unmerged `codex/osm-network-components` branch with `main`.
- Any new product work on the OSM-to-Aimsun/SUMO layer beyond the I2 verification and the tooling-boundary naming.
- Any change to the core path-first accessibility library.
- Full execution of the Riyadh import-tooling move out of `C:\tmp`; this pilot only names the target boundary (FR-004), it does not obligate completing the move.
- Automatic or AI-only publication of the verification result without the pipeline owner's sign-off.
- Any client-facing or external publication of the verification result; its audience is the ecosystem itself.

---

## 19. Blocking open decisions

| ID | Decision | Affected requirements |
|---|---|---|
| OPN-001 | Which branch, `main` or the unmerged `codex/osm-network-components`, holds the code version this verification should check? | FR-001, TEST-002 |
| OPN-002 | Where should the Riyadh import tooling ultimately live: in modelling-aperta, in aimsun-psp, or at a named shared boundary? | FR-004 |
| OPN-003 | What data, beyond the 250,755-link full-city GPKG and model rows already referenced in the handoff, if any, is needed to check I2 conclusively? | DATA-001, FR-001 |
| OPN-004 | Who is the accountable reviewer if the aimsun-psp osmimporter pipeline owner is unavailable for this pilot's duration? | HITL-001, FR-003, HITL-002 |
| OPN-005 | Once I2 closes, does the pipeline owner want the next handoff item queued immediately, or should this pilot's cost baseline be reviewed first? | NFR-002, BR-001 |

---

## 20. Requirement family summary

| Family | Count | ID range |
|---|---|---|
| BR (Business requirements) | 3 | BR-001 to BR-003 |
| FR (Functional requirements) | 4 | FR-001 to FR-004 |
| INT (Integration requirements) | 1 | INT-001 |
| DATA (Data requirements) | 2 | DATA-001 to DATA-002 |
| SEC (Security requirements) | 2 | SEC-001 to SEC-002 |
| NFR (Non-functional requirements) | 2 | NFR-001 to NFR-002 |
| OBS (Observability requirements) | 2 | OBS-001 to OBS-002 |
| HITL (Human-in-the-loop requirements) | 3 | HITL-001 to HITL-003 |
| TEST (Verification requirements) | 3 | TEST-001 to TEST-003 |
| **Total** | **22** | |
