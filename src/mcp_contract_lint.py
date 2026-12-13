"""Offline MCP snapshot linting for CI."""

import argparse
import glob
import json
import os
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

TYPES = {"null", "integer", "number", "boolean", "string", "object", "array"}
NAME = re.compile("[a-zA-Z0-9_-]{1,64}")


def text(x):
    return isinstance(x, str) and bool(x.strip())


def valid_uri(uri):
    if not text(uri) or re.search(r'[\s\x00-\x1f<>"{}|\\^`]|%(?![\da-fA-F]{2})', uri):
        return False
    try:
        parts = urlsplit(uri)
        if not parts.scheme or not (parts.path or parts.hostname):
            return False
        if parts.scheme in ("http", "https") and not parts.hostname:
            return False
        return parts.port is None or bool(parts.hostname)
    except ValueError:
        return False


def accepted(schema):
    if schema is False:
        return set()
    if schema is True or "type" not in schema:
        return TYPES
    t = schema["type"]
    types = set(t if isinstance(t, list) else [t])
    if "number" in types:
        types.add("integer")
    return types


class Linter:
    def __init__(self, strict=True, require_output=False):
        self.strict = strict
        self.require_output = require_output
        self.errors = []
        self.warnings = []
        self.tools = {}
        self.checked = 0
        self.seen = set()
        self.source = ""

    def issue(self, rule, path, warning=False):
        target = self.warnings if warning else self.errors
        target.append({"rule": rule, "file": self.source, "path": path})

    def schema(self, s, path, root=True):
        if not root and isinstance(s, bool):
            return
        if not isinstance(s, dict):
            self.issue("schema.object", path)
            return
        if root and s.get("type") != "object":
            self.issue("schema.root-type", path)
        if "type" in s:
            types = s["type"] if isinstance(s["type"], list) else [s["type"]]
            if (
                not types
                or any(not isinstance(t, str) or t not in TYPES for t in types)
                or len(set(types)) != len(types)
            ):
                self.issue("schema.type", path)
        if "enum" in s and (not isinstance(s["enum"], list) or not s["enum"]):
            self.issue("schema.enum", path)
        props = s.get("properties", {})
        if not isinstance(props, dict):
            self.issue("schema.properties", path)
            props = {}
        for key, sub in props.items():
            self.schema(sub, f"{path}.properties.{key}", False)
        required = s.get("required", [])
        if (
            not isinstance(required, list)
            or not all(isinstance(k, str) for k in required)
            or len(set(required)) != len(required)
        ):
            self.issue("schema.required", path)
        else:
            for key in required:
                if key not in props:
                    self.issue("schema.required-exists", f"{path}.{key}")
        for key in ("items", "additionalProperties", "not"):
            if key in s:
                self.schema(s[key], f"{path}.{key}", False)
        for key in ("anyOf", "oneOf", "allOf"):
            if key not in s:
                continue
            if not isinstance(s[key], list) or not s[key]:
                self.issue("schema.composition", f"{path}.{key}")
            else:
                for i, sub in enumerate(s[key]):
                    self.schema(sub, f"{path}.{key}[{i}]", False)

    def prompt(self, args, path):
        if not isinstance(args, list):
            self.issue("prompt.arguments", path)
            return
        seen = set()
        for i, arg in enumerate(args):
            loc = f"{path}.arguments[{i}]"
            if not isinstance(arg, dict) or not text(arg.get("name")):
                self.issue("prompt.argument", loc)
                continue
            if arg["name"] in seen:
                self.issue("prompt.duplicate-argument", loc)
            seen.add(arg["name"])
            if not isinstance(arg.get("required", False), bool):
                self.issue("prompt.required", loc)
            if "description" in arg and not text(arg["description"]):
                self.issue("prompt.description", loc, not self.strict)

    def entry(self, kind, item, path):
        if kind == "tool":
            self.checked += 1
        if not isinstance(item, dict):
            self.issue(kind + ".object", path)
            return
        name = item.get("name")
        if not text(name) or (kind == "tool" and not NAME.fullmatch(name)):
            self.issue(kind + ".name", path)
        elif kind != "resource":
            if (kind, name) in self.seen:
                self.issue(kind + ".unique", path)
            self.seen.add((kind, name))
            if kind == "tool":
                self.tools[name] = item
        desc = item.get("description")
        if not text(desc) or desc.strip().lower() in ("todo", "tbd", "..."):
            self.issue(kind + ".description", path, not self.strict)
        if kind == "tool":
            for key, needed in [
                ("inputSchema", True),
                ("outputSchema", self.require_output),
            ]:
                if key in item:
                    self.schema(item[key], path + "." + key)
                elif needed:
                    self.issue("tool.missing-" + key, path)
        elif kind == "prompt":
            self.prompt(item.get("arguments", []), path)
        elif not valid_uri(item.get("uri")):
            self.issue("resource.uri", path)

    def manifest(self, data):
        if isinstance(data, dict) and ("result" in data or "jsonrpc" in data):
            ident = data.get("id")
            if (
                data.get("jsonrpc") != "2.0"
                or type(ident) not in (str, int)
                or "error" in data
            ):
                self.issue("rpc.envelope", "$")
            data = data.get("result")
        keys = ("tools", "resources", "prompts")
        if not isinstance(data, dict) or not any(k in data for k in keys):
            self.issue("manifest.shape", "$")
            return
        for key in keys:
            entries = data.get(key, [])
            if not isinstance(entries, list):
                self.issue("manifest.collection", key)
            else:
                for i, item in enumerate(entries):
                    self.entry(key[:-1], item, f"{key}[{i}]")

    def load(self, path):
        self.source = str(path)
        try:
            self.manifest(
                json.loads(
                    Path(path).read_text(encoding="utf-8"),
                    parse_constant=reject_constant,
                )
            )
        except (OSError, ValueError, RecursionError) as exc:
            self.issue("manifest.read", str(exc))

    def drift(self, baseline):
        self.source = baseline.source
        for name, old in baseline.tools.items():
            if name not in self.tools:
                self.issue("breaking.removed-tool", name)
                continue
            before = old["inputSchema"]
            after = self.tools[name]["inputSchema"]
            for param in sorted(
                set(after.get("required", [])) - set(before.get("required", []))
            ):
                self.issue("breaking.new-required", f"{name}.{param}")
            for param, schema in before.get("properties", {}).items():
                new = after.get("properties", {}).get(
                    param, after.get("additionalProperties", True)
                )
                if accepted(schema) - accepted(new):
                    self.issue("breaking.narrowed-type", f"{name}.{param}")


def reject_constant(value):
    raise ValueError(f"Invalid JSON constant {value}")


def report(linter, path):
    errors, warnings = linter.errors, linter.warnings
    status = "fail" if errors else "pass"
    breaking = sum(e["rule"].startswith("breaking.") for e in errors)
    outputs = {
        "status": status,
        "tools-checked": linter.checked,
        "errors-count": len(errors),
        "warnings-count": len(warnings),
        "report-path": path,
    }
    data = {k.replace("-", "_"): v for k, v in outputs.items()}
    data.update(errors=errors, warnings=warnings, breaking_changes=breaking)
    Path(path).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    lines = [
        f"## MCP Contract Lint · {status}",
        "",
        "| Tools checked | Errors | Warnings | Breaking changes |",
        "|---:|---:|---:|---:|",
        f"| {linter.checked} | {len(errors)} | {len(warnings)} | {breaking} |",
    ]
    counts = [Counter(x["rule"] for x in group) for group in (errors, warnings)]
    if errors or warnings:
        lines.extend(["", "| Rule | Errors | Warnings |", "|---|---:|---:|"])
        for rule in sorted(counts[0] | counts[1]):
            lines.append(f"| `{rule}` | {counts[0][rule]} | {counts[1][rule]} |")
    summary = "\n".join(lines) + "\n"
    print(summary)
    for key, body in [
        ("GITHUB_STEP_SUMMARY", summary),
        ("GITHUB_OUTPUT", "".join(f"{k}={v}\n" for k, v in outputs.items())),
    ]:
        if os.getenv(key):
            with open(os.environ[key], "a", encoding="utf-8") as stream:
                stream.write(body)


def boolean(value):
    if value.lower() not in ("true", "false"):
        raise argparse.ArgumentTypeError("expected true or false")
    return value.lower() == "true"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest-file", required=True, action="append")
    parser.add_argument("--baseline-file")
    parser.add_argument("--strict-descriptions", type=boolean, default=True)
    parser.add_argument(
        "--require-output-schema", type=boolean, nargs="?", const=True, default=False
    )
    parser.add_argument("--max-tools", type=int, default=100)
    parser.add_argument("--fail-on-error", type=boolean, default=True)
    parser.add_argument("--report-path", default="mcp-contract-report.json")
    args = parser.parse_args(argv)
    if args.max_tools < 0 or re.search(r"[\r\n]", args.report_path):
        parser.error("invalid limit or report path")
    lint = Linter(args.strict_descriptions, args.require_output_schema)
    paths = set()
    for pattern in args.manifest_file:
        matches = {p for p in glob.glob(pattern, recursive=True) if Path(p).is_file()}
        if not matches:
            lint.issue("manifest.no-match", pattern)
        paths.update(matches)
    if Path(args.report_path).resolve() in {
        Path(p).resolve() for p in paths | {args.baseline_file} if p
    }:
        parser.error("report would overwrite an input")
    for path in sorted(paths):
        lint.load(path)
    if args.baseline_file:
        baseline = Linter(False)
        baseline.load(args.baseline_file)
        lint.errors.extend(baseline.errors)
        if not lint.errors:
            lint.drift(baseline)
    if lint.checked > args.max_tools:
        lint.source = ""
        lint.issue("limits.max-tools", str(args.max_tools))
    report(lint, args.report_path)
    return int(bool(lint.errors) and args.fail_on_error)


if __name__ == "__main__":
    raise SystemExit(main())
