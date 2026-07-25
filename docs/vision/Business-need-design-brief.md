# modelling-aperta: Business Need and Design Brief

**Recipients:** aimsun-psp osmimporter pipeline owner, modelling-aperta maintainers, ecosystem architecture reviewers
**Nature:** business framing and a bounded verification mandate, not a product build brief
**Status:** Draft for alignment
**Version:** 0.1, 25 July 2026
**Product:** modelling-aperta (core accessibility library, and its OSM-to-Aimsun/SUMO network-preparation layer)
**Upstream document:** docs/vision/Vision.md
**Downstream document:** docs/vision/Product-requirements-document.md

> This document sets out the business problem, the scope of work actually warranted today, the users involved, the one MVP-shaped journey the evidence supports, and the boundaries this work must respect. It does not replace `Product-requirements-document.md`, which will carry the testable obligations, detailed rules, acceptance criteria, and non-functional requirements for that journey.

---

## 1. Executive summary

modelling-aperta is a vendored fork of an external academic Python library, holding two capabilities at two different maturity levels in one repository. The core path-first, cross-modal accessibility library is mature: 844 test functions, three depth-graded example notebooks, a published benchmark, and a CHANGELOG entry noting the traffic-flow module is user-verified on real Swiss traffic-counter data. It needs no new product work. Sitting alongside it, on an unmerged branch, is a second, ecosystem-specific capability: OSM-to-Aimsun/SUMO governed network preparation, feeding aimsun-psp's osmimporter pipeline. This layer is real code, not a prototype, but it is not proven at production scale. The repo's own antagonist-reviewed handoff record, written against a real Riyadh import, lists ten explicitly open gaps, the largest of which is an unverified assumption about full-city reverse-pair deduplication.

This brief does not propose building new product. It proposes closing the single largest evidentiary gap the repo itself has already named, in a way that is bounded, uses data already in hand, and produces a durable, repo-owned verification record instead of another dated one-off markdown file. A second, smaller thread, moving or clearly bounding the Riyadh import tooling that currently lives outside the repo in an unversioned location, is named because it blocks the first thread's reproducibility, not because it is a separate ambition.

modelling-aperta itself is not an orchestration layer and does not decide when an Aimsun import is trusted; it is reached indirectly, through aimsun-psp's pipelines. The aimsun-psp osmimporter pipeline owner remains the authority who confirms whether the verification result is accepted.

> **Product promise: the single biggest unverified assumption behind the OSM-to-Aimsun layer gets an independently reviewed answer, confirmed, revised, or shown to need a different approach, recorded durably in the repo rather than left as a flagged item in a dated handoff.**

The MVP succeeds when the aimsun-psp osmimporter pipeline owner can point to a specific, dated, evidence-backed verification of the I2 reverse-pair-deduplication assumption at full-city scale, and when the next person reading the repo can find the import tooling this verification depended on inside the repo, or at a clearly named boundary with aimsun-psp, rather than in an unversioned personal directory.

---

## 2. Business problem and opportunity

### 2.1 Current situation

The OSM-to-Aimsun/SUMO layer of modelling-aperta was built to prepare networks for aimsun-psp's osmimporter pipeline, and it has already been exercised against a real case: a 10,761-link small Riyadh model and a 250,755-link full-city Riyadh model. The repo's own antagonist-reviewed handoff document records what was found. The pipeline owner, or anyone else deciding whether to trust an import built with this layer, must currently check:

- whether the reverse-pair-deduplication logic, verified only at smaller scale, behaves as a safe no-op at full-city scale, since the handoff itself calls this "the biggest assumption in the whole handoff";
- whether the import tooling that produced the Riyadh models can actually be re-run from the repo alone, since core runners currently live outside the repo in an unversioned `C:\tmp` directory;
- whether any of the other nine open items in the handoff record (junction-consolidation tolerance, lane and speed default attribution, turning validity after consolidation, bridge and tunnel geometry, and others) bear on the specific claim being relied on;
- whether "open" in the handoff record still means open, since nothing currently forces a re-check as time passes.

A significant share of the effort any consumer of this layer would spend today goes into reconstructing this picture from a dated document rather than finding a settled, current answer.

### 2.2 Current risks

This gap creates four main risks:

1. **Unverified full-city assumption in active use**: the reverse-pair-deduplication no-op assumption underlies any full-city Riyadh-scale import built with this layer, and it has not been checked against real city GPKG or model rows beyond the handoff's own flagged uncertainty.
2. **Non-reproducible verification**: the tooling that would be needed to re-run or re-check the Riyadh import lives partly outside the repo, in an unversioned location, so even the pipeline owner cannot currently reproduce the evidence behind a past claim without the tooling author's own machine.
3. **Maturity conflation**: because the core accessibility library is genuinely mature and well-tested, there is a standing risk that a reader assumes the OSM-to-Aimsun layer inherits that same maturity. It does not, and the two must not be presented as one undifferentiated capability.
4. **Stale evidence read as closed**: an item flagged open in a dated handoff can be mistaken, over time, for something that was quietly resolved. Nothing in the repo today distinguishes "still open" from "no longer tracked."

> **Fundamental problem: the OSM-to-Aimsun layer's single largest correctness claim is currently supported by a dated, single-session review rather than an independently reproducible verification, and the tooling needed to reproduce it is not fully in the repo.**

### 2.3 Opportunity with a bounded I2 verification pilot

The opportunity is not to build new capability. It is to take the one item the repo's own antagonist review already identified as the highest-priority open gap, and carry it through to an independently reviewed, durable answer, while naming (not necessarily yet resolving) the import-tooling boundary that blocks reproducing it.

| Today | With this pilot |
|---|---|
| The I2 reverse-pair-dedup no-op assumption is flagged but unverified at full-city scale | The assumption is confirmed, revised, or shown to need a different approach, against real Riyadh-scale data |
| Import tooling lives partly in an unversioned `C:\tmp` directory | The tooling this verification depends on is named as living in the repo, in aimsun-psp, or at an explicit shared boundary, so the next person can locate it |
| The handoff's ten open items sit in a dated markdown file with no forcing function | One item moves from "open" to "independently verified," establishing the pattern and a baseline for how long and how much this costs |
| A reader cannot tell if "open" still means open | The verification result is recorded durably, with a date and a reviewer, not left to be inferred from a handoff's own age |
| The pipeline owner has no single item to point to as evidence the assumption was checked | The pipeline owner can confirm or reject the result as the accountable reviewer of record |

---

## 3. Product vision and product boundaries

This is not a product vision in the conventional sense. modelling-aperta's core library is already a mature, independently maintained Python library; it needs no new design mandate. Its OSM-to-Aimsun/SUMO layer is real but explicitly not yet proven at production scale, and this brief does not propose building it out further. The scope here is narrower: verify one flagged assumption, and name the boundary that blocks reproducing that verification.

### Product boundaries

For this bounded pilot, the work:

- independently verifies the I2 full-city reverse-pair-deduplication assumption against real Riyadh-scale data already in hand (the 250,755-link full-city GPKG and model rows referenced in the handoff);
- records the verification result durably in the repo, dated and attributed, distinct from the existing dated handoff document;
- names where the import tooling that produced and would reproduce the Riyadh case should live (in-repo, in aimsun-psp, or at a named shared boundary), without necessarily completing the move;
- treats the aimsun-psp osmimporter pipeline owner as the accountable reviewer who confirms whether the verification result is accepted.

This work must not:

- reopen or attempt to close any of the other nine open items in the handoff record as part of this pilot; each remains its own bounded question if pursued later;
- treat verification of I2 as license to declare the OSM-to-Aimsun layer production-proven as a whole;
- assume the upstream Aperta author will merge, review, or otherwise take responsibility for ecosystem-specific network-preparation code;
- change or extend the core accessibility library, which needs no work from this brief;
- have the AI agent or any automated process decide, on its own, whether the I2 assumption is confirmed; that decision belongs to the aimsun-psp osmimporter pipeline owner, informed by the evidence produced.

---

## 4. Users, responsibilities and access

This pilot is designed first for the **aimsun-psp osmimporter pipeline owner**, the one confirmed ecosystem consumer of the OSM-to-Aimsun layer and the person accountable for trusting or rejecting an imported network. The transport modeller or accessibility analyst calling the core library is a separate, unaffected user group; the upstream Aperta author is named for completeness but has no role in this pilot. The matrix below is a working basis for the downstream PRD, not a final allocation of authority.

| User | Main goal | Can do in this pilot | Cannot do by default | Authority or approval |
|---|---|---|---|---|
| **aimsun-psp osmimporter pipeline owner** | Decide whether the I2 assumption can be trusted at full-city scale | Review the verification evidence, request re-runs, accept or reject the result | Have the result imposed without their sign-off | Sole accountable reviewer of the verification outcome |
| **Verification author (whoever runs the check)** | Produce reproducible, reviewable evidence for or against the I2 assumption | Run the reverse-pair-dedup check against real city GPKG and model rows, document the method and result | Declare the assumption closed unilaterally | Proposes a finding; does not approve it |
| **Transport modeller / accessibility analyst (core library user)** | Continue using the core accessibility library unaffected | Call the six-phase workflow exactly as before | N/A, not in scope of this pilot | Unaffected; confirms study objective, mode set, metric for their own work as always |
| **Upstream Aperta author (Marco Miotti, ETH Zurich)** | Maintain the external package's own release cadence | N/A, not involved in this pilot | Be assumed to review, merge, or endorse ecosystem-specific network-preparation code | Retains authority over the upstream package only; not consulted for this pilot |

### Project responsibilities

| Project responsibility | Expected role |
|---|---|
| **Running the I2 verification against real data** | Verification author, using the Riyadh full-city GPKG and model rows already in hand |
| **Accepting or rejecting the verification result** | aimsun-psp osmimporter pipeline owner |
| **Naming the import-tooling boundary (not necessarily executing the move)** | Verification author, with the pipeline owner confirming the named boundary is workable |
| **Recording the result durably in the repo** | Verification author, reviewed by the pipeline owner before being treated as closed |

---

## 5. MVP user journeys

### 5.1 aimsun-psp osmimporter pipeline owner's main journey

1. Is presented with the I2 verification request: what is being checked, against what data, and why it is the highest-priority open item.
2. Confirms the Riyadh full-city GPKG and model rows to be used are the right, current evidence base.
3. Waits while the verification author runs the reverse-pair-deduplication check against that data.
4. Reviews the verification result: confirmed, revised, or shown to need a different approach.
5. Confirms whether the import tooling location named by the verification author (in-repo, in aimsun-psp, or a named shared boundary) is workable.
6. Signs off on the result, recorded with their identity and the date, as the accountable reviewer.
7. Sees the result reflected in the repo's durable record, distinct from the original dated handoff document.

### 5.2 Verification author's journey

1. Reads the handoff record's I2 finding and the ten-item open-gap list to confirm scope.
2. Locates the Riyadh full-city GPKG and model rows already in hand.
3. Runs the reverse-pair-deduplication check against real city data, not the smaller synthetic or partial-scale runs already on record.
4. Documents the method, the result, and whether the no-op assumption held, using file:line-level evidence in the same style as the existing antagonist review.
5. Proposes where the import tooling that made this verification possible should live.
6. Submits the result to the pipeline owner for review, rather than declaring it closed unilaterally.

The MVP must demonstrate this as one continuous verification loop, not a one-time write-up disconnected from the pipeline owner's own review.

---

## 6. How this pilot supports the work

Sections 5.1 and 5.2 already state the concrete journey for the pipeline owner and the verification author. Two points those journeys don't state explicitly: there is no automated pipeline or orchestration layer standing between them, and no external, client-facing publication step at all, the verification record's audience is the ecosystem itself; and the record must distinguish a calculated result (what the logic actually did against real data) from any interpretation of it (whether that behaviour is acceptable), the same discipline the existing antagonist-review record already follows.

---

## 7. Organization of a modelling-aperta verification pilot

A verification pilot, in this bounded scope, represents one open item from the handoff's ranked gap list carried through to an independently reviewed answer. It contains at minimum:

- the specific claim being verified (here, the I2 reverse-pair-deduplication no-op assumption);
- the real data used (the Riyadh full-city GPKG and model rows already in hand);
- the method used to check the claim;
- the result (confirmed, revised, or shown to need a different approach);
- the reviewer's identity and sign-off;
- the location of the durable record in the repo.

### Core relationships

- **Handoff record**: the existing docs/handoff.md, which names the ten open items this and any future pilot draws from; it is not itself the verification, only the source of the question.
- **Verification record**: the new, durable, repo-owned document or entry this pilot produces, distinct from the handoff and dated independently.
- **Pipeline owner sign-off**: the recorded confirmation that ties the verification result to an accountable human decision.
- **Import-tooling boundary**: the named (not necessarily yet executed) decision about where the Riyadh import tooling should live, since it is a precondition for reproducing this and future verifications.

The active context must always let a reader understand which open item from the handoff's list a given verification record answers, and whether that answer has been reviewed and accepted.

---

## 8. Need-to-result cycle

Sections 5.1 and 5.2 state this cycle in full, from confirming the target item and evidence base through to the pipeline owner's sign-off. This cycle replaces a standing, unresolved flag in a dated document with one continuous, accountable path from open question to reviewed answer.

---

## 9. The contextual AI agent

No AI agent decides, proposes as final, or approves the I2 verification result in this pilot. Where an AI agent assists (for example, helping the verification author draft the check, summarise the handoff's open items, or format the durable record), it operates as a single, visible assistant to the verification author, not as an independent reviewer, and never in place of the pipeline owner's sign-off.

### 9.1 Context understood by the agent

If an AI agent assists this work, it should use only:

- the existing handoff.md record and its ten-item ranked list;
- the Riyadh full-city GPKG and model rows already in hand;
- the `reverse_pair_classifier` module and related OSM-to-Aimsun code;
- the repo's own Vision.md framing of what counts as proven versus still open.

The verification author must be able to see and correct any context the agent draws on before the check is run.

### 9.2 Actions supported in the pilot

An assisting agent can: summarise the handoff's open items; help draft the verification method and record; flag inconsistencies between the assumption as stated and the code as written; help format the durable verification record.

### 9.3 Prohibited or tightly controlled actions

An assisting agent cannot:

- declare the I2 assumption confirmed, revised, or closed on its own authority;
- silently modify the `reverse_pair_classifier` module or any other OSM-to-Aimsun code as part of "verifying" it;
- present its own summary of the handoff as if it were the pipeline owner's review;
- treat any of the other nine open handoff items as in scope without an explicit, separate decision to do so;
- publish or represent the verification result as accepted before the pipeline owner's sign-off.

### 9.4 Risk-proportional control

| Level | Examples | Expected control |
|---|---|---|
| **Low** | Summarising the handoff's existing open-item list | Direct, visible, and reversible |
| **Medium** | Drafting the verification method or the durable record's structure | Preview and correction by the verification author before use |
| **High** | Stating whether the I2 assumption held against real data | Full evidence trail and the pipeline owner's explicit sign-off before treated as accepted |
| **Very high** | Declaring the OSM-to-Aimsun layer production-proven as a whole | Out of scope for this pilot entirely; not a decision this work is authorised to make |

### 9.5 Output types

The verification record must clearly distinguish: the calculated result of running the reverse-pair-dedup check against real data, any AI-assisted interpretation of that result, the verification author's proposed finding, and the pipeline owner's accepted decision.

---

## 10. Evidence, review and publication

Every conclusion this pilot produces must remain linked to the context that produced it: the specific data used (Riyadh full-city GPKG and model rows), the method run, the code version checked, and the reviewer's identity.

This pilot must make it possible to:

- retrieve the exact data and method used to reach the I2 verification result;
- identify which open item from the handoff's ranked list a given verification record answers;
- distinguish the calculated check result from any interpretation of what it means for production readiness;
- re-read and correct the verification record before it is treated as accepted;
- retain the pipeline owner's identity as the accepting reviewer;
- flag plainly if the check cannot be completed with the data currently in hand, rather than proceeding on a weaker substitute without saying so.

Publishing this verification result outside the ecosystem, or treating it as evidence for any claim beyond the I2 item itself, is out of scope. There is no client-facing publication in this pilot.

---

## 11. MVP functional scope by user

| User | Actions covered by the pilot |
|---|---|
| **aimsun-psp osmimporter pipeline owner** | Confirm data and method, review the result, accept or reject, confirm the import-tooling boundary |
| **Verification author** | Run the check, document method and result, propose the tooling boundary, submit for review |
| **Transport modeller / accessibility analyst** | Unaffected; continues using the core library as before |

### Cross-cutting MVP capabilities

This pilot must also provide: a clear link back to the specific handoff item being verified, a durable and dated record distinct from the original handoff, an explicit reviewer sign-off field, a plain statement if the tooling needed to reproduce the check is not yet in a reproducible location, and an honest flag if the check cannot be completed as scoped.

---

## 12. Parking lot

The following items are named because they surfaced in research for this brief, but must not shape this pilot's scope.

| Deferred item | Main reason | Condition for reconsideration |
|---|---|---|
| The other nine open handoff items (junction-consolidation tolerance, lane/speed default attribution, turning validity, bridge/tunnel geometry, performance at 1M-edge scale, and others) | Each needs its own bounded verification; bundling them dilutes this pilot's evidence discipline | After I2 closes, the pipeline owner can select the next item from the ranked list |
| Full reconciliation of the unmerged osm-network-components branch with main | A governance question distinct from verifying one technical assumption | When the ecosystem is ready to decide on branch/trunk and upstream reconciliation together |
| A broader OSM-to-Aimsun/SUMO product build brief | Vision.md explicitly declines to scope this until evidence earns it | If and when enough of the ten open items close that the layer's production readiness can be honestly claimed |
| Full migration of Riyadh import tooling out of `C:\tmp` | This pilot only needs to name the boundary, not necessarily execute the move | When the pipeline owner and modelling-aperta maintainers agree on the target location |
| Automatic publication of verification results without review | Incompatible with expected human control | No reconsideration planned without a governance change |
| Silent modification of the reverse_pair_classifier module during "verification" | Trust and traceability risk | Must remain prohibited |

---

## 13. Expected outcomes and success measures

The measures must compare this pilot to the current situation, where the I2 assumption sits unverified in a dated document. Target values will be defined after this first verification is observed; the number of open items remaining and the time this one took provide the baseline for any future item.

| User | Key action | Expected outcome | Candidate indicator |
|---|---|---|---|
| aimsun-psp osmimporter pipeline owner | Review and accept or reject the I2 verification | A specific, dated, evidence-backed answer exists where a flagged assumption stood before | Whether the record carries a reviewer identity, date, and result |
| Verification author | Run the check against real full-city data | The reverse-pair-dedup no-op assumption is confirmed, revised, or shown to need a different approach | Presence of a durable, evidenced record distinct from the handoff |
| Verification author | Name the import-tooling boundary | A reader can locate where the tooling should live, even if the move has not yet happened | Whether the boundary decision is recorded, not left implicit |
| aimsun-psp osmimporter pipeline owner | Judge whether the pattern is worth repeating | A baseline exists for how long and how much closing one handoff-flagged item costs | Time and effort recorded for this first verification |

---

## 14. UI objective

This pilot does not require new interface design. Its output is a durable, repo-owned document (or equivalent structured record), not a screen or dashboard. Where any tooling is used to run or present the verification, it must resolve as a priority:

- a clear link from the verification record back to the specific handoff item it answers;
- the visible distinction between the calculated check result and any interpretation of it;
- an explicit, attributable reviewer sign-off step before the result is treated as accepted;
- a plain flag if the data or tooling needed to complete the check is missing or not yet reproducible.

---

## 15. Expected deliverables

For this bounded pilot, the deliverables are:

1. a documented verification method for the I2 reverse-pair-deduplication assumption, run against real Riyadh full-city GPKG and model rows;
2. a durable, dated verification record in the repo, distinct from docs/handoff.md, stating the result (confirmed, revised, or needs a different approach);
3. an explicit reviewer sign-off from the aimsun-psp osmimporter pipeline owner;
4. a named (not necessarily executed) decision on where the Riyadh import tooling should live relative to modelling-aperta and aimsun-psp;
5. a brief statement of what this verification cost, in time and effort, as a baseline for any future handoff item taken through the same process.

No wireframes, prototypes, or design decision matrix are warranted for this pilot; it is a verification task, not an interface build.

---

## 16. Expected input from product and technology

### Product and business

Confirmation from the aimsun-psp osmimporter pipeline owner that the I2 item is the correct highest-priority target; agreement on what "confirmed," "revised," and "needs a different approach" mean as outcomes; agreement on where the durable verification record should live in the repo; a decision, even if provisional, on the import-tooling boundary.

### Technology

Access to the Riyadh full-city GPKG and model rows already referenced in the handoff; access to the current state of the `reverse_pair_classifier` module and related OSM-to-Aimsun code, including whichever of main or the unmerged osm-network-components branch is the correct version to check; whatever aconsole or Aimsun access is needed to compare the prepared network's behaviour against the live model, per the same pattern used in the original antagonist-reviewed handoff.

---

## 17. Priority open questions

| ID | Question | Main impact | Suggested owner |
|---|---|---|---|
| **OPN-001** | Which branch, main or the unmerged osm-network-components branch, holds the code version this verification should check? | Determines what "the I2 assumption" even refers to for this pilot | modelling-aperta maintainers |
| **OPN-002** | Where should the Riyadh import tooling ultimately live: in modelling-aperta, in aimsun-psp, or at a named shared boundary? | Determines whether this and future verifications become reproducible from the repo alone | aimsun-psp osmimporter pipeline owner, with modelling-aperta maintainers |
| **OPN-003** | What data, beyond the 250,755-link full-city GPKG and model rows already referenced in the handoff, if any, is needed to check I2 conclusively? | Determines whether the pilot can proceed with data already in hand or needs new extraction | Verification author |
| **OPN-004** | Who is the accountable reviewer if the aimsun-psp osmimporter pipeline owner is unavailable for this pilot's duration? | Determines whether the sign-off step can proceed on schedule | aimsun-psp osmimporter pipeline owner |
| **OPN-005** | Once I2 closes, does the pipeline owner want the next handoff item queued immediately, or should this pilot's cost baseline be reviewed first? | Determines whether this becomes a repeating pattern or a one-off | aimsun-psp osmimporter pipeline owner |

---

## 18. Consolidated statement of need

modelling-aperta's OSM-to-Aimsun/SUMO layer carries one flagged assumption, larger than the other nine open items in its own antagonist-reviewed handoff record: that reverse-pair deduplication behaves as a safe no-op at full-city scale. This brief mandates closing that one gap, using the Riyadh full-city data already in hand, with the aimsun-psp osmimporter pipeline owner as the accountable reviewer of the result.

No new product is being built. The core accessibility library remains mature and untouched by this work. The OSM-to-Aimsun layer's broader production readiness is not being claimed here; only this one item moves from open to independently verified, or is shown to need revision or a different approach. Naming, even without yet resolving, where the Riyadh import tooling should live is part of this mandate, because it is what currently blocks reproducing the verification at all.

Every conclusion this pilot produces must remain linked to the real data and method that produced it, and to the pipeline owner's identifiable sign-off. What this pilot proves, whether the pattern of closing one handoff-flagged item is worth repeating for the other nine, is for the pipeline owner and modelling-aperta's maintainers to decide once this first result is in hand.
