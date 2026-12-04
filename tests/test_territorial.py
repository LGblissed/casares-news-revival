from copy import deepcopy
from datetime import datetime, timedelta, timezone
from html import escape
import json
from pathlib import Path
from unittest import TestCase, mock

from edition import SourceError, collector_policy, refresh_source
from scripts import territorial
from scripts.production import restore_collectors


DATA = Path(__file__).resolve().parents[1] / "data"
NOW = datetime(2026, 12, 4, 15, tzinfo=timezone.utc)
SOURCE = {
    "id": "editorial", "name": "Editorial", "url": "https://example.test/",
    "feed": "https://example.test/feed/", "trailingSlash": True, "localScope": "mixed",
    "localCategories": ["Educación"], "educationAudience": True, "robotsMinutes": 360,
    "detailBudget": 2, "recentDays": 28,
}


def feed(*entries):
    body = "".join(
        f'<item><title>{escape(title)}</title><link>{url}</link><pubDate>2026-12-03T{14 - offset:02d}:00:00Z</pubDate>'
        f'<description>{escape(lead)}</description></item>' for offset, (url, title, lead) in enumerate(entries)
    )
    return f"<rss><channel>{body}</channel></rss>".encode()


class TerritorialTests(TestCase):
    def test_facilities_need_specific_evidence_and_respect_homonyms(self):
        examples = (
            ("Apertura de temporada del balneario en San Esteban", "", "include"),
            ("El balneario de San Esteban abre la temporada", "La actividad es en Punilla, provincia de Córdoba.", "exclude"),
            ("Fiesta en San Esteban", "", "uncertain"),
            ("El Club Deportivo despidió el año en Depor 5", "Cierre de patín.", "include"),
            ("El Club Deportivo realizó el cierre anual de patín", "", "uncertain"),
            ("El Club Deportivo actuó en Depor 5", "La muestra tuvo lugar en Junín.", "exclude"),
            ("Acto oficial en la Escuela Técnica N° 1", "", "uncertain"),
            ("Acto oficial en la Escuela Técnica N° 1", "La sede fue en Junín.", "exclude"),
            ("La final del fútbol local se disputará en la cancha de Agropecuario", "Final de la Liga Casarense.", "include"),
        )
        for title, lead, verdict in examples:
            with self.subTest(title=title, lead=lead):
                self.assertEqual(territorial.assess(SOURCE, title, [], lead)["verdict"], verdict)

    def test_verified_gazetteer_and_ambiguous_names(self):
        registry = json.loads((DATA / "territory.json").read_text(encoding="utf-8"))
        by_id = {entry["id"]: entry for entry in registry["entities"]}
        self.assertEqual(len(by_id), len(registry["entities"]))
        for entry in by_id.values():
            self.assertTrue(registry["references"][entry["source"]].startswith("https://"))
            self.assertIn("aliases", entry)
        for name in ("smith", "moctezuma", "hortensia", "cec-801"):
            self.assertNotEqual(by_id[name]["ambiguity"], "unambiguous")

    def test_relevance_and_geographic_role(self):
        section = {**SOURCE, "localScope": "section"}
        cases = [
            (SOURCE, "Cortes programados en Carlos Casares", ["Nacionales"], "", "include", "place"),
            (SOURCE, "Una escuela de Junín presentó sus talleres", ["Educación"], "", "exclude", "external"),
            (SOURCE, "Actividad en el Hospital Municipal Julio F. Ramos", [], "", "include", "local-interest"),
            (section, "Reconocimiento al músico de apellido Smith", [], "", "uncertain", None),
            (SOURCE, "Obras de iluminación en Smith", [], "", "include", "place"),
            (SOURCE, "En Hortensia instalaron luminarias", [], "", "include", "place"),
            (SOURCE, "El jurado se fijó en Smith para el premio", [], "", "uncertain", None),
            (SOURCE, "Obras de iluminación en Moctezuma, México", [], "", "exclude", "external"),
            (section, "Memoria del emperador Moctezuma en México", [], "", "exclude", "external"),
            (section, "Lanzaron un operativo deportivo en Pehuajó", [], "", "exclude", "external"),
            (section, "Nueva jornada en la localidad de Hortensia", [], "", "include", "place"),
            (SOURCE, "La localidad de Cadret celebró su aniversario", [], "", "include", "place"),
            (section, "Los atletas casarenses compitieron en Mar del Plata", [], "", "include", "participation"),
            (SOURCE, "Alumnos del CEC N.º 801 recibieron mochilas", [], "Participó Marcos Rosenzuaig.",
             "include", "local-interest"),
            (SOURCE, "Alumnos del CEC N.º 801 recibieron mochilas en Junín", ["Educación"], "", "exclude", "external"),
            (SOURCE, "Una delegación de Junín dio una charla en Carlos Casares", [], "", "include", "place"),
            (SOURCE, "Junín renovó el edificio escolar", ["Carlos Casares", "Educación"], "", "uncertain", None),
        ]
        for source, title, tags, lead, verdict, relation in cases:
            with self.subTest(title=title):
                decision = territorial.assess(source, title, tags, lead)
                self.assertEqual((decision["verdict"], decision["relationship"]), (verdict, relation))
                self.assertTrue(decision["reasons"])

    def test_higher_education_only_when_actionable_for_readers(self):
        positives = (
            "La UNNOBA abre inscripciones a carreras de grado en Junín",
            "En Pehuajó abren inscripciones a formación profesional superior",
            "Residencias universitarias en La Plata: requisitos y cupos",
            "Becas universitarias en Buenos Aires: cómo anotarse",
            "La Universidad Nacional de Córdoba amplía su oferta académica",
            "Universidad en Trenque Lauquen: modalidad de cursada a distancia",
            "La inscripción a carreras universitarias en Junín cierra mañana",
            "Cerró la primera etapa y abren nuevas inscripciones universitarias en Junín",
        )
        for title in positives:
            with self.subTest(title=title):
                decision = territorial.assess(SOURCE, title, [])
                self.assertEqual(decision["relationship"], "education-opportunity")
                self.assertTrue(any(value.startswith("educacion:") for value in decision["reasons"]))
                not_local_media = territorial.assess({**SOURCE, "educationAudience": False}, title, [])
                self.assertNotEqual(not_local_media["verdict"], "include")
        negatives = (
            "Una escuela primaria de Junín abre inscripciones",
            "La Universidad de La Plata entregó diplomas",
            "Abren inscripciones a un taller para niños y niñas en una universidad de Pehuajó",
            "Una residencia universitaria de Junín abre inscripciones solo para residentes de Junín",
            "La universidad de Junín entregó becas a los alumnos",
            "Cerraron las inscripciones universitarias de Junín",
            "La inscripción a carreras universitarias cerró ayer en Junín",
            "Venció ayer el plazo de inscripción a una tecnicatura superior en Pehuajó",
            "Las postulaciones a becas universitarias finalizaron en La Plata",
        )
        for title in negatives:
            with self.subTest(title=title):
                self.assertNotEqual(territorial.assess(SOURCE, title, ["Educación"])["verdict"], "include")

    def test_details_are_bounded_and_conditional_feed_reuses_resolved_cases(self):
        root = SOURCE["url"]
        admitted, external, deferred, prohibited = (root + path for path in
            ("uno/", "dos/", "tres/", "privado/"))
        payload = feed(
            (admitted, "Abren inscripciones para el ciclo 2027", ""),
            (external, "Nueva actividad deportiva", ""),
            (deferred, "Una nueva presentación", ""),
            (prohibited, "Reunión", ""),
        )
        calls = []
        pages = {
            admitted: b'<meta property="og:description" content="La UNNOBA ofrece carreras de grado privacymarker.">',
            external: b'<meta name="description" content="Fue en Junin privacymarker.">',
            deferred: b'<meta name="description" content="Se realizo en Carlos Casares privacymarker.">',
        }

        def request(url, **kwargs):
            calls.append(url)
            if url.endswith("robots.txt"):
                return 200, {}, b"User-agent: *\nDisallow: /privado/"
            if url == SOURCE["feed"]:
                if kwargs["headers"].get("If-None-Match") == '"v1"':
                    return 304, {}, b""
                return 200, {"ETag": '"v1"'}, payload
            return 200, {}, pages[url]

        first = refresh_source(SOURCE, {"articles": []}, NOW, request)
        self.assertEqual(first["detailRequests"], 2)
        self.assertEqual(len(first["articles"]), 1)
        self.assertEqual(first["articles"][0]["category"], "Educación")
        self.assertNotIn("privacymarker", json.dumps(first))
        self.assertEqual(first["observations"][external]["decision"]["verdict"], "exclude")
        self.assertNotIn("decision", first["articles"][0])
        stored = deepcopy(first)
        calls.clear()
        second = refresh_source(SOURCE, first, NOW + timedelta(minutes=30), request)
        self.assertEqual(calls, [SOURCE["feed"], deferred])
        self.assertEqual(second["detailRequests"], 1)
        self.assertEqual(len(second["articles"]), 2)
        self.assertEqual(first, stored)
        calls.clear()
        refresh_source(SOURCE, second, NOW + timedelta(hours=1), request)
        self.assertEqual(calls, [SOURCE["feed"]])

    def test_detail_retry_after_preserves_feed_polling(self):
        url = SOURCE["url"] + "detalle/"
        payload = feed((url, "Anuncio de una actividad", ""))
        calls = []
        retry_at = (NOW + timedelta(hours=2)).isoformat()

        def request(address, **kwargs):
            calls.append(address)
            if address.endswith("robots.txt"):
                return 404, {}, b""
            if address == SOURCE["feed"]:
                if kwargs["headers"].get("If-None-Match"):
                    return 304, {}, b""
                return 200, {"ETag": '"v1"'}, payload
            raise SourceError("detail temporarily throttled", retry_after=retry_at)

        first = refresh_source(SOURCE, {"articles": []}, NOW, request)
        self.assertEqual(first["detailRetryAfter"], retry_at)
        calls.clear()
        next_state = refresh_source(SOURCE, first, NOW + timedelta(minutes=30), request)
        self.assertEqual(calls, [SOURCE["feed"]])
        self.assertEqual(next_state["detailRequests"], 0)

    def test_revision_reexamines_excluded_and_accepted_records_even_on_304(self):
        source = {**SOURCE, "detailBudget": 0}
        original = SOURCE["url"] + "anterior/"
        rejected = SOURCE["url"] + "nuevo/"
        snapshot = feed((original, "Actividad en Carlos Casares", ""), (rejected, "Actividad en Junín", ""))
        headers = []

        def request(url, **kwargs):
            if url.endswith("robots.txt"):
                return 404, {}, b""
            headers.append(kwargs["headers"])
            return (200, {"ETag": '"old"'}, snapshot) if len(headers) == 1 else (304, {}, b"")

        first = refresh_source(source, {"articles": []}, NOW, request)
        self.assertEqual([item["url"] for item in first["articles"]], [original])
        self.assertEqual(first["observations"][rejected]["decision"]["verdict"], "exclude")
        unaffected = collector_policy({**source, "localScope": None})

        def revised(_source, title, _tags, _description="", **kwargs):
            if "Junín" in title:
                return territorial.evidence("include", "participation", ["test:corrected"])
            return territorial.evidence("exclude", "external", ["test:withdrawn"])

        with (
            mock.patch.object(territorial, "REVISION", "new-gazetteer"),
            mock.patch.object(territorial, "assess", side_effect=revised),
        ):
            self.assertEqual(collector_policy({**source, "localScope": None}), unaffected)
            updated = refresh_source(source, first, NOW + timedelta(minutes=30), request)
        self.assertNotIn("If-None-Match", headers[-1])
        self.assertTrue(updated["contextRechecked"])
        self.assertEqual([item["url"] for item in updated["articles"]], [rejected])
        self.assertEqual(updated["observations"][original]["decision"]["verdict"], "exclude")
        restored = restore_collectors([source], [source], {"articles": []}, {source["id"]: updated},
                                      {"articles": first["articles"]})
        self.assertEqual([item["url"] for item in restored[source["id"]]["articles"]], [rejected])
