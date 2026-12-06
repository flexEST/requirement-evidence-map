# Requirement Evidence Map

A release gate that answers a question a green test suite can't: **Did we verify the current revisions of everything this release depends on?**

Compare a requirement manifest and a structured test-results export. The CLI finds stale passes, absent evidence, and current failures, then follows requirement dependencies to report root blockers. An end-to-end check can pass and still be blocked by a prerequisite.

## Try the included release drill

Needs Python 3.10+; no packages or services.

```sh
python evidence_map.py examples/spec.json examples/before.json
# Exit 1: a CSV export check is stale, downstream delivery is blocked,
# and a rounding test fails.

python evidence_map.py examples/spec.json examples/after.json --json
# Exit 0: all required items have current passing evidence.
```

In the first run, the delivery test passed, but its audit-report prerequisite depends on the CSV export's stale quote-handling test. The report names `CSV-EXPORT` as the blocker instead of mistaking the downstream test's own pass for readiness. An unrelated optional dark-mode requirement stays missing in both runs.

## Provide your own inputs

Use string IDs and positive integer revisions. Bump a requirement's revision when its acceptance contract changes; your CI adapter should attach the corresponding revision to each test outcome it collects. This tool doesn't guess revisions from timestamps or commit names.

| File | Shape |
| --- | --- |
| Spec | `{"requirements":[{"id":"CSV-EXPORT","revision":2,"checks":["quoted-cells"],"depends_on":[],"required":true}]}` |
| Test results | `{"results":[{"check":"quoted-cells","revision":2,"outcome":"pass"}]}` |

- `checks` is a nonempty list of distinct check IDs expected at the requirement revision. `depends_on` defaults to an empty list; `required` defaults to true. Specs must include at least one required item.
- Each `(check, revision)` pair may occur only once per results file. Collapse retries in your CI adapter according to your own policy before exporting.
- A matching revision passes or fails according to its result. With no matching revision, prior evidence is **stale**; evidence only from future revisions is **missing** for this release. Unused records are listed separately in JSON.
- A requirement is **blocked** when any dependency is unresolved, even if all its own tests passed. The report lists transitive blockers with direct evidence gaps and also preserves the requirement's own status. For multiple own gaps, the summary prioritizes failed, then missing, then stale; every check remains visible.
- An optional item doesn't gate the release by itself. It can still block a required item that explicitly depends on it.

Exit codes: `0` ready, `1` valid inputs but unresolved requirements, `2` unreadable or invalid inputs (including unknown dependency IDs and cycles). The default text output works in CI logs; use `--json` for tooling. Files are read locally, not modified or uploaded. Results are supplied by your runner: this tool does not run your tests, prove their correctness, or attest signatures.

## Test

```sh
python -m unittest -v
```

[MIT License](LICENSE)
