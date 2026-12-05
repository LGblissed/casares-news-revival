"""Verify browser exports with an independent RDF parser (development only)."""

import json
import os
from pathlib import Path
import subprocess
import unittest

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import RDF, XSD

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = Namespace("https://schema.org/")
PROV = Namespace("http://www.w3.org/ns/prov#")

EXPORT_FIXTURE = """
import { readFileSync } from "node:fs";
import { verifyEdition } from "./site/assets/model.mjs";
import { formats, serialize } from "./site/assets/semantic.mjs";
const edition = JSON.parse(readFileSync("dist/news.json", "utf8"));
const sources = verifyEdition(edition);
const [first, second] = edition.articles;
const articles = [
  { ...first, title: 'Árboles & "Casares" <evento>', published: "2026-12-02",
    via: new URL("feed/", sources.get(first.source).url).href },
  { ...second, published: "2026-12-03T00:15:00Z" },
];
console.log(JSON.stringify({
  articles, sources: edition.sources, files: Object.fromEntries(
    Object.keys(formats).map(format => [format, serialize(format, articles, sources)])
  ),
}));
"""


class RdfRoundTrip(unittest.TestCase):
    def check_graphs(self, payload):
        sources = {source["id"]: source for source in payload["sources"]}
        expected = Graph()
        for item in payload["articles"]:
            source = sources[item["source"]]
            article, publisher = URIRef(item["url"]), URIRef(source.get("publisherUrl", source["url"]))
            record = BNode()
            date_type = XSD.date if len(item["published"]) == 10 else XSD.dateTime
            triples = [
                (article, RDF.type, SCHEMA.Article if item.get("kind") == "notice" else SCHEMA.NewsArticle),
                (article, SCHEMA.headline, Literal(item["title"])),
                (article, SCHEMA.url, article),
                (article, SCHEMA.datePublished, Literal(item["published"], datatype=date_type)),
                (article, SCHEMA.publisher, publisher),
                (record, RDF.type, SCHEMA.CreativeWork),
                (record, SCHEMA.identifier, Literal(item["id"])),
                (record, SCHEMA.mainEntity, article),
                (record, SCHEMA.keywords, Literal(item["category"])),
                (record, PROV.wasDerivedFrom, URIRef(item["via"])),
                (publisher, RDF.type, SCHEMA.GovernmentOrganization if item.get("kind") == "notice"
                 else SCHEMA.NewsMediaOrganization),
                (publisher, SCHEMA.name, Literal(source["name"])),
                (publisher, SCHEMA.url, publisher),
            ]
            for triple in triples:
                expected.add(triple)

        for name, syntax in (("jsonld", "json-ld"), ("rdf", "xml"), ("ttl", "turtle"),
                             ("nt", "nt"), ("n3", "n3")):
            with self.subTest(format=name):
                parsed = Graph().parse(data=payload["files"][name], format=syntax)
                self.assertTrue(isomorphic(parsed, expected))

    def test_exports_parse_to_the_same_typed_graph(self):
        output = subprocess.check_output(
            ["node", "--input-type=module", "-e", EXPORT_FIXTURE], cwd=ROOT, encoding="utf-8"
        )
        self.check_graphs(json.loads(output))

    @unittest.skipUnless(os.environ.get("CASARES_DOWNLOADS"), "Chromium download folder not supplied")
    def test_chromium_downloads_match_the_edition(self):
        folder = Path(os.environ["CASARES_DOWNLOADS"])
        payload = json.loads((ROOT / "dist" / "news.json").read_text(encoding="utf-8"))
        payload["files"] = {
            fmt: (folder / f"casares-news.{fmt}").read_text(encoding="utf-8")
            for fmt in ("jsonld", "rdf", "ttl", "nt", "n3")
        }
        self.check_graphs(payload)


if __name__ == "__main__":
    unittest.main()
