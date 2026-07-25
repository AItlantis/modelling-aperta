---
title: Agent Instructions
status: active
type: context
owner: modelling-aperta
authority_level: supporting
---

# Agent Instructions

## What This Is

This repository is a vendored fork of an external, independently authored academic Python library
(Aperta, published on PyPI and Zenodo by Marco Miotti, ETH Zurich Chair of Ecological Systems
Design). It holds two capabilities at two different maturity levels: a mature, tested, path-first
cross-modal accessibility-analysis core (the upstream library's original scope), and a newer,
ecosystem-specific OSM-to-Aimsun/SUMO network-preparation layer the upstream author never wrote and
will likely never merge. See `docs/vision/Vision.md` before treating any claim in this repo as
proven — the two layers must not be assumed to share a maturity level.

## Boundary

Allowed:

- extend the OSM-to-Aimsun/SUMO network-preparation layer, consumed by `aimsun-psp`'s `osmimporter`
  pipeline;
- maintain the core accessibility library (routing, OD pairs, accessibility metrics) consistent with
  the upstream Aperta API where practical;
- version and document changes to either layer in `CHANGELOG.md`.

Forbidden:

- treat the OSM-to-Aimsun layer's maturity as inherited from the core library's maturity, or vice
  versa — state each layer's status honestly and separately, per `docs/vision/Vision.md`;
- assume upstream (Marco Miotti, ETH Zurich) will merge ecosystem-specific network-preparation code —
  it will likely stay a permanent, unreconciled fork of that portion;
- treat any network-preparation claim as validated at production scale without independent,
  adversarial review, in the style of the existing antagonist handoff record;
- assume the import tooling referenced in `handoff.md` is reproducible from this repo alone — as of
  this writing it partially lives outside the repo in an unversioned temp directory; do not add more
  out-of-repo tooling without naming that boundary explicitly.

## Start Here

1. Read `README.md`.
2. Read `docs/vision/Vision.md` for the honest, layered maturity statement, and
   `docs/vision/Business-need-design-brief.md` and `docs/vision/Product-requirements-document.md`
   for the bounded verification-pilot scope they mandate.
3. Read `docs/handoff.md` before touching the OSM-to-Aimsun/SUMO network-preparation layer — it
   lists explicitly open gaps from a real Riyadh import case.
4. Check the current branch before assuming `main` is authoritative: ecosystem-specific
   network-preparation work has previously lived on an unmerged branch ahead of `main`.

## Routing Table

| Need | Go to |
|---|---|
| Honest, layered maturity statement | `docs/vision/Vision.md`, `docs/vision/Business-need-design-brief.md`, `docs/vision/Product-requirements-document.md` |
| Core accessibility library API reference | published docs (readthedocs), `README.md` Modules section |
| OSM-to-Aimsun/SUMO network-preparation open gaps | `docs/handoff.md` |
| Aimsun-side orchestration and aconsole runners | `aimsun-psp`'s `osmimporter` pipeline, `docs/audit/osm-aimsun-sumo-audit-2026-07-14/` in that repo |
| Ecosystem-level routing for non-trivial or ambiguous tasks | `modelling-orchestrator:modelling-orchestrator` (`../.skills/modelling-orchestrator`) |

## Repository Layout

- `src/aperta/` - the core accessibility-analysis library and the OSM-to-Aimsun/SUMO network-preparation modules, co-located in one package.
- `docs/vision/` - strategic vision, business-need, and PRD documents.
- `docs/handoff.md` - antagonist-reviewed handoff record for the OSM-to-Aimsun/SUMO layer, written against a real Riyadh import case; the closest thing this repo has to a gap-tracking mechanism.
- `examples/` - depth-graded example notebooks (minimal, walkthrough, extended) for the core library.
- `tests/` - unit tests for both layers.
- `CHANGELOG.md` - the core library's durable record of validated changes.

Not owned here: Aimsun/SUMO import execution (that runs through `aimsun-psp`'s `osmimporter`
pipeline); the external upstream Aperta project's own release cadence and design (retained by its
original author).
