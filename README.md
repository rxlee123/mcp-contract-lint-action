# MCP Contract Lint

[![CI](https://github.com/rxlee123/mcp-contract-lint-action/actions/workflows/ci.yml/badge.svg)](https://github.com/rxlee123/mcp-contract-lint-action/actions/workflows/ci.yml) [![Release](https://img.shields.io/github/v/release/rxlee123/mcp-contract-lint-action)](https://github.com/rxlee123/mcp-contract-lint-action/releases/tag/v1.0.0) [![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Catch broken MCP tool schemas and incompatible parameter changes before merging. This MIT-licensed GitHub Action reads local JSON snapshots with Python 3.12 and the standard library. It never calls an MCP server.

## Quick start

Save your `tools/list` result as `contracts/tools.json`. Use the [example](examples/tools-manifest.json) to try the workflow without a server. Add `.github/workflows/contracts.yml` to your repository.

```yaml
name: MCP contracts
on: [push, pull_request]
permissions:
  contents: read
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: rxlee123/mcp-contract-lint-action@v1
        id: lint
        with:
          manifest-file: 'contracts/*.json'
          # baseline-file: baseline/tools.json
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: mcp-contract-report
          path: mcp-contract-report.json
```

The action sets up Python via `actions/setup-python`. Provide a result object with `tools`, `prompts`, or `resources` arrays, or a JSON-RPC 2.0 success response containing that result and an `id`. All matched files represent one catalog. Keep the [baseline](examples/tools-baseline.json) outside the current glob.

| Input | Default | Effect |
|---|---|---|
| `manifest-file` | required | Path or glob, including `**` |
| `baseline-file` | omitted | Compare with a previous tool list |
| `strict-descriptions` | `true` | Set to `false` to downgrade missing, blank or placeholder descriptions to warnings |
| `require-output-schema` | `false` | Require an output schema for each tool |
| `max-tools` | `100` | Cap total tool entries across snapshots |
| `fail-on-error` | `true` | Set to `false` to continue on lint errors while preserving `fail` status |

## What gets checked

- Tool names must be unique and match `^[a-zA-Z0-9_-]{1,64}$`. Description checks flag obvious placeholders such as `TODO`.
- Tool input schemas and any supplied output schemas must declare `type: object`. Checks cover property schemas, required names, type unions, nonempty enums, array items, composition and `additionalProperties`.
- Resources need names and absolute URIs. Prompts need names and any arguments must have unique nonblank names and boolean `required` flags when supplied.
- When both snapshots lint without errors, comparison flags removed tools, newly required top-level parameters and loss of previously accepted parameter types. For example, `number` to `integer` breaks compatibility. The reverse is allowed.

These are focused CI rules. They do not implement every JSON Schema keyword, resolve `$ref`, assess semantic description quality or detect every possible incompatibility.

## Example job summary

| Tools checked | Errors | Warnings | Breaking changes |
|---:|---:|---:|---:|
| 2 | 1 | 0 | 1 |

| Rule | Errors | Warnings |
|---|---:|---:|
| `breaking.new-required` | 1 | 0 |

The JSON report lists each finding by file, path and rule. Access `status` (`pass` or `fail`), `tools-checked`, `errors-count`, `warnings-count` and `report-path` through step outputs such as `${{ steps.lint.outputs.status }}`.

## Run locally

```bash
python3.12 src/mcp_contract_lint.py --manifest-file examples/tools-manifest.json --baseline-file examples/tools-baseline.json
# Development only
python3.12 -m pip install pytest
python3.12 -m pytest -q
```

## Optional paid resources from RannyX

The linter is free under the [MIT license](LICENSE). For server implementation examples, the [MCP Server Production Starter Kit ($19)](https://rxlee3.gumroad.com/l/cjxqmp) includes production stdio and HTTP templates, 79 tests and 20 HTTP contract tests. The [Complete 5-in-1 AI Agent & MCP Engineering Suite ($39)](https://rxlee3.gumroad.com/l/qklfjg) includes 521 tests and saves $52 compared with separate purchases. [Browse the storefront](https://rxlee123.github.io/).

The [7-in-1 All-Access Suite ($49)](https://rxlee3.gumroad.com/l/memccg) saves $80 compared with buying all seven kits separately.

## RannyX tools, servers & services

After linting the saved manifest, check the server’s live `tools/list` response with the [MCP Stdio Health Probe CLI](https://gist.github.com/rxlee123/e3f600e66ce439f06cbd54da51618377).

For capacity planning after contract checks, estimate MCP queue saturation with [mcp_concurrency_audit.py](https://gist.github.com/rxlee123/141a40d74fc64af9a9d3bf39735cdded).
Compare timeout budgets in the [MCP Concurrency & Timeout Planner](https://rxlee123.github.io/tools/mcp-latency-concurrency-planner.html).

Try [MCP Schema Linter](https://rxlee123.github.io/tools/mcp-schema-linter.html) or browse the [full seven-tool directory](https://rxlee123.github.io/tools/) — free browser tools with no CDN dependencies.

Related live Official MCP Registry / GHCR Docker servers: [agent-ci-mcp-server](https://github.com/rxlee123/agent-ci-mcp-server) (`io.github.rxlee123/agent-ci-mcp-server`, `ghcr.io/rxlee123/agent-ci-mcp-server`), [mcp-guard-mcp-server](https://github.com/rxlee123/mcp-guard-mcp-server) (`io.github.rxlee123/mcp-guard-mcp-server`, `ghcr.io/rxlee123/mcp-guard-mcp-server`), and [rag-eval-mcp-server](https://github.com/rxlee123/rag-eval-mcp-server) (`io.github.rxlee123/rag-eval-mcp-server`, `ghcr.io/rxlee123/rag-eval-mcp-server`).

[RannyX Engineering Studio fixed-scope services](https://rxlee123.github.io/#services) · [MCP Server Production Starter Kit ($19)](https://rxlee3.gumroad.com/l/cjxqmp) · [Complete 5-in-1 Suite ($39)](https://rxlee3.gumroad.com/l/qklfjg).

<!-- RannyX ecosystem links -->
