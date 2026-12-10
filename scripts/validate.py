#!/usr/bin/env python3
"""Check that the schemas, ontologies and examples are valid and consistent.

The XML DTD is the reference: the other formats are compared against it.
Run from any directory with: python scripts/validate.py
"""
import json
import os
import re
import sys

import jsonschema
import rdflib
from lxml import etree
from rdflib.compare import isomorphic

VERSION = "1.5"
WN = "https://globalwordnet.github.io/schemas/wn#"

DTD = f"WN-LMF-{VERSION}.dtd"
RELAXED_DTD = f"WN-LMF-relaxed-{VERSION}.dtd"
SCHEMA = f"wn-json-schema-{VERSION}.json"
CONTEXT = f"wn-json-context-{VERSION}.json"
ONTOLOGY = f"wn-lemon-{VERSION}.ttl"
SIMPLE = f"wn-simple-{VERSION}.ttl"
# Generated RDF/XML files and the Turtle each is generated from
GENERATED = {
    "wn.rdf": ONTOLOGY,
    f"wn-lemon-{VERSION}.rdf": ONTOLOGY,
    "wn-simple.rdf": SIMPLE,
}

errors = []


def check(condition, message):
    if not condition:
        errors.append(message)


def load_json(path):
    def no_duplicates(pairs):
        keys = [k for k, _ in pairs]
        duplicates = sorted({k for k in keys if keys.count(k) > 1})
        check(not duplicates, f"{path}: duplicate keys {duplicates}")
        return dict(pairs)

    with open(path, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=no_duplicates)


def load_graph(path, format="turtle"):
    return rdflib.Graph().parse(path, format=format)


def wn_uris(graph):
    return {str(term) for triple in graph for term in triple
            if "globalwordnet.github.io/schemas/wn#" in str(term)}


def check_xml():
    document = etree.parse("example.xml")
    for path in (DTD, RELAXED_DTD):
        dtd = etree.DTD(path)
        check(dtd.validate(document),
              f"example.xml is not valid against {path}:\n{dtd.error_log}")


def check_json(schema, context, ontology):
    jsonschema.Draft7Validator.check_schema(schema)
    example = load_json("example.json")
    for error in jsonschema.Draft7Validator(schema).iter_errors(example):
        path = "/".join(map(str, error.absolute_path))
        errors.append(f"example.json: {path}: {error.message[:300]}")

    # Expand with the local context rather than the published one
    example["@context"] = context
    graph = rdflib.Graph().parse(data=json.dumps(example), format="json-ld",
                                 base="http://example.org/")
    check_defined("example.json", wn_uris(graph), ontology)


def check_defined(source, uris, ontology):
    defined = {str(s) for s in ontology.subjects()}
    undefined = sorted(uris - defined)
    check(not undefined,
          f"{source}: terms not defined in {ONTOLOGY}: {undefined}")


def check_context(context, ontology):
    uris = set()
    for value in context.values():
        if isinstance(value, dict):
            value = value.get("@id") or value.get("@reverse")
        if isinstance(value, str) and value.startswith("wn:"):
            uris.add(context["wn"] + value[len("wn:"):])
    check_defined(CONTEXT, uris, ontology)


def relation_enums(node, parent=None):
    """Find the relType enums of the JSON schema, with whether each is on a sense"""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "relType" and "enum" in value:
                yield parent == "sense", set(value["enum"])
            else:
                is_name = key not in ("properties", "items", "relations")
                yield from relation_enums(value, key if is_name else parent)
    elif isinstance(node, list):
        for value in node:
            yield from relation_enums(value, parent)


def check_relations(schema, context, ontology):
    with open(DTD, encoding="utf-8") as f:
        dtd = f.read()
    enums = list(relation_enums(schema))
    check(len(enums) == 4, f"{SCHEMA}: expected 4 relType enums, found {len(enums)}")
    for element, rdf_class, on_sense in (
            ("SynsetRelation", "SynsetRelType", False),
            ("SenseRelation", "SenseRelType", True)):
        match = re.search(
            rf"<!ATTLIST {element}\s.*?relType \(([^)]*)\)", dtd, re.S)
        expected = set(match[1].split("|"))

        def compare(source, actual):
            check(actual == expected,
                  f"{source}: {element} types differ from {DTD}: "
                  f"missing {sorted(expected - actual)}, "
                  f"extra {sorted(actual - expected)}")

        for sense, values in enums:
            if sense == on_sense:
                compare(SCHEMA, values)
        compare(ONTOLOGY, {
            str(s)[len(WN):] for s in
            ontology.subjects(rdflib.RDF.type, rdflib.URIRef(WN + rdf_class))})
        missing = sorted(expected - set(context))
        check(not missing, f"{CONTEXT}: missing {element} types {missing}")


def check_rdf(ontology):
    check_defined("example.ttl", wn_uris(load_graph("example.ttl")), ontology)
    for generated, source in GENERATED.items():
        check(isomorphic(load_graph(generated, "xml"), load_graph(source)),
              f"{generated} is out of date, regenerate it from {source} "
              "(see README.md)")


def main():
    os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    schema = load_json(SCHEMA)
    context = load_json(CONTEXT)["@context"]
    ontology = load_graph(ONTOLOGY)

    check_xml()
    check_json(schema, context, ontology)
    check_context(context, ontology)
    check_relations(schema, context, ontology)
    check_rdf(ontology)

    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    if errors:
        sys.exit(1)
    print("All checks passed")


if __name__ == "__main__":
    main()
