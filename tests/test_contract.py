import json
import subprocess
import sys
from pathlib import Path

import pytest

from src.mcp_contract_lint import Linter, main, valid_uri


def tool(**kwargs):
    return {
        "name": "weather",
        "description": "Get local weather",
        "inputSchema": {"type": "object"},
        **kwargs,
    }


def rules(data, **options):
    lint = Linter(**options)
    lint.manifest(data)
    return [x["rule"] for x in lint.errors]


@pytest.mark.parametrize("name", ["a", "b" * 64, "_", "my-TOOL_9", "123"])
def test_names(name):
    assert not rules({"tools": [tool(name=name)]})


@pytest.mark.parametrize(
    "name", ["", "a" * 65, "bad name", "a/b", "x.y", "å", "a\n", [], {}, 1, None]
)
def test_bad_names(name):
    assert rules({"tools": [tool(name=name)]}) == ["tool.name"]


def test_duplicate():
    assert rules({"tools": [tool(), tool()]}) == ["tool.unique"]


@pytest.mark.parametrize("desc", ["", "  ", "TODO", "tbd", "...", None, 7])
def test_description(desc):
    data = {"tools": [tool(description=desc)]}
    assert rules(data) == ["tool.description"]
    lint = Linter(False)
    lint.manifest(data)
    assert len(lint.warnings) == 1 and not lint.errors


@pytest.mark.parametrize(
    "change,rule",
    [
        ({"type": "array"}, "root-type"),
        ({"properties": None}, "properties"),
        ({"properties": {"a": []}}, "object"),
        ({"required": "x"}, "required"),
        ({"required": [1]}, "required"),
        ({"required": ["x", "x"]}, "required"),
        ({"required": ["x"]}, "required-exists"),
        ({"enum": []}, "enum"),
        ({"enum": "red"}, "enum"),
        ({"additionalProperties": 0}, "object"),
        ({"additionalProperties": {"type": "bogus"}}, "type"),
        ({"anyOf": []}, "composition"),
        ({"oneOf": {}}, "composition"),
        ({"allOf": [{"enum": []}]}, "enum"),
        ({"properties": {"a": {"type": "array", "items": {"type": "x"}}}}, "type"),
        (
            {"properties": {"a": {"properties": {}, "required": ["absent"]}}},
            "required-exists",
        ),
    ],
)
def test_schema(change, rule):
    assert "schema." + rule in rules(
        {"tools": [tool(inputSchema={"type": "object", **change})]}
    )


@pytest.mark.parametrize(
    "t",
    [
        "string",
        "object",
        "boolean",
        "integer",
        "number",
        "array",
        "null",
        ["integer", "null"],
    ],
)
def test_valid_property(t):
    schema = {
        "type": "object",
        "properties": {"v": {"type": t}},
        "required": ["v"],
        "additionalProperties": False,
    }
    assert not rules(
        {"tools": [tool(inputSchema=schema, outputSchema=schema)]}, require_output=True
    )


@pytest.mark.parametrize(
    "t", [[], {}, None, ["boolean", "boolean"], ["number", "float"], "int", 1]
)
def test_invalid_type(t):
    assert rules(
        {
            "tools": [
                tool(inputSchema={"type": "object", "properties": {"v": {"type": t}}})
            ]
        }
    ) == ["schema.type"]


def test_schema_presence():
    t = tool()
    del t["inputSchema"]
    assert rules({"tools": [t]}, require_output=True) == [
        "tool.missing-inputSchema",
        "tool.missing-outputSchema",
    ]
    assert rules({"tools": [tool(outputSchema=None)]}) == ["schema.object"]


@pytest.mark.parametrize(
    "uri",
    [
        "file:///tmp/catalog",
        "https://example.org:8000/a",
        "db+test://users/1",
        "urn:example:id",
        "custom:abc%20d",
    ],
)
def test_uri(uri):
    assert not rules(
        {"resources": [{"name": "catalog", "description": "Read catalog", "uri": uri}]}
    )


@pytest.mark.parametrize(
    "uri",
    [
        None,
        1,
        "",
        "abc",
        "https://",
        "http:foo",
        "x:",
        "x:bad path",
        "http://[bad",
        "http://host:bad",
        "urn:bad%z",
    ],
)
def test_bad_uri(uri):
    assert not valid_uri(uri)


@pytest.mark.parametrize(
    "args,rule",
    [
        (None, "arguments"),
        ([1], "argument"),
        ([{}], "argument"),
        ([{"name": " "}], "argument"),
        ([{"name": "a", "required": 1}], "required"),
        ([{"name": "a"}] * 2, "duplicate-argument"),
        ([{"name": "a", "description": ""}], "description"),
        ([{"name": "a", "required": True}], None),
    ],
)
def test_prompt(args, rule):
    errors = rules(
        {
            "prompts": [
                {"name": "ask", "description": "Ask about a city", "arguments": args}
            ]
        }
    )
    assert errors == (["prompt." + rule] if rule else [])


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        [],
        {"tools": None},
        {"resources": {}},
        {"prompts": [None]},
        {"result": {"tools": []}},
        {"jsonrpc": "1.0", "id": 1, "result": {"tools": []}},
        {"jsonrpc": "2.0", "id": True, "result": {"tools": []}},
        {"jsonrpc": "2.0", "id": 1, "error": {}, "result": {"tools": []}},
    ],
)
def test_invalid_snapshot(data):
    assert rules(data)


@pytest.mark.parametrize(
    "old,new,breaking",
    [
        ("number", "integer", True),
        ("integer", "number", False),
        ("number", "string", True),
        (["string", "null"], "string", True),
        ("string", ["string", "null"], False),
        ("array", "array", False),
    ],
)
def test_drift(old, new, breaking):
    def snapshot(t):
        lint = Linter()
        lint.manifest(
            {
                "tools": [
                    tool(
                        inputSchema={"type": "object", "properties": {"x": {"type": t}}}
                    )
                ]
            }
        )
        assert not lint.errors
        return lint

    current = snapshot(new)
    current.drift(snapshot(old))
    assert [e["rule"] for e in current.errors] == (
        ["breaking.narrowed-type"] if breaking else []
    )


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for var in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        monkeypatch.setenv(var, str(tmp_path / var))
    return tmp_path


def save(name, *entries):
    Path(name).write_text(json.dumps({"tools": entries}))


def test_glob_and_baseline(workspace):
    save("base.json", tool(), tool(name="removed"), tool(name="other"))
    save(
        "part1.json",
        tool(
            inputSchema={"type": "object", "properties": {"v": {}}, "required": ["v"]}
        ),
    )
    save("part2.json", tool(name="other"))
    assert main(["--manifest-file", "part*.json", "--baseline-file", "base.json"]) == 1
    report = json.loads(Path("mcp-contract-report.json").read_text())
    assert report["breaking_changes"] == 2
    assert {e["rule"] for e in report["errors"]} == {
        "breaking.removed-tool",
        "breaking.new-required",
    }
    assert "breaking.removed-tool" in Path("GITHUB_STEP_SUMMARY").read_text()
    assert Path("GITHUB_OUTPUT").read_text().splitlines() == [
        "status=fail",
        "tools-checked=2",
        "errors-count=2",
        "warnings-count=0",
        "report-path=mcp-contract-report.json",
    ]


@pytest.mark.parametrize("content", ["{", "NaN", "null", '{"tools": {}}'])
def test_invalid_file(content, workspace):
    Path("x").write_text(content)
    assert main(["--manifest-file", "x"]) == 1


def test_missing(workspace):
    assert main(["--manifest-file", "absent"]) == 1


def test_bad_baseline(workspace):
    save("current", tool())
    assert main(["--manifest-file", "current", "--baseline-file", "missing"]) == 1


def test_warning(workspace):
    save("current", tool(description=""))
    assert main(["--manifest-file", "current", "--strict-descriptions=false"]) == 0
    assert "warnings-count=1" in Path("GITHUB_OUTPUT").read_text()


@pytest.mark.parametrize(
    "args,code,status",
    [
        ([], 0, "pass"),
        (["--max-tools=0"], 1, "fail"),
        (["--require-output-schema=true"], 1, "fail"),
        (["--require-output-schema=true", "--fail-on-error=false"], 0, "fail"),
        (["--max-tools=-1"], 2, None),
        (["--fail-on-error=maybe"], 2, None),
    ],
)
def test_process(args, code, status, workspace):
    save("snapshot", tool())
    script = Path(__file__).resolve().parents[1] / "src/mcp_contract_lint.py"
    result = subprocess.run(
        [sys.executable, "-I", script, "--manifest-file=snapshot", *args], check=False
    )
    assert result.returncode == code
    if status:
        assert f"status={status}" in Path("GITHUB_OUTPUT").read_text()
