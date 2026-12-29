# Versions and releases

The repository has one version number, `version` in `core/core.json`. It covers the core, the file formats in `spec/` and the tools. `CHANGELOG.md` says what each version changed.

| Part | Goes up when | Example |
|---|---|---|
| major | a concept is removed or changes its meaning, or files in an existing format can no longer be read | an entity is renamed |
| minor | something is added: an entity, a relation, a field, a check | a new attribute type |
| patch | a tool or text is corrected, with nothing new to declare | a wrong finding is fixed |

A minor or patch version may find problems that earlier versions missed, so a check that used to pass can fail after an upgrade. The changelog lists these cases. A major version comes with a migration path.

## What `core_version` means

`core_version` in `manifest.json` and in the identity registry is the version the file was written for.

- An older version of the same major version is accepted; `validate.py` prints a note.
- A newer version, or another major version, blocks.

Repositories that share data therefore do not have to upgrade on the same day. Move to a newer core first, then raise `core_version`: once a file declares the newer version, an older core refuses it.

## Pinning and upgrading

Pin the commit of a release and name its version next to it. A tag can be moved, a commit cannot.

```yaml
ref: <commit of the release> # v0.3.0
```

To upgrade: read the changelog from your version on, change the pin, run the checks, fix what they report, then raise `core_version`.

## Making a release

1. In a pull request, set `version` in `core/core.json` and turn "Unreleased" in `CHANGELOG.md` into that version with its date. Set the same version in `.claude-plugin/plugin.json` and in `skills/ontology/SKILL.md`. Tests compare them.
2. After the merge, tag the merge commit `v<version>` and publish a GitHub release with the changelog section. Never move or reuse a tag.
