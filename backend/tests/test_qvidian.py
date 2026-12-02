"""Qvidian : SOAP (sans réseau), agrégation récence × fréquence, carte des erreurs, écritures protégées, cache du compléteur.

Toutes les données sont fictives (bibliothèque de démonstration, fonds imaginaires, ISIN QZ…).
"""
from __future__ import annotations

from datetime import date

import pytest

from merlin.qvidian import soap
from merlin.qvidian.ai import build_prompts, parse_reply
from merlin.qvidian.audit import audit
from merlin.qvidian.bulk import Journal, WriteGuard, apply, make_plan, undo_plan
from merlin.qvidian.client import QvidianClient, QvidianError
from merlin.qvidian.demo import DemoQvidian
from merlin.qvidian.snapshot import Snapshot, sync
from merlin.qvidian.suggest import question_similarity, suggest
from merlin.qvidian.transport import SoapReply
from merlin.rfi.aggregate import Vote, aggregate, recency, similarity

TODAY = date(2026, 10, 15)
NS = "http://qvidian.com/webservices/"


def envelope(body: str) -> bytes:
    return (f'<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" '
            f'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><soap:Body>{body}</soap:Body></soap:Envelope>').encode()


class FakeTransport:
    """Répond comme Qvidian.asmx / QvidianAuthentication.asmx, et garde chaque requête envoyée."""

    def __init__(self, expire_once: bool = False):
        self.sent: list[tuple[str, str, str]] = []
        self.expire_once = expire_once

    def post(self, url: str, body: bytes, action: str) -> SoapReply:
        op = action.rsplit("/", 1)[-1]
        xml = body.decode()
        self.sent.append((url, op, xml))
        if op in {"Connect", "ConnectByAPIKey", "ConnectByAuthToken"}:
            token = "TOKEN-2" if op == "ConnectByAuthToken" else "TOKEN-1"
            return SoapReply(200, envelope(f'<{op}Response xmlns="{NS}"><{op}Result><AuthToken>{token}</AuthToken><AuthUserName>demo.user</AuthUserName>'
                                           f'<QvidianURL>https://qpa.example.invalid/Qvidian.WS/Qvidian.asmx</QvidianURL></{op}Result></{op}Response>'))
        if self.expire_once and "TOKEN-1" in xml:
            self.expire_once = False
            return SoapReply(500, envelope('<soap:Fault><faultcode>soap:Server</faultcode><faultstring>x</faultstring><detail>'
                                           '<Error xmlns="http://qvidian.com/webservices"><Number>12</Number><Message>Invalid authentication token</Message>'
                                           '<Source>Qvidian</Source><Type>QvidianException</Type></Error></detail></soap:Fault>'))
        if op == "libraryFolderGetTop":
            return SoapReply(200, envelope(f'<{op}Response xmlns="{NS}"><{op}Result><LibraryFolderID>1</LibraryFolderID><LibraryParentFolderID>0</LibraryParentFolderID>'
                                           f'<Title>Bibliothèque</Title><ChildFolderCount>0</ChildFolderCount><ContentCount>1</ContentCount></{op}Result></{op}Response>'))
        if op == "librarySearchRequestInit":
            return SoapReply(200, envelope(f'<{op}Response xmlns="{NS}"><{op}Result><searchRequestUniqueID>0</searchRequestUniqueID><searchResultsCacheID>-1</searchResultsCacheID>'
                                           '<searchSettingsID>-1</searchSettingsID><searchSettingsRevision>0</searchSettingsRevision><systemSearchType>NotSet</systemSearchType>'
                                           '<resetResultsCache>false</resetResultsCache><updateSortOrder>false</updateSortOrder><resultsAsList>true</resultsAsList>'
                                           '<searchCriteria><maxResults>0</maxResults><pageSize>10</pageSize><pageIndex>0</pageIndex><offset>0</offset><sortDesc>false</sortDesc>'
                                           '<loadData>true</loadData><loadRequiredData>false</loadRequiredData><requiredPageSize>0</requiredPageSize><compressData>false</compressData>'
                                           f'<compressRequiredData>false</compressRequiredData></searchCriteria></{op}Result></{op}Response>'))
        if op == "librarySearch":
            return SoapReply(200, envelope(f'<{op}Response xmlns="{NS}"><{op}Result><totalCount>1</totalCount><contentDataCompressed>false</contentDataCompressed>'
                                           '<contentDataList><Content><ContentID>42</ContentID><Revision>3</Revision><Title>Politique de vote ?</Title>'
                                           '<ContentText>&lt;p&gt;Nous votons.&lt;/p&gt;</ContentText><Enabled>true</Enabled><TimesUsedCount>7</TimesUsedCount>'
                                           '<DateLastUsed>2026-09-01T10:00:00</DateLastUsed><DateToExpire xsi:nil="true" /></Content></contentDataList>'
                                           f'</{op}Result></{op}Response>'))
        if op == "libraryContentDetailsUpdate":
            return SoapReply(200, envelope(f'<{op}Response xmlns="{NS}"><{op}Result /></{op}Response>'))
        return SoapReply(500, envelope('<soap:Fault><faultcode>soap:Client</faultcode><faultstring>Unknown operation</faultstring></soap:Fault>'))


# ------------------------------------------------------------------ SOAP
def test_envelope_header_and_content_updates_flags():
    xml = soap.envelope("libraryContentDetailsUpdate", {"contentIDs": soap.Items("int", [1, 2]),
                                                         "contentChanges": soap.content_updates({"Enabled": False})},
                        {"AuthenticationToken": "T"}).decode()
    assert '<QvidianCredentialHeader xmlns="http://qvidian.com/webservices/"><AuthenticationToken>T</AuthenticationToken>' in xml
    assert "<contentIDs><int>1</int><int>2</int></contentIDs>" in xml
    assert "<Enabled>false</Enabled><EnabledUpdated>true</EnabledUpdated>" in xml
    assert "<TitleUpdated>false</TitleUpdated>" in xml and "<Title>" not in xml  # seul le champ demandé est modifié
    assert xml.index("<AlertEnabled>") < xml.index("<Enabled>") < xml.index("<TitleUpdated>")  # ordre du WSDL


def test_fault_becomes_plain_error():
    with pytest.raises(soap.SoapFault) as err:
        soap.parse(envelope('<soap:Fault><faultcode>soap:Server</faultcode><faultstring>boom</faultstring><detail><Error xmlns="http://qvidian.com/webservices">'
                            '<Number>7</Number><Message>Access denied</Message><Source>S</Source><Type>QvidianException</Type></Error></detail></soap:Fault>'),
                   "librarySearch")
    assert err.value.message == "Access denied" and err.value.number == "7"
    assert QvidianClient._fault(err.value).code == "permission"


# ------------------------------------------------------------------ client
def test_client_connects_then_uses_binding_url_and_token():
    t = FakeTransport()
    c = QvidianClient("https://login.example.invalid/QvidianAuthentication.asmx", transport=t)
    c.connect("demo.user", "secret")
    assert c.binding.qvidian_url.endswith("/Qvidian.asmx")
    top = c.top_folder()
    assert top == {"id": 1, "parent_id": 0, "title": "Bibliothèque", "children": 0, "contents": 1, "enabled": True}
    url, op, xml = t.sent[-1]
    assert url.endswith("/Qvidian.asmx") and op == "libraryFolderGetTop" and "<AuthenticationToken>TOKEN-1</AuthenticationToken>" in xml
    assert "secret" in t.sent[0][2] and all("secret" not in x for _, _, x in t.sent[1:])  # mot de passe envoyé une seule fois


def test_search_reuses_server_initialised_request():
    t = FakeTransport()
    c = QvidianClient("https://login.example.invalid/QvidianAuthentication.asmx", transport=t)
    c.connect("demo.user", "secret")
    total, items = c.search("politique de vote", size=25)
    sent = next(x for _, op, x in t.sent if op == "librarySearch")
    assert "<librarySearchRequest>" in sent and "<terms>politique de vote</terms>" in sent
    assert "<pageSize>25</pageSize>" in sent and "<string>ContentText</string>" in sent and "<eSearchFoundIns>Title</eSearchFoundIns>" in sent
    assert sent.index("<searchTermsCriteria>") < sent.index("<searchCriteria>")  # ordre du WSDL respecté à l'insertion
    assert total == 1 and items[0]["id"] == 42 and items[0]["text"] == "Nous votons." and items[0]["times_used"] == 7
    assert items[0]["last_used"] == "2026-09-01" and items[0]["expires"] is None


def test_expired_token_reconnects_once():
    t = FakeTransport(expire_once=True)
    c = QvidianClient("https://login.example.invalid/QvidianAuthentication.asmx", transport=t)
    c.connect("demo.user", "secret")
    assert c.top_folder()["id"] == 1
    assert [op for _, op, _ in t.sent] == ["Connect", "libraryFolderGetTop", "ConnectByAuthToken", "libraryFolderGetTop"]
    assert c.binding.token == "TOKEN-2"


# ------------------------------------------------------------------ agrégation
def test_recent_choice_beats_old_popular_one_and_latest_version_wins():
    votes = [Vote("Ancienne rédaction de la politique de vote, publiée chaque année avec un rapport.", "qvidian", uses=30, when=date(2022, 4, 1)),
             Vote("Nouvelle rédaction : nous votons à toutes les assemblées, politique revue chaque année.", "qvidian", uses=8, when=date(2026, 9, 25))]
    best = aggregate(votes, today=TODAY)
    assert best[0].value.startswith("Nouvelle") and best[0].share > 0.8
    assert recency(date(2025, 10, 15), TODAY) == pytest.approx(0.5, abs=0.01)  # demi-vie d'un an


def test_versions_of_a_text_are_grouped():
    a = "Société de Gestion Imaginaire est une société de gestion indépendante fondée en 1998, agréée par l'AMF."
    b = "Société de Gestion Imaginaire est une société de gestion indépendante créée en 1998 et agréée par l'AMF."
    assert similarity(a, b) >= 0.5
    choices = aggregate([Vote(a, "qvidian", when=date(2026, 9, 1)), Vote(b, "precedent", when=date(2024, 1, 1))], today=TODAY)
    assert len(choices) == 1 and choices[0].versions == 2 and choices[0].value == a  # la plus récente
    assert aggregate([Vote("Oui", "fabric"), Vote("Non", "precedent", when=TODAY)], today=TODAY)[0].value == "Oui"  # réponses courtes : exactes


@pytest.fixture(scope="module")
def demo_snapshot(tmp_path_factory):
    snap = Snapshot(tmp_path_factory.mktemp("qv") / "demo.sqlite")
    sync(DemoQvidian(), snap, "demo")
    return snap


def test_suggest_keeps_same_question_and_ranks_by_recency(demo_snapshot):
    vote = suggest(demo_snapshot, "Quelle est votre politique de vote ?", today=TODAY)
    assert vote[0].value.startswith("Nous votons à toutes les assemblées")  # 8 utilisations récentes > 30 anciennes
    company = suggest(demo_snapshot, "Présentez la société de gestion", today=TODAY)
    assert len(company) == 1 and company[0].versions == 2 and "fondée en 1998" in company[0].value
    aum = suggest(demo_snapshot, "Quel est l'encours de la société de gestion ?", today=TODAY)
    assert all("encours" in c.value for c in aum)  # une question voisine moins proche n'est pas mélangée
    assert question_similarity("Qui est le dépositaire ?", "Quel est le dépositaire du fonds ?") > 0.45


# ------------------------------------------------------------------ carte des erreurs
def test_error_map_finds_each_kind_of_problem(demo_snapshot):
    r = audit(demo_snapshot.all(), today=TODAY)
    by_id = {it["id"]: {i["category"] for i in it["issues"]} for it in r["items"]}
    assert {"code", "doublon"} <= by_id[1005]  # &lt;br&gt; et {{NOM_DIRIGEANT}}
    assert "code" in by_id[1019] and "code" in by_id[1007]  # #REF!, [object Object], mise en forme collée
    assert "depasse" in by_id[1015] and "expire" in by_id[1015]  # EONIA, contenu expiré
    assert "depasse" in by_id[1011] and "depasse" in by_id[1003]  # DICI, chiffre daté de 2019
    assert "provisoire" in by_id[1009] and "langue" in by_id[1017] and "expire" in by_id[1016]
    assert not by_id[1018] and not by_id[1006]  # contenus sains : rien à signaler
    groups = {g["group"]: g for g in r["groups"]}
    assert groups["Société / Gouvernance"]["counts"]["code"] == 1


def test_ai_round_trip():
    contents = [{"id": 1003, "title": "Encours ?", "text": "Au 31/12/2019 …", "folder_path": "Société", "modified": "2020-01-15"}]
    prompt = build_prompts(contents, today="15/10/2026")["batches"][0]["prompt"]
    assert "C1003 — Question : Encours ?" in prompt and "| ID | Catégorie | Gravité | Problème | Correction proposée |" in prompt
    reply = "| ID | Catégorie | Gravité | Problème | Correction |\n|---|---|---|---|---|\n| C1003 | dépassé | haute | Encours de 2019. | Mettre à jour. |\n| C9 | code | basse | x | y |"
    out = parse_reply(reply, [1003])
    assert out["read"] == 1 and out["unknown"] == ["C9"]
    assert out["findings"][1003][0] == {"kind": "dépassé", "severity": "haute", "problem": "Encours de 2019.", "fix": "Mettre à jour."}


# ------------------------------------------------------------------ écritures protégées
def test_bulk_needs_password_skips_alerts_unless_forced_and_can_undo(tmp_path):
    client = DemoQvidian()
    snap = Snapshot(tmp_path / "demo.sqlite")
    sync(client, snap, "demo")
    guard = WriteGuard("mot-de-passe-de-test")
    journal = Journal(tmp_path / "journal.jsonl")
    client.contents[1007]["CheckedOut"] = "true"
    client.contents[1007]["CheckedOutByUserName"] = "Collègue démo"
    plan = make_plan(snap.many([1003, 1007, 1009]), "disable", {})
    assert [i.id for i in plan.items] == [1003, 1007, 1009] and plan.public()["warnings"] == 0  # instantané : pas encore extrait
    with pytest.raises(QvidianError) as err:
        guard.verify("faux")
    assert err.value.code == "mot-de-passe" and client.writes == []
    guard.verify("mot-de-passe-de-test")
    r = apply(client, plan, force=False, user="test", journal=journal, source="demo")
    assert r["written"] == 2 and r["skipped"] == 1  # 1007 extrait par quelqu'un : laissé de côté
    assert client.contents[1003]["Enabled"] == "false" and client.contents[1007]["Enabled"] == "true"
    forced = apply(client, make_plan(snap.many([1007]), "disable", {}), force=True, user="test", journal=journal, source="demo")
    assert forced["written"] == 1 and client.contents[1007]["Enabled"] == "false"
    entry = journal.get(r["batch"])
    assert entry["items"][0]["before"] is True and entry["items"][0]["after"] is False
    undo = apply(client, undo_plan(entry), force=True, user="test", journal=journal, source="demo", undo_of=r["batch"])
    assert undo["written"] == 2 and client.contents[1003]["Enabled"] == "true"


def test_password_locks_after_repeated_failures():
    guard = WriteGuard("secret-de-test")
    for _ in range(5):
        with pytest.raises(QvidianError):
            guard.verify("non")
    with pytest.raises(QvidianError) as err:
        guard.verify("secret-de-test")
    assert err.value.code == "verrou"
    assert not WriteGuard("").configured


def test_text_replace_preview_and_warning_for_file_content(tmp_path):
    client = DemoQvidian()
    snap = Snapshot(tmp_path / "demo.sqlite")
    sync(client, snap, "demo")
    plan = make_plan(snap.all(), "replace_text", {"find": "DICI", "replace": "DIC PRIIPs", "case": True})
    assert [i.id for i in plan.items] == [1011]
    assert "DIC PRIIPs" in plan.items[0].public()["after"] and not plan.items[0].warnings  # contenu éditable en ligne


# ------------------------------------------------------------------ API
def test_api_window_flow(client):
    from merlin.api.qvidian import service as qvidian_service
    from merlin.state import get_state

    status = client.get("/api/qvidian/status").json()
    assert status["mode"] == "demo" and status["write_enabled"] is False
    a = client.get("/api/qvidian/audit").json()
    assert a["contents"] == len(DemoQvidian().contents) and any(c["key"] == "code" and c["count"] >= 3 for c in a["categories"])
    s = client.get("/api/qvidian/suggest", params={"q": "Quelle est votre politique de vote ?"}).json()
    assert s["choices"][0]["value"].startswith("Nous votons à toutes")
    plan = client.post("/api/qvidian/bulk/plan", json={"ids": [1009], "action": "disable"}).json()
    refused = client.post("/api/qvidian/bulk/apply", json={"plan_id": plan["id"], "password": "x"})
    assert refused.status_code == 400 and "désactivée" in refused.json()["detail"]["message"]  # aucun mot de passe défini
    svc = qvidian_service(get_state())
    svc.guard = WriteGuard("mot-de-passe-de-test")
    wrong = client.post("/api/qvidian/bulk/apply", json={"plan_id": plan["id"], "password": "x"})
    assert wrong.status_code == 400 and "incorrect" in wrong.json()["detail"]["message"]
    ok = client.post("/api/qvidian/bulk/apply", json={"plan_id": plan["id"], "password": "mot-de-passe-de-test"}).json()
    assert ok["written"] == 1 and client.get("/api/qvidian/contents/1009").json()["enabled"] is False
    journal = client.get("/api/qvidian/journal").json()
    undone = client.post(f"/api/qvidian/journal/{journal[0]['batch']}/undo", json={"password": "mot-de-passe-de-test"}).json()
    assert undone["written"] == 1 and client.get("/api/qvidian/contents/1009").json()["enabled"] is True
    svc.guard = WriteGuard("")


# ------------------------------------------------------------------ compléteur : choisir ne recalcule qu'une case
def test_choose_recomputes_only_the_chosen_cell(client, monkeypatch):
    import merlin.rfi.service as service

    doc = client.post("/api/rfi/demo/xlsx").json()
    s = doc["suggestions"][0]
    body = {"pid": s["pid"], "isin": s["isin"], "as_of": "2026-10-15", "fresh": True}
    first = client.post(f"/api/rfi/documents/{doc['id']}/answers", json=body).json()
    assert all("choices" in q for q in first["questions"])
    calls = []
    original = service._analyze_slot
    monkeypatch.setattr(service, "_analyze_slot", lambda *a, **k: calls.append(a[2].id) or original(*a, **k))
    target = next(q for q in first["questions"] if q["choices"])
    chosen = target["choices"][-1]["value"]
    second = client.post(f"/api/rfi/documents/{doc['id']}/answers",
                         json={**body, "fresh": False, "overrides": {target["id"]: {"text": chosen}}}).json()
    assert calls == [target["id"]]  # une seule case recalculée (avant : toutes)
    row = next(q for q in second["questions"] if q["id"] == target["id"])
    assert row["answer"] == chosen and row["choices"][0]["value"] == chosen  # votre choix passe en tête, les autres sources restent
    assert len(row["choices"]) >= len(target["choices"]) - 1
    calls.clear()
    client.post(f"/api/rfi/documents/{doc['id']}/answers", json={**body, "fresh": True})
    assert len(calls) == len(first["questions"])  # « Analyser » : tout est relu


def test_expired_session_asks_to_reconnect_and_object_errors_are_raised():
    class Expired(FakeTransport):
        def post(self, url, body, action):
            op = action.rsplit("/", 1)[-1]
            if op == "ConnectByAuthToken":
                return SoapReply(500, envelope('<soap:Fault><faultcode>soap:Server</faultcode><faultstring>Invalid authentication token</faultstring></soap:Fault>'))
            if op == "libraryContentDetailsGet":
                return SoapReply(200, envelope(f'<{op}Response xmlns="{NS}"><{op}Result><ContentID>0</ContentID><HasErrors>true</HasErrors>'
                                               f'<errors><int>1007</int></errors></{op}Result></{op}Response>'))
            return super().post(url, body, action)

    c = QvidianClient("https://login.example.invalid/QvidianAuthentication.asmx", transport=Expired())
    c.connect("demo.user", "secret")
    with pytest.raises(QvidianError) as err:
        c.content(5)
    assert "1007" in err.value.message  # HasErrors : erreur signalée dans l'objet (guide « Error Handling »)
    c.transport.expire_once = True
    with pytest.raises(QvidianError) as err:
        c.top_folder()
    assert err.value.code == "session" and c.binding is None and not c.connected


def test_sso_callback_tolerates_plus_turned_into_space(tmp_path):
    import base64

    from merlin.config import QvidianSettings
    from merlin.qvidian.service import QvidianService, _from_b64

    token = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"
    b64 = base64.b64encode(("é" + token).encode()).decode()
    assert "+" in base64.b64encode(b"\xfb\xef").decode()
    assert _from_b64(b64.replace("+", " ")) == "é" + token
    assert _from_b64(base64.b64encode(b"demo.user@example.invalid").decode().rstrip("=")) == "demo.user@example.invalid"
    assert _from_b64("deja-en-clair") == "deja-en-clair"
    svc = QvidianService(QvidianSettings(auth_url="https://login.example.invalid/QvidianAuthentication.asmx"), tmp_path)

    class Refuse:
        def __init__(self, *_):
            pass

        def connect_token(self, user, tok):
            raise QvidianError("auth", "Connexion Qvidian refusée")

    import merlin.qvidian.service as service_module
    original = service_module.QvidianClient
    service_module.QvidianClient = Refuse
    try:
        with pytest.raises(QvidianError):
            svc.sso_callback(base64.b64encode(token.encode()).decode(), base64.b64encode(b"demo.user").decode())
    finally:
        service_module.QvidianClient = original
    assert "demo.user" in svc.last_sso_error and token not in svc.last_sso_error
    assert token not in (tmp_path / "qvidian" / "sso.log").read_text()


def test_big_folder_falls_back_to_paged_search(tmp_path):
    class Big(DemoQvidian):
        def folder_contents(self, folder_id):
            items = super().folder_contents(folder_id)
            return items[:1] if folder_id == 11 else items  # liste du dossier tronquée (et sans texte, en réel)

        def folder_contents_paged(self, folder_id, size=200, limit=20000):
            self.paged = getattr(self, "paged", set()) | {folder_id}
            return super().folder_contents(folder_id)

    client = Big()
    snap = Snapshot(tmp_path / "s.sqlite")
    sync(client, snap, "demo")
    assert 11 in client.paged and {1001, 1002, 1003} <= {c["id"] for c in snap.all()}  # recherche par dossier, toujours


def test_folder_filter_is_sent_in_wsdl_order():
    t = FakeTransport()
    c = QvidianClient("https://login.example.invalid/QvidianAuthentication.asmx", transport=t)
    c.connect("demo.user", "secret")
    c.search(size=10, filters=[soap.folder_filter(51)])
    sent = next(x for _, op, x in t.sent if op == "librarySearch")
    assert "<filtersAND><FilterCriteria><classType>Standard</classType><propType>Property</propType>" in sent
    assert "<fieldName>LibraryFolderID</fieldName>" in sent and "<values><string>51</string></values>" in sent
    assert sent.index("<pageIndex>") < sent.index("<filtersAND>") < sent.index("<searchFields>")


def test_api_key_in_env_reconnects_without_sso():
    """Clé d'API du .env : une session expirée est rouverte d'office (aucun SSO, aucune saisie)."""
    from merlin.qvidian.client import Binding, QvidianClient, QvidianError

    c = QvidianClient("https://login.example.invalid/QvidianAuthentication.asmx", FakeTransport({}))
    logins = []

    def login():
        logins.append(1)
        c.binding = Binding(f"TOKEN-{len(logins)}", "user", "https://qpa.example.invalid/Qvidian.asmx", {})

    c.reauth = login
    calls = []

    def fake_post(url, operation, params, header):
        calls.append(header.get("AuthenticationToken"))
        if operation == "ConnectByAuthToken" or header.get("AuthenticationToken") == "OLD":
            raise QvidianError("auth", "Authentication token expired")
        return {"ok": True}

    c._post = fake_post
    c.binding = Binding("OLD", "user", "https://qpa.example.invalid/Qvidian.asmx", {})
    assert c.call("HasPermissions", Permission="x") == {"ok": True} and logins == [1] and calls[-1] == "TOKEN-1"
    c.binding = None
    assert c.call("HasPermissions", Permission="x") == {"ok": True} and len(logins) == 2


def test_api_key_typed_in_the_app_is_remembered_and_reused(tmp_path, monkeypatch):
    """Clé saisie dans l'app (sans .env) : espaces du copier-coller retirés, mémorisée sur le poste, jamais renvoyée,
    reconnexion automatique au lancement suivant ; « Oublier » l'efface."""
    from merlin.config import QvidianSettings
    from merlin.qvidian.credentials import CredentialStore
    from merlin.qvidian.service import QvidianService

    transport = FakeTransport()
    url = "https://login.example.invalid/QvidianAuthentication.asmx"
    monkeypatch.setattr(QvidianService, "_new_client", lambda self, auth_url=None: QvidianClient(auth_url or url, transport=transport))
    monkeypatch.setattr(QvidianService, "start_sync", lambda self, kind="auto": {"running": False})
    svc = QvidianService(QvidianSettings(auth_url=url), tmp_path)
    assert svc.mode == "demo" and not svc.status()["remembered"]["remembered"]
    svc.connect("  demo.user@example.invalid \n", api_key=" ABCD-1234\r\n-EFGH ")
    sent = next(x for _, op, x in transport.sent if op == "ConnectByAPIKey")
    assert "<apiKey>ABCD-1234-EFGH</apiKey>" in sent and "<userName>demo.user@example.invalid</userName>" in sent
    st = svc.status()
    assert st["connected"] and st["mode"] == "qvidian" and st["remembered"]["user"] == "demo.user@example.invalid"
    assert "ABCD-1234-EFGH" not in str(st) and "ABCD-1234-EFGH" not in (tmp_path / "qvidian" / "credentials.json").read_text()

    again = QvidianService(QvidianSettings(auth_url=url), tmp_path)  # relance de l'app
    assert again.mode == "qvidian" and again.status()["credentials_from"] == "app"
    again.warmup()
    assert again.real is not None and again.real.connected and again.connected_by == "api_key"
    again.forget()
    assert not CredentialStore(tmp_path / "qvidian" / "credentials.json").public()["remembered"] and again.mode == "demo"


def test_refused_api_key_says_what_to_check(tmp_path, monkeypatch):
    from merlin.config import QvidianSettings
    from merlin.qvidian.service import QvidianService

    class Refusing(FakeTransport):
        def post(self, url, body, action):
            return SoapReply(200, envelope(f'<ConnectByAPIKeyResponse xmlns="{NS}"><ConnectByAPIKeyResult /></ConnectByAPIKeyResponse>'))

    url = "https://login.example.invalid/QvidianAuthentication.asmx"
    monkeypatch.setattr(QvidianService, "_new_client", lambda self, auth_url=None: QvidianClient(url, transport=Refusing()))
    svc = QvidianService(QvidianSettings(auth_url=url), tmp_path)
    with pytest.raises(QvidianError) as err:
        svc.connect("demo.user", api_key="WRONG")
    assert "Clé d'API refusée" in err.value.message and "identifiant" in err.value.hint
    assert not (tmp_path / "qvidian" / "credentials.json").exists()  # une clé refusée n'est jamais mémorisée


def test_ai_export_json_and_excel_return(client):
    """Export JSON (prompt + textes) pour un chat, puis retour Excel à onglets rangé sur chaque texte."""
    import io
    import json as _json

    from openpyxl import Workbook

    r = client.post("/api/qvidian/ai/export", json={"ids": [1006, 1010]})
    pack = _json.loads(r.content)
    assert "Textes dépassés" in pack["consignes"] and pack["nombre_de_textes"] == 2 and pack["textes"][0]["texte"]
    assert pack["format_de_retour"]["colonnes"][0] == "ID"
    wb = Workbook()
    wb.active.title = "Synthèse"
    ws = wb.create_sheet("Textes dépassés")
    ws.append(["ID", "Titre", "Extrait concerné", "Problème", "Correction proposée", "Gravité"])
    ws.append(["C1006", "Processus", "en 2019", "Date ancienne", "Mettre à jour", "haute"])
    ws.append([999999, "?", "", "Inconnu", "", "basse"])
    ws2 = wb.create_sheet("Orthographe")
    ws2.append(["Gravité", "ID", "Problème", "Correction proposée"])  # colonnes dans un autre ordre : tolérées
    ws2.append(["basse", 1010, "Faute d'accord", "politiques intégrées"])
    buf = io.BytesIO()
    wb.save(buf)
    out = client.post("/api/qvidian/ai/import-xlsx", files={"files": ("retour.xlsx", buf.getvalue(), "application/octet-stream")}).json()
    assert out["read"] == 2 and out["unknown"] == [999999] and out["sheets"] == {"Textes dépassés": 1, "Orthographe": 1}
    from merlin.api.qvidian import service
    from merlin.state import get_state

    saved = service(get_state()).ai.load()
    assert saved["1010"]["findings"][0]["kind"] == "orthographe" and saved["1006"]["findings"][0]["severity"] == "haute"


def test_texts_cut_at_1000_by_qvidian_are_read_in_full(tmp_path):
    """Listes Qvidian = extrait de 1000 caractères : la synchro lit le texte entier (aperçu), l'export JSON aussi ;
    sans aperçu ni détails, l'extrait part signalé « texte_complet » faux."""
    from merlin.qvidian.ai import json_pack
    from merlin.qvidian.snapshot import full_text

    demo = DemoQvidian()
    long_text = " ".join(f"Phrase fictive numéro {i} du fonds imaginaire QZ0000000001." for i in range(60))
    assert len(long_text) > 2500
    demo.contents[1006]["ContentText"] = long_text
    snap = Snapshot(tmp_path / "s.sqlite")
    sync(demo, snap, "demo")
    stored = snap.many([1006])[0]
    assert stored["text"] == long_text
    assert json_pack([stored])[0]["textes"][0]["texte"] == long_text and json_pack([stored])[0]["textes"][0]["texte_complet"]

    class Refusing(DemoQvidian):
        def preview_html(self, content_id, revision):
            raise RuntimeError("droit d'aperçu absent")

        def content(self, content_id):
            raise RuntimeError("refusé")

    blocked = Refusing()
    blocked.contents[1006]["ContentText"] = long_text
    excerpt = blocked.folder_contents(int(blocked.contents[1006]["LibraryFolderID"]))
    c = next(x for x in excerpt if x["id"] == 1006)
    assert len(c["text"]) <= 1000 and not full_text(blocked, c)
    assert json_pack([c])[0]["textes"][0]["texte_complet"] is False


def test_agent_export_one_word_file_per_text_incremental(tmp_path, demo_snapshot):
    """Dossier de l'agent Copilot : un Word par texte avec sa fiche, mise à jour incrémentale, retraits propres,
    rien d'autre touché dans le dossier ; mode de repli à 20 fichiers au plus."""
    from docx import Document

    from merlin.qvidian.agent_export import MANIFEST, MAX_BUNDLES, export

    contents = demo_snapshot.all()
    folder = tmp_path / "agent"
    folder.mkdir()
    (folder / "note de l'équipe.docx").write_bytes(b"pas a nous")
    history = {1010: {"questions": ["Describe your ESG policy."], "files": 2, "last": "2026-04-15"}}
    first = export(contents, folder, "demo", mode="texts", history=history, today="2026-11-24")
    active = [c for c in contents if c.get("enabled", True)]
    assert first["written"] == first["files"] == len(active) and first["removed"] == 0
    path = next(folder.rglob("C1010 - *.docx"))
    text = "\n".join(p.text for p in Document(str(path)).paragraphs)
    assert "Identifiant Qvidian : C1010" in text and "Statut : actif" in text and "Describe your ESG policy." in text
    assert next(c for c in contents if c["id"] == 1010)["text"][:60] in text

    again = export(contents, folder, "demo", mode="texts", history=history, today="2026-11-24")
    assert again["written"] == 0 and again["unchanged"] == first["files"]  # rien n'a changé : rien n'est réécrit

    changed = [dict(c) for c in contents if c["id"] != 1006]
    next(c for c in changed if c["id"] == 1010)["text"] = "Nouvelle politique ESG fictive."
    third = export(changed, folder, "demo", mode="texts", history=history, today="2026-11-24")
    assert third["written"] == 1 and third["removed"] == 1 and not list(folder.rglob("C1006 - *.docx"))
    assert (folder / "note de l'équipe.docx").read_bytes() == b"pas a nous" and (folder / MANIFEST).exists()

    expired = [dict(c, expires="2020-01-01") if c["id"] == 1010 else c for c in changed]
    with_expired = export(expired, folder, "demo", mode="texts", today="2026-11-24")
    assert with_expired["expired"] >= 1 and "Statut : expiré" in "\n".join(p.text for p in Document(str(next(folder.rglob("C1010 - *.docx")))).paragraphs)
    without = export(expired, folder, "demo", mode="texts", include_expired=False, today="2026-11-24")
    assert without["texts"] == with_expired["texts"] - with_expired["expired"] and not list(folder.rglob("C1010 - *.docx"))

    bundles = tmp_path / "bundles"
    bundles.mkdir()
    b = export(contents, bundles, "demo", mode="bundles", today="2026-11-24")
    assert 1 <= b["files"] <= MAX_BUNDLES and b["texts"] == len(active) and len(list(bundles.glob("*.docx"))) == b["files"]

    # grande bibliothèque dont presque tout tombe dans un seul thème et un seul dossier : 20 fichiers équilibrés quand même
    big = [dict(contents[0], id=5000 + i, title=f"Question fictive {i}", text="Texte fictif sans thème reconnu. " * (5 + i % 7), folder_path="Merlin app")
           for i in range(600)]
    huge = tmp_path / "huge"
    huge.mkdir()
    h = export(big, huge, "demo", mode="bundles", today="2026-11-24")
    sizes = sorted(p.stat().st_size for p in huge.glob("*.docx"))
    assert h["files"] == MAX_BUNDLES and h["texts"] == 600 and sizes[-1] < 3 * sizes[0]
    assert export(big, huge, "demo", mode="bundles", today="2026-11-24")["written"] == 0
    # passage du mode « un fichier par texte » aux 20 fichiers : les anciens fichiers et leur sous-dossier sont retirés
    switched = export(contents, folder, "demo", mode="bundles", today="2026-11-24")
    assert switched["removed"] > 0 and not [p for p in folder.iterdir() if p.is_dir()] and (folder / "note de l'équipe.docx").exists()


def test_agent_export_api_remembers_folder_and_runs_after_sync(client, tmp_path):
    folder = tmp_path / "sp"
    folder.mkdir()
    assert client.post("/api/qvidian/agent-export", json={"path": str(tmp_path / "absent")}).status_code == 400
    out = client.post("/api/qvidian/agent-export", json={"path": str(folder)}).json()
    assert out["error"] is None, out["error"]
    assert out["last"]["written"] > 0 and "Identifiant Qvidian" in out["instructions"]
    assert client.get("/api/qvidian/agent-export").json()["path"] == str(folder)
    assert out["last"]["mode"] == "bundles" and 1 <= len(list(folder.glob("*.docx"))) <= 20  # défaut : 20 Word au plus
    skills = tmp_path / "skills"
    skills.mkdir()
    both = client.post("/api/qvidian/agent-export", json={"path": str(folder), "skill_path": str(skills)}).json()
    assert both["error"] is None and both["last_skill"]["mode"] == "skill" and (skills / "bibliotheque.json.gz").exists()
    client.post("/api/qvidian/agent-export", json={"path": "", "run": False})  # ne laisse pas d'export automatique aux autres tests


def test_agent_skill_library_is_refreshed_inside_the_skill_zips(tmp_path, demo_snapshot):
    """Skills de l'agent (zip avec scripts Python + donnees/bibliotheque.json.gz) : le fichier de données est remis à
    jour au format existant, le reste du zip ne bouge pas, l'original est sauvegardé une fois."""
    import gzip
    import json
    import zipfile

    from merlin.qvidian.agent_export import export

    contents = [c for c in demo_snapshot.all() if c.get("enabled", True)]
    base = [{"id": c["id"], "titre": c["title"], "fonds": "", "part": "", "langue": "FR" if "fr" in (c.get("language") or "").lower() else "EN",
             "theme": "Thème maison", "fichier": "export fictif.docx", "maj": "06/11/2026", "utilisations": 1, "archive": False,
             "alertes": ["à vérifier"], "questions_clients": ["Ancienne question fictive ?"], "texte": c["text"], "champ_maison": "gardé"}
            for c in contents[:-2]]
    base.append({**base[0], "id": 999001, "titre": "Fiche supprimée de Qvidian"})
    folder = tmp_path / "skills"
    folder.mkdir()
    for name in ("reponse-rfp-qvidian", "pilotage-bibliotheque"):
        with zipfile.ZipFile(folder / f"{name}.zip", "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(f"{name}/SKILL.md", "# skill fictif")
            z.writestr(f"{name}/scripts/rechercher.py", "print('ok')")
            z.writestr(f"{name}/donnees/bibliotheque.json.gz", gzip.compress(json.dumps(base).encode("utf-8")))
    changed = [dict(c) for c in contents]
    changed[0]["text"] = "Texte fictif mis à jour dans Qvidian."
    history = {changed[1]["id"]: {"questions": ["Nouvelle question fictive de client ?"], "files": 1, "last": "2026-11-20"}}

    out = export(changed, folder, "demo", mode="skill", history=history, today="2026-12-01")
    assert out["files"] == 2 and out["written"] == 2 and out["added"] == 2 and out["updated"] == 1 and out["removed"] == 1
    for name in ("reponse-rfp-qvidian", "pilotage-bibliotheque"):
        with zipfile.ZipFile(folder / f"{name}.zip") as z:
            assert z.read(f"{name}/SKILL.md") == b"# skill fictif" and z.read(f"{name}/scripts/rechercher.py") == b"print('ok')"
            records = {r["id"]: r for r in json.loads(gzip.decompress(z.read(f"{name}/donnees/bibliotheque.json.gz")))}
        assert (folder / "sauvegarde" / f"{name}.zip").exists()
    assert 999001 not in records and len(records) == len(contents)
    first, second, new = records[changed[0]["id"]], records[changed[1]["id"]], records[contents[-1]["id"]]
    assert first["texte"] == "Texte fictif mis à jour dans Qvidian." and first["alertes"] == [] and first["maj"].count("/") == 2
    assert first["champ_maison"] == "gardé" and first["theme"] == "Thème maison"  # conventions et champs du fichier conservés
    assert second["alertes"] == ["à vérifier"] and second["questions_clients"] == ["Ancienne question fictive ?", "Nouvelle question fictive de client ?"]
    assert set(new) == set(first) and new["langue"] in {"FR", "EN"} and new["texte"] == contents[-1]["text"].strip()

    assert export(changed, folder, "demo", mode="skill", history=history, today="2026-12-01")["written"] == 0  # rien de neuf : zips intacts
    import pytest as _pytest

    with _pytest.raises(ValueError, match="disparaîtraient"):  # instantané incomplet : on ne vide pas le skill
        export(changed[:5], folder, "demo", mode="skill", today="2026-12-01")


def _xp_books(tmp_path):
    from openpyxl import Workbook

    codes = Workbook()
    ws = codes.active
    ws.title = "Data"
    ws.append(["Nom", "Merge code (Exp Industrie)", "Merge code (Exp Société)", "Equipe", "Fonction", "Fonction détaillee", "Titre ",
               "Date d'entrée dans l'industrie", "Nombre d'années d'expérience", "Date d'entrée dans la société", "Nombre d'années dans la société"])
    ws.append(["Viviane Lac", "XPINDUS_VLac", "XPSDG_VLac", "Actions fictives", "Gérant", None, "Gérante", 2005, 21, 2017, 9])
    ws.append(["Merlin Enchanteur", "XPINDUS_MEnchanteur", "XPSDG_MEnchanteur", "Actions fictives", "Gérant", None, "Gérant", 2011, 14, 2020, 6])
    ws.append(["Nouvelle Arrivée", "XPINDUS_NArrivee", "XPSDG_", "Actions fictives", "Analyste", None, "Analyste", 2024, 2, 2026, 0])
    years = Workbook()
    wy = years.active
    wy.title = "Data"
    wy.append(["Nom", "Equipe", "Fonction", "Fonction détaillee", "Titre ", "Date d'entrée dans l'industrie", "Nombre d'années d'expérience",
               "Date d'entrée dans la société", "Nombre d'années dans la société"])
    wy.append(["Viviane Lac", "Actions fictives", "Gérant", None, "Gérante", 2004, 22, 2017, 9])
    wy.append(["Merlin Enchanteur", "Actions fictives", "Gérant", None, "Gérant", 2011, 15, 2020, 6])
    a, b = tmp_path / "codes.xlsx", tmp_path / "annees.xlsx"
    codes.save(a)
    years.save(b)
    return a, b


def test_xp_merge_codes_referential_values_and_texts(tmp_path):
    """Merge codes d'expérience : années du second classeur, état des codes dans Qvidian, écriture d'une valeur qui ne
    laisse qu'elle, propositions sur les textes appliquées au texte brut (HTML compris)."""
    from merlin.qvidian import xpcodes

    a, b = _xp_books(tmp_path)
    ref = xpcodes.read_referential(a, b)
    people = {p["name"]: p for p in ref["people"]}
    assert people["Viviane Lac"]["yi"] == "22" and people["Merlin Enchanteur"]["yi"] == "15"  # le classeur des années fait foi
    kinds = " | ".join(g["kind"] for g in ref["gaps"])
    assert "années différentes" in kinds and "absent du classeur des années" in kinds and "incomplet" in kinds

    demo = DemoQvidian()
    rows = {r["code"]: r for r in xpcodes.check_codes(ref["people"], demo.merge_codes())}
    assert rows["XPINDUS_VLac"]["status"] == "update" and rows["XPINDUS_VLac"]["current"] == ["21"] and rows["XPINDUS_VLac"]["expected"] == "22"
    assert rows["XPSDG_VLac"]["status"] == "ok"
    assert rows["XPINDUS_MEnchanteur"]["status"] == "update"  # deux valeurs : une seule attendue
    assert rows["XPSDG_MEnchanteur"]["status"] == "update" and "Auto-Evaluate" in rows["XPSDG_MEnchanteur"]["note"]
    assert rows["XPINDUS_NArrivee"]["status"] == "create" and rows["XPINDUS_APartie"]["status"] == "orphan"
    assert "client" not in rows  # les autres merge codes de Qvidian ne sont pas concernés

    out = xpcodes.write_value(demo, 300, "22")
    assert out == {"ok": True, "before": ["21"], "after": ["22"], "error": ""}
    assert xpcodes.write_value(demo, 302, "15")["after"] == ["15"]

    text = ("Le fonds est géré par Viviane Lac. Elle dispose de 20 ans d'expérience dans l'industrie et de 9 ans au sein de la société. "
            "Merlin Enchanteur compte <<XPINDUS_MEnchanteur>> ans au sein de la société de gestion. L'horizon conseillé est de 5 ans.")
    props = xpcodes.scan_library([{"id": 1, "title": "Équipe", "text": text, "raw_text": text, "enabled": True, "times_used": 3, "inline_edit": True}],
                                 ref["people"])
    by_kind = {p["kind"]: p for p in props}
    wrong = next(p for p in props if "valeur fausse (20 au lieu de 22)" in p["kind"])
    right = next(p for p in props if p["kind"] == "Années en dur, valeur juste · Société")
    swapped = next(p for p in props if p["kind"].startswith("Mauvais type"))
    assert "【<<XPINDUS_VLac>> ans】" in wrong["after"] and len(props) == 3, by_kind.keys()  # « 5 ans » d'horizon ignoré
    fixed, missed = xpcodes.apply_fixes(text, [wrong["fix"], right["fix"], swapped["fix"]])
    assert missed == 0 and "dispose de <<XPINDUS_VLac>> ans d'expérience" in fixed and "de <<XPSDG_VLac>> ans au sein" in fixed
    assert "compte <<XPSDG_MEnchanteur>> ans" in fixed and "5 ans" in fixed

    html = "<p>Le fonds est géré par <b>Viviane&nbsp;Lac</b>. Elle dispose de 20&nbsp;ans d'expérience dans l'industrie.</p>"
    fixed_html, missed = xpcodes.apply_fixes(html, [wrong["fix"]])
    assert missed == 0 and "dispose de &lt;&lt;XPINDUS_VLac&gt;&gt;&nbsp;ans" in fixed_html


def test_xp_api_needs_password_to_write_values(client, tmp_path):
    a, b = _xp_books(tmp_path)
    assert client.get("/api/qvidian/xp").json()["people"] in (0, 3)
    with a.open("rb") as fa, b.open("rb") as fb:
        state = client.post("/api/qvidian/xp/referential", files={"codes": ("codes.xlsx", fa.read()), "years": ("annees.xlsx", fb.read())}).json()
    assert state["people"] == 3 and state["codes_error"] is None
    target = next(r for r in state["codes"] if r["code"] == "XPINDUS_VLac")
    assert target["status"] == "update"
    assert client.post("/api/qvidian/xp/values", json={"ids": [target["id"]], "password": "faux"}).status_code >= 400
    again = next(r for r in client.get("/api/qvidian/xp").json()["codes"] if r["code"] == "XPINDUS_VLac")
    assert again["current"] == ["21"]  # rien n'a été écrit sans le mot de passe


def test_xp_referential_swapped_or_wrong_files(client, tmp_path):
    """Fichiers déposés dans le mauvais ordre : remis dans le bon. Aucun des deux ne porte de codes : refus clair, et
    le référentiel en place n'est pas remplacé."""
    a, b = _xp_books(tmp_path)
    swapped = client.post("/api/qvidian/xp/referential", files={"codes": ("annees.xlsx", b.read_bytes()), "years": ("codes.xlsx", a.read_bytes())}).json()
    assert swapped["people"] == 3 and swapped["files"] == {"codes": "codes.xlsx", "annees": "annees.xlsx"}
    wrong = client.post("/api/qvidian/xp/referential", files={"codes": ("annees.xlsx", b.read_bytes())})
    assert wrong.status_code == 400 and "pour Qvidian" in wrong.json()["detail"]["message"]
    assert client.get("/api/qvidian/xp").json()["people"] == 3


def test_xp_sure_only_when_it_really_is_the_persons_experience(tmp_path):
    """« sûr » seulement pour « Nom, N ans d'expérience » : jamais une durée d'ancien poste, un total d'équipe, une autre
    entreprise nommée « Société … », ni un écart de plus de deux ans avec le référentiel."""
    from merlin.qvidian import xpcodes

    a, b = _xp_books(tmp_path)
    people = xpcodes.read_referential(a, b)["people"]

    def confidence(text: str) -> list[str]:
        return [p["confidence"] for p in xpcodes.scan_library([{"id": 1, "title": "t", "text": text, "enabled": True}], people)]

    assert confidence("L'équipe est dirigée par Viviane Lac, qui a 21 ans d'expérience.") == ["sûr"]
    assert confidence("Viviane Lac a rejoint la négociation après avoir passé 9 ans au middle-office de Rothschild & Co.") == ["à vérifier"]
    assert confidence("Viviane Lac a été économiste pendant 5 ans. En 2011, elle rejoint Société Générale.") == []
    assert confidence("Viviane Lac. L'équipe compte 22 ans d'expérience dans l'industrie.") == ["à vérifier"]
    assert confidence("Viviane Lac a plus de 10 ans d'expérience en gestion d'actifs.") == ["à vérifier"]


def test_change_plan_file_is_applied_exactly_where_it_says(client, tmp_path, monkeypatch):
    """Plan de modifications (fichier standard) : une ligne = un remplacement exact. Passage introuvable ou présent
    plusieurs fois : jamais appliqué. Décision ≠ OK : écartée. Écriture avec le mot de passe, journalisée."""
    import io

    from openpyxl import Workbook, load_workbook

    from merlin.api.qvidian import service
    from merlin.qvidian import xpcodes
    from merlin.state import get_state

    template = load_workbook(io.BytesIO(client.get("/api/qvidian/xp/plan-template.xlsx").content))
    assert [c.value for c in template["Plan"][1]] == xpcodes.PLAN_COLUMNS
    svc = service(get_state())
    content = next(c for c in svc.snapshot().all() if c.get("enabled", True) and len((c.get("text") or "").split()) > 12)
    words = content["text"].split()
    passage = " ".join(words[2:8])
    target = " ".join(words[2:5] + ["<<CODE_FICTIF>>"] + words[6:8])
    wb = Workbook()
    ws = wb.active
    ws.title = "Plan"
    ws.append(xpcodes.PLAN_COLUMNS)
    ws.append([content["id"], "", passage, target, "CODE_FICTIF", "essai", "OK"])
    ws.append([content["id"], "", "passage qui n'existe nulle part dans ce texte", "autre", "", "", "OK"])
    ws.append([content["id"], "", " ".join(words[9:12]), "x", "", "", "Non"])
    ws.append([987654, "", "texte inconnu", "y", "", "", "OK"])
    buf = io.BytesIO()
    wb.save(buf)
    rows = client.post("/api/qvidian/xp/plan", files={"file": ("plan.xlsx", buf.getvalue())}).json()["rows"]
    assert [r["status"] for r in rows] == ["ok", "missing", "skipped", "unknown"]
    assert "CODE_FICTIF" in rows[0]["note"]  # code absent de Qvidian : signalé « à créer »
    preview = client.post("/api/qvidian/xp/plan/preview", json={"id": content["id"]}).json()
    assert "<<CODE_FICTIF>>" in preview["items"][0]["after"] and preview["missed"] == 0
    assert client.post("/api/qvidian/xp/plan/apply", json={"ids": [content["id"]], "password": "faux"}).status_code >= 400

    monkeypatch.setattr(svc.guard, "verify", lambda _p: None)
    out = client.post("/api/qvidian/xp/plan/apply", json={"ids": [content["id"]], "password": "x", "force": True}).json()
    assert out["written"] == 1, out
    again = client.get("/api/qvidian/xp/plan").json()["rows"]
    assert again[0]["status"] == "done"  # relu après écriture : la ligne est faite, elle ne sera pas réappliquée
    entry = svc.journal.all()[-1] if svc.journal.all() else None
    assert entry and entry["action"] == "set_text"
    svc.undo(entry["batch"], "x", "test")  # on rend le texte de démonstration aux autres tests


def test_change_plan_matches_curly_or_straight_apostrophes():
    from merlin.qvidian.xpcodes import apply_plan

    text = "Viviane Lac, Responsable de l’équipe, 21 ans d’expérience dans l'exécution."
    for find in ("l’équipe, 21 ans d’expérience", "l'équipe, 21 ans d'expérience"):
        out, missed = apply_plan(text, [{"find": find, "replace": find.replace("21", "<<XPINDUS_VLac>>")}])
        assert missed == 0 and "l’équipe, <<XPINDUS_VLac>> ans d’expérience" in out
