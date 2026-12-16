# CodeTrail — increment 01

Goal: prove that Python can invoke a TypeScript analyzer and receive useful,
source-grounded JSON. This is a local prototype, not the full application.

## Run

Prerequisites: Python 3.10+ and Node.js 22+ with npm. No API keys, Python packages,
database, or Docker are needed. Commands assume you are inside `codetrail`.

```bash
npm ci --prefix analyzer --ignore-scripts
python3 analyze.py
python3 -m unittest discover -s tests -v
```

The default example should return **3 files, 3 functions, and 2 import edges**.
An unknown import keeps `target: null`; it does not generate a verified edge.

Analyze another small trusted TypeScript directory:

```bash
python3 analyze.py /absolute/path/to/source
```

Save the output if helpful:

```bash
python3 analyze.py > output.json
```

## Read these files in order

1. `fixtures/tiny-app/jobs.ts`: a named function that checks a deadline.
2. `fixtures/tiny-app/applications.ts`: imports and uses that function.
3. `fixtures/tiny-app/controller.ts`: an arrow function that imports application logic.
4. `analyze.py`: Python's subprocess bridge and CLI.
5. `analyzer/index.mjs`: source discovery, syntax analysis, JSON output.

The analyzer runner is JavaScript (`.mjs`) so it needs no compilation step.
The code it *analyzes* is TypeScript. FastAPI will later call the same Python layer.

## Walkthrough

`analyze.py` resolves a directory, locates Node, and calls `subprocess.run`.
The arguments are a list, not a shell command string. `capture_output=True`
captures stdout and stderr; `text=True` decodes them into strings. The 30-second
timeout prevents an indefinitely running child. Python waits for this child;
this work will eventually run in a background worker, not an async API handler.

Node loads the analyzer's own dependencies. The analyzer opens target `.ts` files
as text through ts-morph, which builds an abstract syntax tree (AST): a structured
representation of declarations and expressions. It does not execute target code.

We collect top-level named function declarations and top-level variables whose
initializers are arrow functions or function expressions. Each result has a name,
kind, and 1-based inclusive start/end lines. Imports retain their module specifier
and line number. A resolved target must belong to the indexed file set before we
emit an `imports` edge.

Node writes JSON to stdout. Errors go to stderr with a nonzero exit status.
Python checks that status, parses stdout using `json.loads`, checks the schema
version, and prints formatted JSON. The version check is deliberately minimal;
full typed response validation belongs in a later increment.

Example edge:

```json
{
  "source": "applications.ts",
  "target": "jobs.ts",
  "kind": "imports",
  "line": 1
}
```

This proves an import exists. It does **not** prove runtime execution order.

## Boundaries

- Only `.ts` files, excluding `.d.ts`; no TSX, JavaScript, or Python analysis yet.
- Excludes node_modules, dist, build, .git, and symlink entries.
- Does not load the target tsconfig; aliases and complex module resolution may fail.
- No class methods, nested-function inventory, re-export edges, or call graph yet.
- No type-checking guarantee: parsing does not establish that a project compiles.
- Empty directories produce an empty result. Unresolved imports stay explicit.
- No GitHub fetching, AI, embeddings, FastAPI, database, or UI in this increment.
- Intended for small local fixtures; size/output quotas and stronger isolation are
  required before processing public user submissions.

## Verification

The integration tests check exact fixture symbols/edges and source lines, unknown
imports, excluded dependencies, directory paths with spaces, empty inputs, and CLI
errors. A fixture containing a top-level throw verifies that analysis does not
execute the source.

## Your learning checkpoint

1. Why use stdout for JSON and stderr for errors?
2. Why does an import edge not prove that a function is called?
3. Add a top-level arrow function to jobs.ts. Run the analyzer and check that its
   name and location appear. Undo it before rerunning the exact-fixture tests.

Stop here until the Python-to-Node flow is clear. Next increment: a minimal
FastAPI foundation; no agent or database until its request flow is understood.

Suggested first commit after running locally:

```bash
git init
git add .
git commit -m "Add local TypeScript analysis prototype"
```

The `.gitignore` excludes installed dependencies and generated output. Never add
`node_modules` to Git.
