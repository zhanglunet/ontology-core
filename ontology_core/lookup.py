"""Look up concepts in one or more ontology/ directories.

Reads definitions only, never the data they describe. Nothing is guessed: a
name that fits several concepts is reported as ambiguous, a value whose
meaning is not written down is listed as such, and a directory that does not
pass validate.py is left out and named under "problems".
"""
import os

from . import CORE
import validate  # noqa: E402  (tools/ is on the path once the package is imported)

FILES = ("manifest", "model", "mappings", "capabilities", "aliases")
FIND_LIMIT = 20
# Shown to people and accepted as names. Same table as in README.md.
CORE_LABELS = {
    "Person": "人员", "Organization": "组织", "Project": "项目", "Task": "任务",
    "Document": "文档", "Meeting": "会议", "Decision": "决策", "Contract": "合同",
    "Agent": "智能体", "Capability": "能力", "Evidence": "证据", "Permission": "权限",
}
key = validate.alias_key


def discover(start="."):
    """The ontology/ directory of the project around `start`, or None."""
    folder = os.path.abspath(start)
    while True:
        candidate = os.path.join(folder, "ontology")
        if os.path.isfile(os.path.join(candidate, "manifest.json")):
            return candidate
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


def as_list(value):
    return value if isinstance(value, list) else [value]


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


class Ontology:
    """One valid ontology/ directory."""

    def __init__(self, folder):
        docs = {n: validate.load_json(os.path.join(folder, f"{n}.json"), []) for n in FILES}
        self.manifest = docs["manifest"]
        self.namespace = self.manifest["namespace"]
        self.entities = docs["model"].get("entities", {})
        self.model_notes = docs["model"].get("notes")
        self.mappings = docs["mappings"].get("mappings", {})
        self.capabilities = docs["capabilities"].get("capabilities", {})
        self.aliases = docs["aliases"].get("aliases", {})
        self.code_tables = docs["aliases"].get("code_tables", {})

    def full(self, name):
        """ActionItem -> meeting:ActionItem; core:Task stays."""
        return name if name == "*" or name.startswith("core:") else f"{self.namespace}:{name}"


class Catalog:
    def __init__(self, folders):
        self.ontologies, self.problems = [], []
        seen = {}
        for folder in folders:
            errors = validate.validate(folder, CORE)
            if errors:
                self.problems.append(f"{folder} was left out, it has {len(errors)} violation(s): "
                                     + "; ".join(errors[:3]))
                continue
            one = Ontology(folder)
            if one.namespace in seen:
                self.problems.append(f"{folder} was left out, {seen[one.namespace]} already uses "
                                     f"namespace {one.namespace!r}")
                continue
            seen[one.namespace] = folder
            self.ontologies.append(one)
        if not self.ontologies:
            self.problems.append("no usable ontology/ directory, so only the shared core was searched")
        self.concepts = {f"core:{n}": (None, n) for n in CORE["entities"]}
        for one in self.ontologies:
            self.concepts.update({one.full(n): (one, n) for n in one.entities})

    # --- names -----------------------------------------------------------

    def labels(self, concept):
        """Business names, the shared one first."""
        found = [CORE_LABELS[concept[5:]]] if concept.startswith("core:") else []
        for one in self.ontologies:
            for name, mapping in one.mappings.items():
                if one.full(name) == concept and is_text(mapping.get("label")):
                    found.append(mapping["label"].strip())
        return list(dict.fromkeys(found))

    def aliases(self, concept):
        """Other spellings in aliases.json that lead to the concept. Those
        of people and things (an ID, or any other name) are not told."""
        names = {key(n) for n in (concept, concept.partition(":")[2], *self.labels(concept))}
        owner = self.concepts[concept][0]
        return sorted({alias for one in self.ontologies if owner in (None, one)
                       for alias, target in one.aliases.items()
                       if key(target) in names and key(alias) not in names})

    def named(self, text):
        """The concepts a name stands for."""
        wanted = key(text)
        exact = [c for c in self.concepts if key(c) == wanted]
        return exact or [c for c in self.concepts if wanted in {
            key(n) for n in (c.partition(":")[2], *self.labels(c), *self.aliases(c))}]

    # --- one concept -----------------------------------------------------

    def ancestry(self, concept):
        """The concept, then every one it extends, nearest first."""
        one, name = self.concepts[concept]
        return [concept] if one is None else [
            one.full(n) for n in validate.ancestry(name, one.entities)]

    def fields(self, concept):
        """(attributes, relations), with what is inherited."""
        one, name = self.concepts[concept]
        entities = one.entities if one else {}
        attributes, relations = validate.full_model(
            name if one else concept, entities, CORE["entities"])
        relations = {rel: [one.full(t) if one else t for t in as_list(target)]
                     for rel, target in relations.items()}
        return attributes, relations

    def code_tables(self, one, enum):
        """(ontology, table name, codes) that may be for an attribute of a
        concept of `one`. Code tables do not say which attribute they are
        for, so each one whose enum holds all of the new values is told."""
        return [(owner, table, codes) for owner in self.ontologies if one in (None, owner)
                for table, codes in owner.code_tables.items()
                if codes and all(new in enum for new in codes.values())]

    def attribute(self, spec, one):
        spec = dict(spec)
        if "enum" in spec:
            meanings = spec.get("meanings")
            unexplained = [v for v in spec["enum"]
                           if not (isinstance(meanings, dict) and is_text(meanings.get(str(v))))]
            if unexplained:
                spec["meaning_not_written"] = unexplained
            tables = [{"ontology": owner.namespace, "code_table": table, "codes": codes,
                       # pending -> undecided, while pending is a current value too
                       "same_word_other_value": [
                           code for code, new in codes.items()
                           if any(key(str(v)) == key(code) and v != new for v in spec["enum"])]}
                      for owner, table, codes in self.code_tables(one, spec["enum"])
                      if any(code != new for code, new in codes.items())]
            if tables:
                spec["old_codes"] = tables
        return spec

    def summary(self, concept):
        labels = self.labels(concept)
        return {"concept": concept, "label": labels[0] if labels else None}

    def describe(self, name):
        found = self.named(name)
        if len(found) != 1:
            result = {"status": "ambiguous" if found else "none", "asked": name,
                      "candidates": [self.summary(c) for c in found]}
            if not found:
                result["similar"] = [{k: i[k] for k in ("concept", "label")}
                                     for i in self.find(name)["items"] if "concept" in i][:5]
            return self.answer(result)
        concept = found[0]
        one, local = self.concepts[concept]
        spec = one.entities[local] if one else CORE["entities"][local]
        line = self.ancestry(concept)
        kinds = [c for c in self.concepts if c != concept and concept in self.ancestry(c)]
        attributes, relations = self.fields(concept)
        labels = self.labels(concept)
        return self.answer({
            "status": "found", "asked": name, "concept": concept,
            "label": labels[0] if labels else None,
            "other_names": labels[1:] + self.aliases(concept),
            "notes": spec.get("notes"),
            "extends": line[1:],
            "extended_by": kinds,
            "attributes": {n: self.attribute(s, one) for n, s in attributes.items()},
            "relations": relations,
            "referenced_by": self.referenced_by(line),
            "stored_in": self.stored_in(concept),
            "visible_to": [{"ontology": o.namespace, "data_scope": o.manifest["data_scope"]}
                           for o in self.ontologies if o is one or self.maps(o, concept)],
            "capabilities": self.used_by([*line, "*"], [concept, *kinds, "*"]),
            "every_fact_needs": CORE["fact_envelope"]["required"],
        })

    @staticmethod
    def maps(one, concept):
        return any(one.full(n) == concept for n in one.mappings)

    def referenced_by(self, line):
        """Relations, inherited ones too, that may point to it: to itself,
        to something it extends, or to anything ("*")."""
        found = []
        for concept in self.concepts:
            for relation, targets in self.fields(concept)[1].items():
                for target in targets:
                    if target == "*" or target in line:
                        found.append({"concept": concept, "relation": relation, "points_to": target})
        return found

    def stored_in(self, concept):
        found = []
        for one in self.ontologies:
            for name, mapping in one.mappings.items():
                if one.full(name) == concept:
                    found.append({"ontology": one.namespace, **{
                        k: mapping[k] for k in ("source", "table", "fields") if k in mapping}})
        return found

    def used_by(self, line, kinds):
        """Capabilities that accept it (they take it, or something it
        extends) or return it (it, or something that extends it). Either may
        be declared as anything ("*")."""
        found = []
        for one in self.ontologies:
            for name, spec in one.capabilities.items():
                def fits(ref, types):
                    ref = ref.get("type") if isinstance(ref, dict) else ref
                    return any(isinstance(r, str) and one.full(r) in types for r in as_list(ref))
                takes = [arg for arg, ref in spec.get("input", {}).items() if fits(ref, line)]
                returns = fits(spec.get("output"), kinds)
                if takes or returns:
                    found.append({"ontology": one.namespace, "capability": name, "takes_it_as": takes,
                                  "returns_it": returns, "write": spec["write"],
                                  "gate": spec.get("gate")})
        return found

    # --- values ----------------------------------------------------------

    def value(self, text, concept=None):
        """What a status or code means: where it is a current value, and
        where it is an old code for one. Never converts by itself."""
        chosen = list(self.concepts)
        if concept is not None:
            chosen = self.named(concept)
            if len(chosen) != 1:
                return self.answer({"status": "ambiguous_concept" if chosen else "unknown_concept",
                                    "asked": text, "concept": concept,
                                    "candidates": [self.summary(c) for c in chosen]})
        current, old = [], []
        for name in chosen:
            one = self.concepts[name][0]
            for attr, spec in self.fields(name)[0].items():
                enum = spec.get("enum", [])
                meanings = spec.get("meanings") if isinstance(spec.get("meanings"), dict) else {}
                for v in enum:
                    if key(str(v)) == key(text):
                        current.append({**self.summary(name), "attribute": attr, "value": v,
                                        "meaning": meanings.get(str(v))})
                for owner, table, codes in self.code_tables(one, enum):
                    for code, new in codes.items():
                        if key(code) == key(text) and code != new:
                            old.append({**self.summary(name), "attribute": attr,
                                        "ontology": owner.namespace, "code_table": table,
                                        "old_code": code, "value": new,
                                        "meaning": meanings.get(str(new))})
        status = "found" if len(current) + len(old) == 1 else "ambiguous" if current or old else "none"
        return self.answer({"status": status, "asked": text, "current_value_of": current,
                            "old_code_for": old})

    # --- search ----------------------------------------------------------

    def find(self, words, limit=FIND_LIMIT):
        """Concepts and capabilities whose names, notes or values contain a
        word, best match first. Compares spelling, not meaning."""
        terms = [key(w) for w in words.split()]
        scored = []
        for concept, (one, name) in self.concepts.items():
            spec = one.entities[name] if one else CORE["entities"][name]
            attributes, relations = self.fields(concept)
            names = [name, *self.labels(concept), *self.aliases(concept)]
            rest = [spec.get("notes"), *attributes, *relations]
            for attr in attributes.values():
                meanings = attr.get("meanings")
                rest += [attr.get("notes"), *map(str, attr.get("enum", [])),
                         *(meanings.values() if isinstance(meanings, dict) else [])]
            scored.append((*self.score(terms, names, rest),
                           {**self.summary(concept), "notes": spec.get("notes")}))
        for one in self.ontologies:
            for name, spec in one.capabilities.items():
                scored.append((*self.score(terms, [name], [spec.get("notes")]),
                               {"capability": name, "ontology": one.namespace,
                                "write": spec["write"], "notes": spec.get("notes")}))
        hits = sorted((s for s in scored if s[0]), key=lambda s: -s[0])
        items = [{**item, "matched": matched} for _, matched, item in hits[:limit]]
        return self.answer({"status": "found" if hits else "none", "asked": words,
                            "total": len(hits), "items": items})

    @staticmethod
    def score(terms, names, rest):
        """(points, the texts that matched)."""
        points, matched = 0, []
        for term in terms:
            for text in dict.fromkeys(t for t in names if is_text(t)):
                k = key(text)
                # "待办状态" names 待办, though no text contains all of it.
                hit = 9 if k == term else 5 if term in k else 4 if len(k) > 1 and k in term else 0
                if hit:
                    points += hit
                    matched.append(text)
            for text in dict.fromkeys(t for t in rest if is_text(t)):
                if term in key(text):
                    points += 1
                    matched.append(text)
        return points, list(dict.fromkeys(matched))[:5]

    # --- overview --------------------------------------------------------

    def overview(self):
        def concepts(owner):
            return [self.summary(c) for c, (one, _) in self.concepts.items() if one is owner]
        return self.answer({
            "status": "found",
            "ontologies": [{
                "namespace": o.namespace, "owner": o.manifest["owner"],
                "core_version": o.manifest["core_version"], "data_scope": o.manifest["data_scope"],
                "notes": o.model_notes, "concepts": concepts(o),
                "core_concepts_used": sorted(n for n in o.mappings if n.startswith("core:")),
                "capabilities": sorted(o.capabilities),
            } for o in self.ontologies],
            "core": {"version": CORE["version"], "concepts": concepts(None)}})

    def answer(self, result):
        return {**result, "problems": self.problems} if self.problems else result
