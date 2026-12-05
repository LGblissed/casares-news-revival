const NS = {
  schema: "https://schema.org/",
  rdf: "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
  xsd: "http://www.w3.org/2001/XMLSchema#",
  prov: "http://www.w3.org/ns/prov#",
};

export const formats = {
  jsonld: { mime: "application/ld+json", extension: "jsonld" },
  rdf: { mime: "application/rdf+xml", extension: "rdf" },
  ttl: { mime: "text/turtle", extension: "ttl" },
  nt: { mime: "application/n-triples", extension: "nt" },
  n3: { mime: "text/n3", extension: "n3" },
};

const iri = value => ({ "@id": value });
const literal = (value, type) => type ? { "@value": value, "@type": type } : { "@value": value };
const expand = name => name.replace(/^(schema|rdf|xsd|prov):/u, (_, prefix) => NS[prefix]);

function graph(articles, sources) {
  const publishers = new Map();
  const records = articles.flatMap(article => {
    const source = sources.get(article.source);
    const publisherUrl = source.publisherUrl ?? source.url;
    publishers.set(publisherUrl, {
      id: publisherUrl,
      fields: [
        ["rdf:type", iri(article.kind === "notice" ? "schema:GovernmentOrganization" : "schema:NewsMediaOrganization")],
        ["schema:name", literal(source.name)],
        ["schema:url", iri(publisherUrl)],
      ],
    });
    return [
      {
        id: article.url,
        fields: [
          ["rdf:type", iri(article.kind === "notice" ? "schema:Article" : "schema:NewsArticle")],
          ["schema:headline", literal(article.title)],
          ["schema:url", iri(article.url)],
          ["schema:datePublished", literal(article.published, article.published.length === 10 ? "xsd:date" : "xsd:dateTime")],
          ["schema:publisher", iri(publisherUrl)],
        ],
      },
      {
        id: `_:entry${article.id}`,
        fields: [
          ["rdf:type", iri("schema:CreativeWork")],
          ["schema:identifier", literal(article.id)],
          ["schema:mainEntity", iri(article.url)],
          ["schema:keywords", literal(article.category)],
          ["prov:wasDerivedFrom", iri(article.via)],
        ],
      },
    ];
  });
  return [...records, ...publishers.values()];
}

function jsonLd(nodes) {
  return JSON.stringify({
    "@context": NS,
    "@graph": nodes.map(({ id, fields }) => ({
      "@id": id,
      ...Object.fromEntries(fields.map(([property, value]) => property === "rdf:type"
        ? ["@type", value["@id"]] : [property, value])),
    })),
  }, null, 2) + "\n";
}

function xmlText(value) {
  return value.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;").replaceAll("'", "&apos;").replaceAll("\r", "&#13;");
}

function rdfXml(nodes) {
  const namespaces = Object.entries(NS).map(([key, uri]) => `xmlns:${key}="${uri}"`).join(" ");
  const descriptions = nodes.map(({ id, fields }) => {
    const properties = fields.map(([property, value]) => {
      if (value["@id"]) return `    <${property} rdf:resource="${xmlText(expand(value["@id"]))}" />`;
      const type = value["@type"] ? ` rdf:datatype="${expand(value["@type"])}"` : "";
      return `    <${property}${type}>${xmlText(value["@value"])}</${property}>`;
    });
    const subject = id.startsWith("_:") ? `rdf:nodeID="${id.slice(2)}"` : `rdf:about="${xmlText(id)}"`;
    return [`  <rdf:Description ${subject}>`, ...properties, "  </rdf:Description>"].join("\n");
  });
  return ['<?xml version="1.0" encoding="UTF-8"?>', `<rdf:RDF ${namespaces}>`,
    ...descriptions, "</rdf:RDF>", ""].join("\n");
}

function statementLines(nodes) {
  return nodes.flatMap(({ id, fields }) => fields.map(([predicate, value]) => {
    const subject = id.startsWith("_:") ? id : `<${id}>`;
    const object = value["@id"] ? `<${expand(value["@id"])}>` :
      JSON.stringify(value["@value"]) + (value["@type"] ? `^^<${expand(value["@type"])}>` : "");
    return `${subject} <${expand(predicate)}> ${object} .\n`;
  })).join("");
}

export function serialize(format, articles, sources) {
  if (!Object.hasOwn(formats, format)) throw new RangeError("Unknown RDF format");
  const nodes = graph(articles, sources);
  if (format === "jsonld") return jsonLd(nodes);
  if (format === "rdf") return rdfXml(nodes);
  // N-Triples statements are also valid in Turtle and Notation3.
  return statementLines(nodes);
}
