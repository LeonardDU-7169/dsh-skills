# dsh-skills

A private, curated collection of my personal agent skills for DeepSeek Harness (DSH).

Each skill is a self-contained directory anchored by a `SKILL.md` (YAML frontmatter + instructions), optionally shipping `references/` and `scripts/`. Skills are written for agent consumption and distilled from real hands-on sessions. Skills here are **account-agnostic**: no real usernames, tokens, or secrets ever live in this repository — credentials are supplied by the caller at invocation time.

## Repository structure

```
dsh-skills/
├── README.md                  # this catalog
├── LICENSE
└── skills/
    └── <skill-name>/
        ├── SKILL.md           # DSH-compatible skill (frontmatter + body)
        ├── references/        # optional: formats and craft notes
        └── scripts/           # optional: deterministic helpers
```

## Installing a skill into DSH

Copy the skill directory into your DSH skills home and restart the session (or start a new one):

```bash
cp -r skills/npm-scoped-release ~/.dsh/skills/
```

## Catalog

| Skill | Category | Trigger scenarios | Version |
|---|---|---|---|
| [npm-scoped-release](skills/npm-scoped-release/SKILL.md) | publishing | Publish/update npm packages or DSH plugins to npm (scoped-first, staged publishing, web approval); handle EOTP/E403/E_STAGE_REQUIRED/ERESOLVE; unpublish or migrate a package | 1.0.0 |
| [novel-to-script](skills/novel-to-script/SKILL.md) | writing | Adapt Chinese novels/stories into a strict, parseable short-drama script (scene headers, cast with voice notes, props, action lines, dialogue); self-check with the bundled Python checker | 1.0.0 |

## Conventions

1. **Scoped package names by default** — npm packages are published as `@<scope>/<name>` (the npm username doubles as the personal scope; free accounts publish scoped packages publicly with explicit `--access public`).
2. **English-only READMEs** — published packages ship a single English `README.md` unless explicitly requested otherwise.
3. **Zero hardcoded credentials** — tokens and account identifiers are always invocation-time inputs; temporary credential files live under `/tmp` with `0600` permissions and are deleted when the task ends.
