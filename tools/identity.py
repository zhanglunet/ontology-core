#!/usr/bin/env python3
"""Identity registry: many names and accounts, one stable ID.

Stdlib only. Usage:
    python3 tools/identity.py check   <identity.json> [--previous <old.json>]
    python3 tools/identity.py resolve <identity.json> <reference> [--type Person] [--system email]
    python3 tools/identity.py aliases <identity.json> [--type Person ...]
    python3 tools/identity.py table   <identity.json> --type Person

resolve prints one JSON object. aliases prints an aliases.json, table prints a
CSV that gate 2 can read as core:<Type>. Format and rules: spec/identity.md.

Output can quote names and accounts; treat it like the registry itself.

Exit code 0 = valid / resolved, 1 = violations or not resolved, 2 = usage/IO error.
"""
import argparse
import csv
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from validate import URN_RE, alias_key, load_json, urn_error  # noqa: E402

CORE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "core", "core.json")
TOP_KEYS = {"core_version", "entities", "homonyms", "notes"}
ENVELOPE = ["evidence", "recorded_at", "version", "data_scope"]
LIVE_KEYS = {"names", "accounts", *ENVELOPE}
REDIRECT_KEYS = {"redirect_to", "reason", *ENVELOPE}


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def type_of(urn):
    return URN_RE.fullmatch(urn).group(2)


def spellings(entry):
    """(system, spelling) for everything that points to an entry; names have
    no system."""
    for name in entry.get("names", []):
        yield None, name
    for system, values in entry.get("accounts", {}).items():
        for value in values:
            yield system, value


def check_envelope(entry, where, errors):
    for field in ("evidence", "data_scope"):
        if not is_text(entry.get(field)):
            errors.append(f"{where}: {field} must be a non-empty string")
    version = entry.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        errors.append(f"{where}: version must be a whole number from 1")
    try:
        datetime.fromisoformat(entry.get("recorded_at"))
    except (TypeError, ValueError):
        errors.append(f"{where}: recorded_at must be an ISO date or time")


def check_spellings(entry, where, errors):
    names, accounts = entry.get("names", []), entry.get("accounts", {})
    if not isinstance(names, list):
        errors.append(f"{where}: names must be a list")
        names = []
    if not isinstance(accounts, dict):
        errors.append(f"{where}: accounts must be an object of system to list of values")
        accounts = {}
    groups = [("names", names)]
    for system, values in accounts.items():
        if not system or system != alias_key(system):
            errors.append(f"{where}: account system {system!r} must be lower case "
                          "without extra spaces")
        if not isinstance(values, list) or not values:
            errors.append(f"{where}: accounts.{system} must be a non-empty list")
            continue
        groups.append((f"accounts.{system}", values))
    for label, values in groups:
        for value in values:
            # A number would lose leading zeros, so 0017 has to be a string.
            if not is_text(value):
                errors.append(f"{where}: {label} has {value!r}, not a non-empty string")
            elif value.strip().lower().startswith("urn:"):
                errors.append(f"{where}: {label} has {value!r}, which reads as a stable ID")
    if not names and not accounts:
        errors.append(f"{where}: needs at least one name or account")


def check_redirect(urn, entry, entities, errors):
    targets = entry["redirect_to"]
    if (not isinstance(targets, list) or not targets
            or not all(isinstance(t, str) for t in targets) or len(set(targets)) != len(targets)):
        errors.append(f"{urn}: redirect_to must be a list of different IDs")
        return
    if not is_text(entry.get("reason")):
        errors.append(f"{urn}: a redirect needs a reason")
    for target in targets:
        if target not in entities:
            errors.append(f"{urn}: redirects to {target!r}, which is not in the registry")
        elif type_of(target) != type_of(urn):
            errors.append(f"{urn}: redirects to {target}, which has another type")


def check_cycles(entities, errors):
    done = set()

    def visit(urn, path):
        if urn in path:
            errors.append("redirects form a loop: " + " -> ".join(path[path.index(urn):] + [urn]))
            return
        if urn in done:
            return
        for target in entities[urn].get("redirect_to", []):
            visit(target, path + [urn])
        done.add(urn)

    for urn in entities:
        visit(urn, [])


def check_holders(registry, homonyms, errors, warnings):
    """Every spelling must lead to one entity, or a person must have said that
    it does not."""
    declared = {}
    if not isinstance(homonyms, list):
        errors.append("homonyms must be a list")
        homonyms = []
    for i, item in enumerate(homonyms):
        ids = item.get("ids") if isinstance(item, dict) else None
        if (not isinstance(item, dict) or set(item) != {"name", "ids"} or not is_text(item["name"])
                or not isinstance(ids, list) or len(ids) < 2
                or not all(isinstance(u, str) and u in registry.entities for u in ids)
                or len({type_of(u) for u in ids}) != 1):
            errors.append(f"homonyms #{i} needs a name and two or more registered ids of one type")
            continue
        key = (type_of(ids[0]), alias_key(item["name"]))
        if key in declared:
            errors.append(f"homonyms #{i}: {item['name']!r} is already declared")
        declared[key] = set(ids)

    actual = {}
    for (etype, key), found in registry.index.items():
        by_system = {}
        for urn, system, _ in found:
            by_system.setdefault(system, set()).add(urn)
        for system, urns in by_system.items():
            if len(urns) < 2:
                continue
            if system is None:
                actual[etype, key] = urns
            else:
                errors.append(f"account {system} {key!r} belongs to {sorted(urns)}; "
                              "one account is one entity")
        everyone = set().union(*by_system.values())
        if len(everyone) > 1 and all(len(urns) < 2 for urns in by_system.values()):
            warnings.append(f"{key!r} means {sorted(everyone)} in different systems; it only "
                            "resolves together with its system")
    for etype, key in sorted(set(declared) | set(actual)):
        said, held = declared.get((etype, key)), actual.get((etype, key), set())
        if said is None:
            errors.append(f"name {key!r} is shared by {sorted(held)}; merge them if they are the "
                          "same, or list the name under homonyms if they are not")
        elif said != held:
            errors.append(f"homonyms: {key!r} lists {sorted(said)}, but the name is "
                          f"held by {sorted(held)}")


class Registry:
    """A registry whose structure is sound. Build it with load() or check()."""

    def __init__(self, entities):
        self.entities = entities
        self.index = {}  # (type, spelling key) -> [(id, system or None, spelling)]
        for urn, entry in entities.items():
            for system, text in spellings(entry):
                self.index.setdefault((type_of(urn), alias_key(text)), []).append(
                    (urn, system, text))

    def final_ids(self, urn):
        """The live IDs an ID stands for: itself, or where it redirects to."""
        targets = self.entities[urn].get("redirect_to")
        if targets is None:
            return {urn}
        return set().union(*(self.final_ids(t) for t in targets))

    def resolve(self, reference, etype=None, system=None):
        """{"status", "reference", "id", "candidates"}. id is set only when
        there is exactly one answer; this never picks between candidates.

        status: resolved, ambiguous, unresolved (no such name or account) or
        orphan (an ID that is not registered).
        """
        text = reference.strip()
        if text.lower().startswith("urn:"):
            known = text in self.entities and (etype is None or type_of(text) == etype)
            found, missing = self.final_ids(text) if known else set(), "orphan"
        else:
            key, missing = alias_key(text), "unresolved"
            types = [etype] if etype else {t for t, _ in self.index}
            found = {urn for t in types for urn, s, _ in self.index.get((t, key), [])
                     if system is None or s == system}
        status = missing if not found else "resolved" if len(found) == 1 else "ambiguous"
        return {"status": status, "reference": reference,
                "id": next(iter(found)) if status == "resolved" else None,
                "candidates": sorted(found) if status == "ambiguous" else []}

    def aliases(self, types=None):
        """(alias table, spellings left out because they are ambiguous).

        A merged ID is a spelling of the ID it redirects to, so that readers
        of the table still find facts linked before the merge.
        """
        table, left_out = {}, {}
        types = set(types or (t for t, _ in self.index))
        for (etype, _), found in self.index.items():
            if etype not in types:
                continue
            for _, _, text in found:
                owners = {urn for t in types
                          for urn, _, _ in self.index.get((t, alias_key(text)), [])}
                if len(owners) == 1:
                    table[text] = next(iter(owners))
                else:
                    left_out[alias_key(text)] = sorted(owners)
        for urn, entry in self.entities.items():
            if "redirect_to" in entry and type_of(urn) in types:
                targets = self.final_ids(urn)
                if len(targets) == 1:
                    table[urn] = next(iter(targets))
                else:
                    left_out[urn] = sorted(targets)
        return dict(sorted(table.items())), dict(sorted(left_out.items()))

    def rows(self, etype):
        """Live entities of a type, without names or accounts. A merged ID is
        absent, so that gate 2 reports the facts that still use it."""
        return [{"id": urn, **{f: entry[f] for f in ENVELOPE}}
                for urn, entry in sorted(self.entities.items())
                if type_of(urn) == etype and "redirect_to" not in entry]


def check(doc, core):
    """(Registry or None, errors, warnings)."""
    errors, warnings = [], []
    unknown = sorted(set(doc) - TOP_KEYS)
    if unknown:
        errors.append(f"unknown keys {unknown}")
    if doc.get("core_version") != core["version"]:
        errors.append(f"core_version {doc.get('core_version')!r} != core {core['version']!r}")
    entities = doc.get("entities")
    if not isinstance(entities, dict) or not entities:
        return None, errors + ["entities must be a non-empty object"], warnings

    core_types, spelled = set(core["entities"]), {}
    for urn, entry in entities.items():
        twin = spelled.setdefault(alias_key(urn), urn)
        if twin != urn:  # alias tables ignore case, so one would answer for the other
            errors.append(f"{twin!r} and {urn!r} differ only in case or spacing")
        problem = urn_error(urn, "core", core_types, set())
        if problem is None and not urn.startswith("urn:onto:core:"):
            problem = "is not a shared core entity; its own repository registers it"
        if problem:
            errors.append(f"{urn!r} {problem}")
        if not isinstance(entry, dict):
            errors.append(f"{urn}: must be an object")
    if errors:
        return None, errors, warnings

    for urn, entry in entities.items():
        redirect = "redirect_to" in entry
        unknown = sorted(set(entry) - (REDIRECT_KEYS if redirect else LIVE_KEYS))
        if unknown:
            errors.append(f"{urn}: {'a redirect' if redirect else 'an entity'} "
                          f"cannot have {unknown}")
        check_envelope(entry, urn, errors)
        if redirect:
            check_redirect(urn, entry, entities, errors)
        else:
            check_spellings(entry, urn, errors)
    if errors:
        return None, errors, warnings
    check_cycles(entities, errors)
    if errors:
        return None, errors, warnings

    registry = Registry(entities)
    check_holders(registry, doc.get("homonyms", []), errors, warnings)
    return registry, errors, warnings


def compare(old, new):
    """(errors, warnings) for replacing registry old with new."""
    errors, warnings = [], []
    for urn, before in old.entities.items():
        after = new.entities.get(urn)
        if after is None:
            errors.append(f"{urn} was removed; a published ID stays, as a redirect if need be")
            continue
        if after == before:
            continue
        if after["version"] <= before["version"]:
            errors.append(f"{urn} changed, but its version did not go up from {before['version']}")
        if "redirect_to" in before:
            if after.get("redirect_to") != before["redirect_to"]:
                warnings.append(f"{urn} no longer redirects to {before['redirect_to']}")
        elif "redirect_to" not in after:
            keys = [{(s, alias_key(t)) for s, t in spellings(e)} for e in (before, after)]
            if not keys[0] & keys[1]:
                warnings.append(f"{urn} shares no name or account with its earlier entry; "
                                "an ID must not be reused for someone else")
    owners = {(type_of(urn), system, alias_key(text)): urn for urn, entry in new.entities.items()
              for system, text in spellings(entry) if system is not None}
    for urn, before in old.entities.items():
        for system, text in spellings(before):
            label = f"account {system}" if system else "name"
            was = old.resolve(text, type_of(urn), system)["status"]
            now = new.resolve(text, type_of(urn), system)["status"]
            if now == "unresolved":
                warnings.append(f"{label} {text!r} of {urn} no longer leads anywhere")
            elif was == "resolved" and now == "ambiguous":
                warnings.append(f"{label} {text!r} of {urn} is now ambiguous; review facts "
                                "already linked through it")
            owner = owners.get((type_of(urn), system, alias_key(text)))
            if owner and urn in new.entities and owner not in new.final_ids(urn):
                warnings.append(f"account {system} {text!r} moved from {urn} to {owner}; facts "
                                "already linked through it keep the old ID")
    return errors, warnings


def read(path, core):
    """(Registry or None, errors, warnings); OSError if there is no such file."""
    if not os.path.isfile(path):
        raise OSError(f"no such file: {path}")
    errors = []
    doc = load_json(path, errors)
    return (None, errors, []) if doc is None else check(doc, core)


def load(path, core_path=CORE_PATH):
    """A valid Registry, or ValueError listing what is wrong with it."""
    with open(core_path, encoding="utf-8") as f:
        core = json.load(f)
    registry, errors, _ = read(path, core)
    if errors:
        raise ValueError(f"{path}: " + "; ".join(errors))
    return registry


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--core", default=CORE_PATH)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "resolve", "aliases", "table"):
        commands.add_parser(name).add_argument("registry")
    commands.choices["check"].add_argument("--previous")
    commands.choices["resolve"].add_argument("reference")
    commands.choices["resolve"].add_argument("--type")
    commands.choices["resolve"].add_argument("--system")
    commands.choices["aliases"].add_argument("--type", action="append")
    commands.choices["table"].add_argument("--type", required=True)
    args = parser.parse_args(argv[1:])

    try:
        with open(args.core, encoding="utf-8") as f:
            core = json.load(f)
        wanted = getattr(args, "type", None) or []
        for etype in [wanted] if isinstance(wanted, str) else wanted:
            if etype not in core["entities"]:
                print(f"ERROR unknown core type {etype!r}", file=sys.stderr)
                return 2
        registry, errors, warnings = read(args.registry, core)
        if args.command == "check" and args.previous:
            old, old_errors, _ = read(args.previous, core)
            errors += [f"previous registry: {e}" for e in old_errors]
            if registry and old:
                for total, part in zip((errors, warnings), compare(old, registry)):
                    total += part
    except (OSError, ValueError) as e:
        print(f"ERROR {e}", file=sys.stderr)
        return 2

    # Only check talks on stdout; the other commands' stdout is their result.
    out = sys.stdout if args.command == "check" else sys.stderr
    for e in errors:
        print(f"ERROR {e}", file=out)
    if args.command == "check":
        for w in warnings:
            print(f"WARN {w}")
    if errors:
        print(f"{len(errors)} violation(s) in {args.registry}", file=out)
        return 1

    if args.command == "check":
        live = sum("redirect_to" not in e for e in registry.entities.values())
        print(f"OK {args.registry}: {live} entities, {len(registry.entities) - live} redirects, "
              f"{len(warnings)} warning(s)")
    elif args.command == "resolve":
        if args.system and args.system not in {s for f in registry.index.values() for _, s, _ in f}:
            print(f"ERROR no account in the registry has system {args.system!r}", file=sys.stderr)
            return 2
        result = registry.resolve(args.reference, args.type, args.system)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["status"] == "resolved" else 1
    elif args.command == "aliases":
        table, left_out = registry.aliases(args.type)
        print(json.dumps({"aliases": table}, ensure_ascii=False, indent=2))
        for key, urns in left_out.items():
            print(f"NOTE left out {key!r}: it could be any of {urns}", file=sys.stderr)
    else:
        writer = csv.DictWriter(sys.stdout, ["id", *ENVELOPE], lineterminator="\n")
        writer.writeheader()
        writer.writerows(registry.rows(args.type))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
