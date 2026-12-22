# Fork maintenance and upstream integration

This document defines how this repository maintains its OpenAlgo-derived product line while continuing to incorporate changes from the official OpenAlgo project.

It is a repository-maintenance policy, not authorization to place orders, enable Live execution, deploy a service, publish a release, or incur paid costs.

## Repository identities

- **This fork (origin):** https://github.com/jignesh2795/openalgo
- **Official upstream:** https://github.com/marketcalls/openalgo
- **Product licence:** GNU Affero General Public License v3.0. Preserve upstream copyright and licence notices and record the provenance of copied or adapted material.

A local checkout should normally use `origin` for this fork and `upstream` for the official repository. Inspect existing remotes before adding or changing either remote. This document does not assert that a particular local checkout already has those remotes configured.

## Branch roles

| Branch | Role | Policy |
|---|---|---|
| `main` | Upstream mirror | Keep aligned with official `marketcalls/openalgo:main` or an intentionally selected upstream revision. Do not add product-specific commits here. It is not the product-development default. |
| `line/openalgo-gpl` | Long-lived product line and repository default | The canonical branch for product-specific work and accepted upstream integrations. Set this as the GitHub default branch; feature and sync pull requests target this branch. |
| `sync/openalgo-<tag>-YYYYMMDD` | Temporary upstream integration | Created from `line/openalgo-gpl`; integrates one pinned upstream release tag. If no suitable release tag exists, use `sync/openalgo-<short-sha>-YYYYMMDD`. |
| `feature/<name>` | New capability | Created from the current product line and merged back through review. |
| `bugfix/<name>` | Defect correction | A narrowly scoped fix with a regression test. |
| `refactor/<name>` | Structural change | Preserve observable behaviour and avoid speculative package scaffolding. |
| `docs/<name>` | Documentation | Documentation-only changes, kept separate from behaviour changes. |
| `test/<name>` | Test-only work | Add or improve reproducible tests without weakening existing gates. |

Do not add a permanent `develop` branch unless a concrete workflow need emerges. Avoid parallel long-lived product branches.

## Established baseline

The product branch was established from the shared upstream/fork `main` revision:

- **Commit:** `e8b1f59c5ae9cfe7ba53b9b94d24972d6a4308f8`
- **Observed commit time:** 2026-12-16 05:51:36 UTC
- **Observed source:** both `jignesh2795/openalgo:main` and `marketcalls/openalgo:main` pointed to this commit when the branch was established.
- **Product branch:** `line/openalgo-gpl`

This is a point-in-time baseline, not a permanent upstream pin. Every future sync must record the exact upstream tag (when applicable) and commit SHA used. Do not infer a release tag from the project version or changelog heading.

## Upstream integration procedure

1. **Preflight.** Read the current product-branch SHA and working-tree state. Inspect local changes, stashes and worktrees. Stop if the checkout is dirty, the expected branch is not checked out, the base SHA changed unexpectedly, or the target sync branch already exists.
2. **Fetch and pin.** Fetch official upstream refs and tags. Select a specific upstream tag or commit SHA; do not integrate a moving reference without recording the resolved SHA.
3. **Keep the mirror clean.** Advance fork `main` only by a fast-forward to the selected official upstream history. Never force-push it. If it cannot fast-forward, stop and investigate rather than rewriting history.
4. **Create an isolated sync branch.** Create the sync branch from the current `line/openalgo-gpl` tip, then merge the pinned upstream revision into it. Preserve ancestry; do not rebase the long-lived product line or force-push.
5. **Review the integration.** Inspect changed files and conflicts by subsystem: broker adapters, authentication, order lifecycle, risk, sandbox, persistence and migrations, APIs, frontend, dependencies, security and runtime behaviour. Do not blindly choose either side of a conflict.
6. **Validate affected behaviour.** Run the repository-prescribed local lint, tests and relevant platform/runtime gates. Use deterministic fakes for broker-facing tests. Do not use real broker submissions or treat an unanswered order write as proof that an order failed. Record commands, exit codes, test counts, skips and the exact commit SHA. Missing or stale evidence is UNKNOWN, not PASS.
7. **Review and integrate.** Open a pull request from the sync branch into `line/openalgo-gpl`, with the upstream tag/SHA, conflict decisions, changed paths, validation evidence and known limitations. Merge only after the applicable review and validation gates pass.
8. **Reconcile.** Read back the merged product-branch SHA and confirm the upstream ancestry and final file state. Retain the sync evidence in the pull request or the relevant maintenance record.

If upstream has no suitable release tag, name the sync branch with the resolved short commit SHA. Do not assume that a version listed in a package manifest or changelog corresponds to the newest upstream commit.

## Product change procedure

- Create feature, bugfix, refactor, docs or test branches from the current `line/openalgo-gpl` tip.
- Keep each change focused and open a pull request into `line/openalgo-gpl`.
- Do not commit product-specific changes directly to `main`.
- Do not reimplement an existing canonical capability before inspecting it. In particular, inspect and reuse the existing broker plugin boundary, order lifecycle, `services/risk/`, sandbox execution and strategy module where they satisfy the requirement.
- Prefer small extensions at real responsibility boundaries over a speculative new package tree.
- Keep research/model code from bypassing risk validation or submitting broker orders directly. ML, deep learning and RL components may generate candidate signals; existing deterministic risk and execution controls remain authoritative.
- The initial operating scope is local-first and Sandbox-first. This branch policy does not authorize Live execution, real orders, production broker calls or deployment.
- Family workspaces, cloud hosting, mobile clients and commercial distribution remain future options, not current implementation scope.

## Local remote and branch setup

Before changing a local checkout, inspect its actual state. The intended remote names are:

```text
origin    https://github.com/jignesh2795/openalgo.git
upstream  https://github.com/marketcalls/openalgo.git
```

Do not run `git remote add`, checkout, merge, reset, clean, rebase, or push commands blindly. Preserve local worktrees, stashes, uncommitted changes and existing branch history. Establish or repair local remote configuration only after confirming the exact checkout and current state.

## Licence and provenance

This is an AGPL-3.0-derived fork. Preserve all applicable notices, licence texts and attribution. Keep a clear record of upstream source revisions and the origin of copied or adapted code. Do not copy AGPL-covered implementation into the separate MIT-licensed QuantX project. Questions about network-use, redistribution or family/commercial access should receive a specific licence review before those uses are enabled.

## Initial maintenance status

At establishment, the only published branch was `main`, and the fork's head matched the official upstream head. The branch `line/openalgo-gpl` was then created from that exact commit. No code, dependency, database, broker, execution or frontend behaviour is changed by this baseline policy.
