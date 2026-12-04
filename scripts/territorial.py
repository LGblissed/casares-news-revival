"""Deterministic evidence for district membership and educational usefulness."""

import hashlib
import json
from pathlib import Path
import re
import unicodedata


_DATA = Path(__file__).resolve().parents[1] / "data/territory.json"
_TERRITORY = json.loads(_DATA.read_text(encoding="utf-8"))
REVISION = hashlib.sha256(_DATA.read_bytes() + Path(__file__).read_bytes()).hexdigest()[:16]


def tokens(value):
    decomposed = unicodedata.normalize("NFKD", (value or "").casefold())
    return " ".join(re.findall(r"[a-z0-9]+", decomposed.encode("ascii", "ignore").decode()))


def pattern(terms):
    return re.compile(r"\b(?:" + "|".join(re.escape(tokens(term)) for term in terms) + r")\b")


_ENTITIES = [(item, pattern([item["name"], *item["aliases"]])) for item in _TERRITORY["entities"]]
_FACILITY_CONTEXT = {item["id"]: [pattern([term]) for term in item.get("requires", [])]
                     for item, _ in _ENTITIES if item["type"] == "local-facility"}
_AT = re.compile(r"\b(?:en|desde|hacia|de|al|del|partido de|ciudad de|localidad de|paraje de) (?:la |el )?$")
_EVENT_AT = re.compile(r"\ben (?:el partido de |la ciudad de |la localidad de )?$")
_OUTSIDE = re.compile(
    r"\b(?:en|desde|hacia|viajo a|viajaron a|sede en|ciudad de|localidad de|"
    r"escuela de|municipalidad de|intendente de|partido de|universidad de) (?:la ciudad de )?(?:la |el )?$"
)
_QUALIFIED = re.compile(r"\b(?:localidad|paraje|delegacion municipal|delegacion|estacion) (?:de )?$")
_PERSON = re.compile(r"\b(?:gobernador|senador|diputado|apellido|general|extranjero)\s+$")
_CIVIC_PLACE = pattern(("obra pública", "obras públicas", "iluminación", "alumbrado", "luminarias", "pavimentación", "asfaltado",
                        "servicios públicos", "red de agua", "caminos rurales", "escuela rural", "centro de salud"))
_OFFICIAL_NOTICE = pattern(("registro de oposición", "licitación", "obras municipales", "operativo",
                            "corte programado", "ordenanza", "decreto", "obra en calle"))
_NON_NEWS = {"publicidad", "contenido patrocinado", "espacio publicitario", "horoscopo", "opinion", "editorial"}
_BROAD_TAGS = {"nacionales", "nacional", "internacionales", "internacional", "turismo provincia de buenos aires"}
_HIGHER = pattern((
    "universidad", "universidades", "universitaria", "universitarias", "universitario", "universitarios",
    "educación superior", "nivel superior", "instituto superior", "institutos superiores", "terciaria",
    "terciarias", "terciario", "terciarios", "tecnicatura superior", "formación profesional superior",
    "carrera de grado", "carreras de grado", "pregrado", "posgrado", "licenciatura", "licenciaturas",
    "profesorado", "profesorados", "UNNOBA", "UNQ", "UNLP", "UTN", "UBA", "CBC",
))
_OPPORTUNITIES = {
    "inscripción": pattern(("inscripción", "inscripciones", "preinscripción", "preinscripciones",
                             "requisitos de ingreso", "examen de ingreso", "cómo ingresar", "cómo inscribirse",
                             "admisión", "convocatoria de ingreso", "ingreso a las carreras")),
    "oferta": pattern(("oferta académica", "nueva carrera", "nuevas carreras", "carreras disponibles",
                       "amplía su oferta", "carreras a distancia", "modalidad de cursada", "modalidad virtual",
                       "modalidad híbrida", "cursada a distancia")),
    "beca": pattern(("beca", "becas", "ayuda estudiantil", "ayudas estudiantiles")),
    "residencia": pattern(("residencia estudiantil", "residencias estudiantiles", "residencia universitaria",
                           "residencias universitarias", "alojamiento estudiantil")),
}
_ACADEMIC_ACTION = pattern(("abre", "abren", "abierta", "abiertas", "convocatoria", "cupos", "postulación",
                             "postulaciones", "ingreso", "requisitos", "inscripción", "inscripciones",
                             "solicitar", "admisión", "plazo", "cómo acceder", "renovación", "renovar",
                             "plazas disponibles", "costos", "documentación", "cómo anotarse", "cómo postularse"))
_SCHOOL = pattern(("escuela primaria", "escuelas primarias", "escuela secundaria", "escuelas secundarias",
                   "educación inicial", "jardín de infantes", "nivel primario", "nivel secundario",
                   "para niños y niñas", "para niños", "para niñas"))
_STUDY_LEVEL = pattern(("tecnicatura superior", "formación profesional superior", "carrera de grado",
                        "carreras de grado", "terciaria", "educación superior", "curso de ingreso"))
_CLOSED = pattern(("cerraron las inscripciones", "venció la inscripción", "inscripciones cerradas",
                   "finalizó la inscripción", "venció el plazo", "se entregaron las becas",
                   "entregaron las becas", "entregaron becas", "entrega de becas"))
_ADMISSION_SUBJECT = r"(?:inscripcion(?:es)?|preinscripcion(?:es)?|postulacion(?:es)?|convocatoria(?:s)?|plazo)"
_PAST_END = r"(?:cerro|cerraron|vencio|vencieron|finalizo|finalizaron|termino|terminaron|concluyo|concluyeron)"
_SAME_CLAUSE = r"(?:(?!y\b|pero\b|aunque\b|mientras\b)[a-z0-9]+ ){0,10}"
_ADMISSION_ENDED = re.compile(
    rf"\b(?:{_ADMISSION_SUBJECT} {_SAME_CLAUSE}{_PAST_END}|{_PAST_END} {_SAME_CLAUSE}{_ADMISSION_SUBJECT})\b"
)
_RESTRICTED = re.compile(
    r"\b(?:solo|solamente|exclusiv\w+|unicamente) (?:para |a )?"
    r"(?:vecin\w+|residentes|alumn\w+|estudiantes) (?:de|del|con domicilio en)\b"
)
_SOURCE_CONTEXT = {"mixed", "section", "municipal"}


def applies(source):
    return source.get("localScope") in _SOURCE_CONTEXT or bool(source.get("localKeywords"))


def evidence(verdict, relationship, reasons):
    return {"verdict": verdict, "relationship": relationship, "reasons": sorted(set(reasons))}


def academic_opportunity(source, title, lead):
    text = title + " " + lead
    if (not source.get("educationAudience") or _CLOSED.search(title)
            or _ADMISSION_ENDED.search(title) or _RESTRICTED.search(text)):
        return None
    if not _HIGHER.search(text) or (_SCHOOL.search(title) and not _STUDY_LEVEL.search(title)):
        return None
    for name, expression in _OPPORTUNITIES.items():
        if expression.search(title) and (name in {"inscripción", "oferta"} or _ACADEMIC_ACTION.search(text)):
            return name
        if expression.search(lead) and _HIGHER.search(title) and _ACADEMIC_ACTION.search(lead):
            return name
    return None


def assess(source, headline, tags, description="", *, local_dateline=False):
    """Return independent territorial and public-utility evidence for one observation."""
    if not applies(source):
        return evidence("include", "configured", ["scope:configured"])
    title, lead = tokens(headline), tokens(description)
    labels = {tokens(tag) for tag in tags}
    reasons = []
    if labels & _NON_NEWS:
        return evidence("exclude", None, ["scope:non-news"])
    if labels & _BROAD_TAGS:
        reasons.append("context:broad-tag")
    local_categories = {tokens(tag) for tag in source.get("localCategories", [])}
    local_channel = source.get("localScope") in {"section", "municipal"}
    district_publisher = source.get("localScope") in _SOURCE_CONTEXT
    if local_channel:
        reasons.append("context:local-channel")
    if labels & local_categories:
        reasons.append("context:publisher-category")
    local_places, participants, external, ambiguous = set(), set(), set(), set()
    nearby_facilities = set()
    events_here = set()
    for entity, expression in _ENTITIES:
        key, kind = entity["id"], entity["type"]
        for text, field in ((title, "headline"), (lead, "lead")):
            for match in expression.finditer(text):
                before = text[max(0, match.start() - 55):match.start()]
                found = f"{field}:{key}"
                if kind == "external-context" or (kind == "external-locality" and (
                        _OUTSIDE.search(before) or (field == "headline" and not before and key != "lincoln"))):
                    external.add(found)
                elif kind.startswith("external"):
                    continue
                elif kind == "local-facility":
                    if district_publisher and all(rule.search(title + " " + lead) for rule in _FACILITY_CONTEXT[key]):
                        nearby_facilities.add(found)
                    else:
                        ambiguous.add(found)
                elif kind == "district":
                    local_places.add(found)
                elif key == "ciudad" and not _PERSON.search(before):
                    if _AT.search(before) or match.group().startswith("ciudad de ") or field == "headline":
                        local_places.add(found)
                        if _EVENT_AT.search(before):
                            events_here.add(found)
                    else:
                        participants.add(found)
                elif kind in {"locality", "hamlet"}:
                    vicinity = text[max(0, match.start() - 80):match.end() + 80]
                    qualified = (_QUALIFIED.search(before) or match.group().startswith(("estacion ", "delegacion "))
                                 or (_EVENT_AT.search(before) and _CIVIC_PLACE.search(vicinity)))
                    if entity["ambiguity"] == "unambiguous" or (district_publisher and qualified):
                        local_places.add(found)
                    else:
                        ambiguous.add(found)
                elif entity["ambiguity"] != "unambiguous":
                    ambiguous.add(found)
                else:
                    participants.add(found)
    for label in labels:
        if label in {"carlos casares", "partido de carlos casares"}:
            reasons.append("context:district-tag")
        if label in {tokens(term) for term in source.get("localKeywords", [])}:
            reasons.append("context:configured-tag")
    if external:
        reasons.extend(f"outside:{found}" for found in external)
    if ambiguous:
        reasons.extend(f"ambiguous:{found}" for found in ambiguous)
    if local_places:
        reasons.extend(f"territory:{found}" for found in local_places)
    if local_dateline:
        reasons.append("context:local-article-dateline")
    if participants:
        reasons.extend(f"entity:{found}" for found in participants)
    reasons.extend(f"venue:{found}" for found in nearby_facilities)
    opportunity = academic_opportunity(source, title, lead)
    if opportunity:
        reasons.append(f"educacion:{opportunity}")

    # On conflicting location signals, a named district institution or
    # delegation can establish participation away from home. A publisher's
    # category or a qualified but shared toponym cannot do so by itself.
    if external:
        if events_here:
            return evidence("include", "place", reasons)
        if participants or any(found.endswith((":partido", ":ciudad")) for found in local_places):
            return evidence("include", "participation", reasons)
        if opportunity:
            return evidence("include", "education-opportunity", reasons)
        if local_dateline or "context:district-tag" in reasons:
            return evidence("uncertain", None, [*reasons, "territory:conflicting-metadata"])
        return evidence("exclude", "external", reasons)
    if local_places or local_dateline or nearby_facilities:
        return evidence("include", "place", reasons)
    if participants:
        return evidence("include", "local-interest", reasons)
    if opportunity:
        return evidence("include", "education-opportunity", reasons)
    if source.get("localScope") == "municipal" and _OFFICIAL_NOTICE.search(title):
        return evidence("include", "affected", [*reasons, "issuer:municipal-notice"])
    return evidence("uncertain", None, [*reasons, "territory:insufficient"])
