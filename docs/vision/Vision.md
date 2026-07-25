# Aperta Accessibility Library, Cross-Modal Analysis and OSM-to-Aimsun Network Preparation Vision

## Connecting an external academic accessibility toolkit to the ecosystem's Aimsun network-preparation needs

**Status:** Draft strategic reflection and discussion document
**Version:** 0.1, 25 July 2026
**Audience:** Ecosystem maintainers, aimsun-psp osmimporter pipeline owners, anyone deciding how to govern a vendored external dependency that has grown ecosystem-specific capability
**Purpose:** Give modelling-aperta a durable, repo-owned statement of what it is, what it is not, and how mature each of its two capability layers actually is, so decisions about governance, upstream reconciliation, and further investment can be made with an honest baseline
**Upstream document:** modelling-ecosystem/.docs/architecture.md (section 1 diagram, section 3 control-root table)
**Downstream document:** None yet. A business-need-and-design brief would only be warranted if the ecosystem decides to invest deliberately in the OSM-to-Aimsun/SUMO layer described in Section 4.4; this document does not scope that brief.

---

## 1. Executive Summary

modelling-aperta is a vendored fork of an external, independently authored academic Python library, Aperta, published on PyPI and Zenodo by Marco Miotti at ETH Zurich's Chair of Ecological Systems Design. The ecosystem did not build this capability; it adopted it, maintains its own remote (github-aitlantis:AItlantis/modelling-aperta), and has begun extending it. The library's original scope, path-first, cross-modal accessibility analysis over networkx graphs, is real, tested, and has genuine validation evidence: 844 test functions, three depth-graded example notebooks, a published benchmark against Pandana, and a CHANGELOG entry noting the traffic-flow module was user-verified on Swiss traffic-counter data. This core layer is the library's most mature part.

Sitting alongside it, on an unmerged local branch two commits ahead of the repo's own main, is a second and substantially different capability: OSM-to-Aimsun/SUMO governed network preparation. This is ecosystem-specific code the upstream author never wrote and will likely never merge, built to feed aimsun-psp's osmimporter pipeline. It is real and partially tested code, not a prototype, but it is not proven at production scale: the repo's own antagonist-reviewed handoff document, written against a real Riyadh import case, lists ten explicitly open gaps, from an unverified full-city deduplication assumption to import tooling that currently lives outside the repo in an unversioned temp directory.

This document's central position is that modelling-aperta today holds two capabilities at two different maturity levels inside one repository, and that the vision for each should be stated separately rather than blended into one undifferentiated claim of readiness.

> **modelling-aperta should remain the ecosystem's one connecting point to path-first accessibility analysis, while its newer OSM-to-Aimsun network-preparation layer earns production trust through the same evidence discipline the core library already has, not through assumed inheritance of the core library's maturity.**

---

## 2. Strategic Opportunity

The ecosystem already has, at no cost of its own authorship, a mature, independently validated accessibility-analysis library: six-phase workflow (load and prepare data, map to cells and zones, build tiered OD pairs, optionally estimate traffic flow, compute travel cost and routing, calculate accessibility metrics), routed live over networkx graphs via scipy.sparse.csgraph rather than pre-baked into a contraction-hierarchy structure, with a stated design discipline of no filesystem assumptions, no DAG engine, no global state. That discipline, and the 844 tests and depth-graded notebooks that exercise it, are foundation the ecosystem inherited rather than had to build.

The remaining opportunity is to connect this foundation more effectively with:

- aimsun-psp's need for governed, reproducible OSM network preparation ahead of an Aimsun import, which the core accessibility library was never designed to provide and which the unmerged osm-network-components branch is attempting to supply;
- a durable reconciliation path with the upstream Aperta project, so the ecosystem's fork does not simply drift further from the academic package it started from while also not merging cleanly into its own trunk;
- a repo-owned architectural self-description, since none exists today: no docs/architecture, docs/vision, docs/product, or root CLAUDE.md or AGENTS.md, only dated planning artifacts and the ecosystem-level architecture.md that positions this repo from the outside.

Today, the OSM-to-Aimsun capability is mobilised through a combination of in-repo modules and out-of-repo tooling in C:\tmp, which the repo's own handoff document says a recipient cannot reproduce from the repo alone. This slows verification, blocks handoff, and weakens the link between what the code claims to do and what has actually been checked against live Aimsun data.

> Fragmentation risks, concrete and recurring rather than abstract:
> - the operational Riyadh import tooling (aconsole runners, import and export scripts) lives outside the repo in an unversioned temp directory, so the repo alone cannot reproduce the models it was used to build;
> - a full-city correctness assumption (reverse-pair deduplication being a safe no-op at Riyadh scale) is flagged by the repo's own antagonist review as its single biggest unverified assumption, yet nothing currently forces that verification before further use;
> - two commits of ecosystem-specific capability sit unmerged relative to the repo's own main, and unreconciled relative to the external upstream, so neither direction currently has a clean, current record of what "the library" is;
> - bridge, tunnel, and level attributes are written as passive data by the network-preparation layer without corresponding grade-separated geometry, so a downstream consumer could reasonably but wrongly assume the geometry itself reflects them.

These matter because the value of connecting this capability further is not only convenience: it is protecting the link between a network-preparation claim (this junction was correctly consolidated, this pair of one-way links was correctly collapsed) and the evidence that claim would need to survive contact with a live 250,000-link Aimsun import.

---

## 3. Vision Statement

> **modelling-aperta should be the ecosystem's single, well-governed point of access to path-first accessibility analysis, and, where the evidence earns it, to governed OSM network preparation feeding Aimsun and SUMO builds, without either capability inheriting a maturity claim the other has not itself demonstrated.**

This vision does not require merging the two capabilities into a single maturity story, nor does it require resolving the upstream-fork governance question before either layer can be used. It does require that consumers, chiefly aimsun-psp's osmimporter pipeline today, and potentially other future domain libraries per architecture.md's placeholder FUTURE node, can tell at a glance which parts of modelling-aperta are proven and which are still earning that proof.

The target experience: an aimsun-psp pipeline author (or auditor) reaching for a network-preparation module in modelling-aperta would find, in-repo, an honest statement of which of the ten open gaps in the handoff record remain open, would not have to reconstruct that picture from a dated planning document, and would find the import tooling itself versioned in the repo rather than in a personal temp directory.

| Today | With a clearer modelling-aperta vision |
|---|---|
| No docs/architecture, docs/vision, or docs/product exists in-repo; maturity must be inferred from README, CHANGELOG, and a dated handoff | A durable, repo-owned statement of what is proven (core accessibility library) versus what is still open (OSM-to-Aimsun layer), maintained as the code changes |
| Import tooling for the Riyadh case lives outside the repo in C:\tmp, unversioned and untested | Import and export runners are candidates for repo residency or an explicit, named boundary with aimsun-psp, not left ambiguous |
| The osm-network-components branch sits two commits ahead of main, unmerged, with no stated reconciliation plan | A stated intent (even if "not yet decided") for how ecosystem-specific code relates to the repo's own trunk and to the external upstream |
| Full-city correctness assumptions (I2 reverse-pair dedup, I1 consolidation tolerance) are flagged as unverified in a dated review, with no forcing function to close them | Open gaps are visible as a living list the next real Aimsun import is expected to close or revise, not a one-time review artifact |
| architecture.md gives modelling-aperta no CURRENT/TARGET/EMERGING badge and does not mention it in status cautions | The repo states its own maturity in its own words, layer by layer, so silence is not mistaken for an implicit "proven" |

---

## 4. How modelling-aperta Supports the Organisation

modelling-aperta is a domain capability library reached indirectly, through aimsun-psp's pipelines, not an independent decision-maker and not itself an orchestration layer.

### 4.1 Clarify the Objective
For the core library, the objective is well defined by the six-phase workflow itself: an analyst states a study area, a set of modes, and an accessibility metric (cumulative-opportunity, gravity, nearest-k, or logsum), and the library's own README and three example notebooks (minimal Cambridge, walkthrough Paris, extended Bern) already demonstrate what evidence answers that objective. For the OSM-to-Aimsun layer, the objective is narrower and less self-evident: turning a raw OSM extract into a network aimsun-psp's osmimporter can import with acceptable fidelity, an objective the repo's own handoff shows is still being actively defined through real-case iteration rather than settled specification.

### 4.2 Structure the Work
The core library structures work through its six-phase pipeline (load and prepare data, map to cells and zones, tiered OD pairs, optional traffic-flow estimation, travel cost and routing, accessibility metrics), a coherent, reviewable shape any new study can start from. The OSM-to-Aimsun layer's module family (network_identity, network_entities, reverse_pair_classifier, junction_clustering, junction_setback, network_package and its builder, aimsun_export, sumo_export, export_parity, and the sumo_shadow family) shows the shape of an equivalent structured plan, but it has not yet been exercised end to end from a single reproducible command, per the handoff's own account.

### 4.3 Connect Existing Capabilities
The library's design deliberately avoids reinventing routing or graph infrastructure: it builds on networkx and scipy.sparse.csgraph rather than a bespoke engine, and its interoperability section in the README explicitly declines to reimplement transit routing, pointing to R5/r5py instead, and positions itself against contraction-hierarchy tools like Pandana for one-shot, cost-only workloads at scale. The OSM-to-Aimsun layer connects to aimsun-psp's osmimporter pipeline as its one confirmed ecosystem consumer, importing aperta modules directly from that pipeline's action scripts.

### 4.4 Support Authorised Execution
For the core library, execution is the analyst's own notebook or script run, with no orchestration layer standing between the analyst and the code; this is appropriate to its identity as a Python library, not a service. For the OSM-to-Aimsun layer, authorised execution today means aconsole import and export runs against a live Aimsun install, and the handoff record is explicit that this execution path currently has no automated test coverage; verification so far has been manual, run by the person doing the Riyadh import, not repeatable by a successor without that person's own tooling.

### 4.5 Assist Analysis
The core library keeps a calculated accessibility metric visibly distinct from any interpretation of it: the library computes cumulative-opportunity, gravity, nearest-k, or logsum scores, and the analyst forms the judgement about what a given score means for a given place. The OSM-to-Aimsun layer's antagonist-reviewed handoff exemplifies this same discipline at the code-review level: findings are explicitly ranked (confirmed and fixed, versus still open and unverified), keeping a claim about what the code does distinct from a claim about what has actually been checked against live data.

### 4.6 Prepare Decision Evidence
The core library's benchmark against Pandana and its CHANGELOG's user-verified Swiss traffic-counter result are evidence a decision-maker could cite directly. The OSM-to-Aimsun layer's handoff document is itself a decision-evidence artifact in embryo, a "top 10 things to break first" list, an antagonist follow-up record showing which findings were fixed and which remain open, and specific verification commands reporting 107 to 116 passing unittest cases as of 2026-07-12, but it stops short of being a durable, versioned decision record because it lives as a dated markdown file rather than a maintained gap-tracking mechanism.

### 4.7 Preserve Validated Learning
The core library's CHANGELOG entries function as a durable record of what has been independently validated and when. The OSM-to-Aimsun layer does not yet have an equivalent mechanism: its validated learning currently exists only in the handoff document and the antagonist follow-up record, both dated, single-session artifacts rather than a living, repo-owned account of what has been proven against real Aimsun and Riyadh data since.

---

## 5. Human-Led Principles and Authority Boundaries

Even a well-tested accessibility library or a partially proven network-preparation module cannot substitute for the contextual judgement of the transport modeller or GIS analyst who knows the study area, the OSM data quality in it, and what an Aimsun import needs to look like to be usable. The role of modelling-aperta, in both its layers, is to extend that person's reach, not to stand in for their review.

Human authority remains explicit:

- the transport modeller or accessibility analyst calling the core library confirms the study objective, the mode set, and the metric, and interprets the result;
- the aimsun-psp osmimporter pipeline owner, and whoever reviews an Aimsun import before it is trusted, validate the OSM-to-Aimsun layer's output against the live model, not against the library's own unit tests alone;
- the upstream Aperta author (Marco Miotti, ETH Zurich) retains authority over the external package's own release cadence and design; the ecosystem's fork does not presume to speak for that upstream project;
- only a network-preparation claim that has survived independent, adversarial review, in the style of the existing antagonist handoff record, should be treated as validated at production scale.

A few commitments hold throughout:

- the library computes and the network-preparation modules propose a prepared network; people (the analyst, the pipeline owner, the Aimsun reviewer) decide whether to trust and use the result;
- claims still flagged open in the handoff record (full-city reverse-pair deduplication, junction-consolidation tolerance at scale, bridge and tunnel geometry, lane and speed default attribution, turning validity, and large-scale performance) are treated as open until independently re-verified, not assumed closed by the passage of time;
- a calculated accessibility metric or a network-preparation output, an interpretation of it, and a human decision to trust or reject it are kept visibly distinct;
- modelling-aperta never becomes a silent second authority over network correctness: aimsun-psp's osmimporter pipeline and the Aimsun model itself remain the authority for what the imported network actually is.

The capability is designed, where evidenced, to fail safely: the core accessibility library's dependencies on external data providers (osmnx, rasterio and requests for Copernicus DEM, h3, the INSEE Melodi API) are all lazy-imported, optional extras, so absence of any one of them degrades a specific feature rather than the whole library. The OSM-to-Aimsun layer does not yet have an equivalently demonstrated fail-safe story for its live aconsole import and export path, since that path is not currently covered by automated tests; this should be treated as an open question, not assumed resolved.

The operating model is federated by necessity as much as by design: modelling-aperta itself does not sponsor anything, it is sponsored transversally by whichever repos consume it, chiefly aimsun-psp today. aimsun-psp retains ownership of how and when it trusts an imported network; modelling-aperta retains ownership only of the library code and its own test evidence.

> **aimsun-psp's osmimporter pipeline coordinates the Aimsun import mission; modelling-aperta retains authority only over the correctness evidence of its own library code.**

### Operating Model (optional diagram)

```mermaid
flowchart TB

    subgraph LEGEND["Legend"]
        direction LR
        L_HUMAN["Human authority"]
        L_AI["AI-enabled layer"]
        L_SYS["Authoritative systems"]
    end

    subgraph LOCAL["Secure Interaction"]
        USER["Accessibility analyst / OSM-import reviewer"]
        DECIDER["Notebook or script calling aperta<br/>Runs the six-phase workflow or a network-preparation module"]
        USER <--> DECIDER
    end

    subgraph COORDINATION["Mission Coordination"]
        ORCH["aimsun-psp osmimporter pipeline<br/>Structures the OSM-to-Aimsun import"]
        AUTHORITY["Pipeline owner / Aimsun import reviewer<br/>Approves the imported network"]
        ORCH <--> AUTHORITY
    end

    subgraph EXECUTION["Authorised Technical Execution"]
        WORKERS["modelling-aperta modules<br/>accessibility metrics, OD pairs, network preparation"]
        PRIVATE["aconsole import/export runners<br/>currently partly outside the repo"]
        WORKERS <--> PRIVATE
    end

    subgraph SYSTEMS["Authoritative Organisational Environment"]
        DATA["OSM extracts, Swiss counter data, INSEE Melodi"]
        MODELS["Aimsun Next / SUMO network models"]
        KNOWLEDGE["CHANGELOG, handoff and antagonist-review records"]
    end

    DECIDER -->|"Study objective or import request"| ORCH
    ORCH -->|"Import scope and review request"| AUTHORITY
    AUTHORITY -->|"Approved import"| ORCH
    ORCH -->|"Authorised preparation run"| WORKERS
    WORKERS <--> DATA
    WORKERS <--> MODELS
    WORKERS <--> KNOWLEDGE
    WORKERS -->|"Metrics, prepared network, open-gap evidence"| ORCH
    ORCH -->|"Reviewed network"| AUTHORITY
    ORCH -->|"Decision support"| DECIDER

    classDef human fill:#FFF2CC,stroke:#B7950B,stroke-width:2px,color:#222;
    classDef ai fill:#DDEBF7,stroke:#2F75B5,stroke-width:2px,color:#222;
    classDef system fill:#E2F0D9,stroke:#548235,stroke-width:2px,color:#222;

    class USER,AUTHORITY,L_HUMAN human;
    class DECIDER,ORCH,WORKERS,L_AI ai;
    class DATA,MODELS,KNOWLEDGE,PRIVATE,L_SYS system;
```

---

## 6. Secure Foundation Principles

modelling-aperta's architecture should support the same governed-execution pattern architecture.md describes for the rest of the ecosystem: light, interactive use (an analyst's notebook, a pipeline author's script) stays close to the user, while the heavier network-preparation and Aimsun import work runs within controlled infrastructure the pipeline owner already trusts.

The governing model:

- the core accessibility library runs wherever the analyst's Python environment already is, with no server-side component of its own;
- OSM-to-Aimsun network preparation and import execution should run within the same controlled environment aimsun-psp's osmimporter pipeline already uses for aconsole, rather than in an ad hoc personal temp directory;
- Aimsun and SUMO remain the authoritative systems for what a network model actually is; modelling-aperta prepares candidate input, it does not become an alternate source of truth;
- access to OSM, Swiss counter, or INSEE Melodi data follows whatever access the calling analyst or pipeline already has; the library does not widen it;
- a prepared network's outputs should remain linked to the evidence (test results, antagonist-review findings, verification commands) that support trusting it.

Whether the import tooling currently in C:\tmp should move into this repo, into aimsun-psp, or into a clearly named shared boundary between the two is a design-phase question this document does not resolve. The purpose here is to name the principle, that a reproducible import path belongs somewhere versioned and testable, not to prescribe the mechanism.

---

## 7. Strategic Value

Each value theme below answers directly to one of the fragmentation risks named in Section 2.

### Reproducible network preparation, not personal tooling
Bringing the Riyadh import tooling into a versioned, testable location, wherever the ecosystem decides that should be, would directly answer the risk that a handoff recipient cannot reproduce the models this repo was used to build.

### A closed loop on unverified full-city assumptions
Treating the handoff's open items (reverse-pair deduplication at full-city scale, junction-consolidation tolerance, lane and speed default attribution, turning validity, large-scale performance) as a living list the next real import is expected to close, rather than a one-time review, would answer the risk that a production-scale correctness claim goes unverified indefinitely.

### An honest, layered maturity statement
Stating plainly that the core accessibility library is validated and tested while the OSM-to-Aimsun layer is real but still earning production trust, in this document and in whatever supersedes it, answers the risk that architecture.md's silence on modelling-aperta's maturity gets misread as an implicit "proven."

### A stated position on upstream reconciliation
Even a provisional answer to how the ecosystem's fork relates to the external Aperta package, and how the unmerged osm-network-components branch relates to this repo's own main, would answer the risk of drifting in two directions from two different points of reference at once.

---

## 8. Suggested First Step / Pilot

This vision is not a request to fund a large migration. The most natural, already-bounded starting point is the gap list the repo's own handoff document has already produced: it names concrete, checkable claims rather than open-ended scope.

Such a pilot would take one of the ten open items, most plausibly the I2 full-city reverse-pair-deduplication assumption the handoff itself calls "the biggest assumption in the whole handoff," and carry it through independent verification against real Riyadh-scale data, with the pipeline owner confirming the result before it is treated as closed. It would be deliberately bounded: one claim, one dataset already in hand, a clear definition of done (the assumption is confirmed, revised, or shown to require a different approach), so the pilot proves the pattern of closing a gap rather than attempting to close all ten at once.

### What success would demonstrate

Success would show that an open gap flagged by this repo's own antagonist-review discipline can be independently closed using evidence, not asserted closed by further code review alone, and that the resulting evidence can live in the repo in a durable form rather than in another dated, one-off markdown file. A candidate indicator to baseline: how long it takes, and what it costs, to move one handoff-flagged item from "open" to "independently verified," since no such baseline currently exists.

### A way to begin

> This document offers a vision and a suggested starting point, not a request for commitment.

If this direction resonates, a modest next step would be a short mission brief scoped to the single I2 verification question: what Riyadh-scale data is needed, who reviews the result, and what "closed" means for that one item, reviewable before any further network-preparation work begins. Where the ecosystem takes it from there, and at what pace, including whether to invest further in the OSM-to-Aimsun layer at all, is entirely its own to decide.

---

## 9. Conclusion

This document does not claim modelling-aperta's OSM-to-Aimsun layer is proven at production scale; the repo's own handoff record says plainly that it is not, yet. Nor does it claim the core accessibility library needs rebuilding; the evidence, 844 tests, three graded notebooks, a Pandana benchmark, and a user-verified traffic-flow result, says it does not.

What this vision is not: a case for treating modelling-aperta as a single, uniformly mature capability, or for the ecosystem absorbing authority that belongs to aimsun-psp's import review or to the external Aperta project. What it is: an honest, layered statement of where this repo stands today, so that the next decision about it, whether to reconcile with upstream, where the import tooling should live, or which open gap to close first, is made against evidence already sitting in this repo rather than against silence.

> **modelling-aperta connects a proven accessibility library and an earning-its-trust network-preparation layer to the ecosystem; neither borrows the other's maturity, and both remain accountable to the humans who review their output.**
