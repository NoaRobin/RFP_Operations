"""API « Qvidian » : connexion, synchronisation, carte des erreurs, analyse IA (Copilot), suggestions agrégées,
modifications en masse protégées par mot de passe, import des projets comme anciens RFI."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from fastapi import File, UploadFile, APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from ..qvidian.ai import build_prompts, parse_reply
from ..qvidian.client import QvidianError
from ..qvidian.service import QvidianService, get_service
from ..qvidian.suggest import explain, suggest
from ..state import AppState
from .deps import bad_request, current_user, not_found, state

router = APIRouter(prefix="/api/qvidian")


def service(s: AppState) -> QvidianService:
    return get_service(s.settings.qvidian, s.settings.data_dir)


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except QvidianError as error:
        raise bad_request(error.message, error.hint) from error


@router.get("/status")
def status(s: AppState = Depends(state)) -> dict[str, Any]:
    return service(s).status()


class ConnectRequest(BaseModel):
    user: str = Field(min_length=1, max_length=200)
    password: str = ""
    api_key: str = ""
    remember: bool = True
    auth_url: str = Field(default="", max_length=300)


@router.post("/connect")
def connect(body: ConnectRequest, s: AppState = Depends(state)) -> dict[str, Any]:
    """Identifiant + clé d'API (ou mot de passe). remember : mémorisés sur ce poste, chiffrés par Windows (DPAPI),
    reconnexion automatique ensuite — plus besoin du .env. La clé n'est jamais renvoyée au navigateur."""
    if not body.password.strip() and not body.api_key.strip():
        raise bad_request("Mot de passe ou clé d'API manquant.")
    if body.auth_url and not body.auth_url.startswith("https://"):
        raise bad_request("L'adresse du service Qvidian doit commencer par https://")
    _guard(service(s).connect, body.user, body.password, body.api_key, body.remember, body.auth_url)
    return service(s).status()


@router.post("/credentials/forget")
def forget_credentials(s: AppState = Depends(state)) -> dict[str, Any]:
    service(s).forget()
    return service(s).status()


@router.post("/disconnect")
def disconnect(s: AppState = Depends(state)) -> dict[str, Any]:
    service(s).disconnect()
    return service(s).status()


@router.get("/sso/start")
def sso_start(request: Request, s: AppState = Depends(state)) -> dict[str, str]:
    callback = str(request.url_for("qvidian_sso_callback"))
    return {"url": _guard(service(s).sso_url, callback)}


@router.get("/sso/callback", name="qvidian_sso_callback")
def sso_callback(request: Request, s: AppState = Depends(state)):
    """Retour du portail QPA après l'authentification SSO (SSOToken, SSOLogin, SSOUserID en Base64 — guide
    « SSO For Web Service Applications »). Noms de paramètres lus sans tenir compte des majuscules."""
    from urllib.parse import quote

    q = {k.lower(): v for k, v in request.query_params.items()}
    token, login = q.get("ssotoken", ""), q.get("ssologin", "")
    if not token or not login:
        names = ", ".join(sorted(request.query_params.keys())) or "aucun"
        message = f"Qvidian n'a pas renvoyé SSOToken / SSOLogin (paramètres reçus : {names})"
        service(s).last_sso_error = message
        service(s)._log_sso(message)
        return RedirectResponse(f"/qvidian?sso=absent&raison={quote(message)}")
    try:
        service(s).sso_callback(token, login)
    except QvidianError as error:
        return RedirectResponse(f"/qvidian?sso=refuse&raison={quote(error.message)}")
    return RedirectResponse("/qvidian?sso=ok")


@router.post("/sync")
def start_sync(kind: str = "auto", s: AppState = Depends(state)) -> dict[str, Any]:
    """kind : auto (incrémentale dès qu'une synchronisation complète existe) | full | delta."""
    return _guard(service(s).start_sync, kind if kind in {"auto", "full", "delta"} else "auto")


def _funds(s: AppState) -> None:
    """Noms de fonds Product Info (répertoire Fabric) : aident à reconnaître un texte propre à un fonds. Jamais bloquant."""
    svc = service(s)
    if svc.search.extra_funds:
        return
    try:
        from ..rfi.service import fund_directory

        svc.search.extra_funds = [f["name"] for f in fund_directory(s.data)][:2000]
    except Exception:  # noqa: BLE001 - Fabric indisponible : les dossiers de fonds Qvidian suffisent
        svc.search.extra_funds = []


class SearchRequest(BaseModel):
    q: str = Field("", max_length=2000)
    filters: dict[str, Any] = Field(default_factory=dict)
    sort: str = "pertinence"
    k: int = Field(20, ge=1, le=100)
    rerank: bool = True


@router.post("/search")
def search(body: SearchRequest, s: AppState = Depends(state)) -> dict[str, Any]:
    """Recherche sémantique hybride dans l'instantané (portée, fonds, utilisations, versions regroupées, explications)."""
    _funds(s)
    return _guard(service(s).library_search, body.q, body.filters, body.sort, body.k, body.rerank)


@router.get("/overview")
def overview(s: AppState = Depends(state)) -> dict[str, Any]:
    return _guard(service(s).overview)


@router.get("/engine")
def engine(s: AppState = Depends(state)) -> dict[str, Any]:
    return service(s).engine_status()


@router.post("/engine/models/{model_id}")
def download_model(model_id: str, s: AppState = Depends(state)) -> dict[str, Any]:
    """Téléchargement explicite d'un modèle ONNX (data/models/) ; l'index sémantique se construit ensuite en arrière-plan."""
    return _guard(service(s).download_model, model_id)


class MatchRequest(BaseModel):
    q: str = Field(min_length=1, max_length=4000)
    k: int = 8


@router.post("/match")
def match(body: MatchRequest, s: AppState = Depends(state)) -> dict[str, Any]:
    """Questions déjà tombées identiques à celle-ci (probabilité calibrée) et textes Qvidian choisis pour elles."""
    return service(s).match(body.q, body.k)


@router.get("/memory")
def memory(s: AppState = Depends(state)) -> dict[str, Any]:
    """Mémoire des réponses : couverture, réutilisation, textes piliers, à créer, à rafraîchir, jamais utilisés."""
    return service(s).memory()


@router.get("/freshness")
def freshness(s: AppState = Depends(state)) -> dict[str, Any]:
    """Échéances : expirations Qvidian et dates de révision proposées d'après le contenu du texte."""
    return service(s).freshness()


@router.get("/families")
def families(s: AppState = Depends(state)) -> list[dict[str, Any]]:
    """Doublons et versions d'un même texte, avec le texte à garder proposé."""
    return service(s).families()


@router.get("/questions")
def question_bank(q: str = "", only: str = "", s: AppState = Depends(state)) -> dict[str, Any]:
    """Questions des anciens RFI, les plus posées d'abord ; only = covered | orphan."""
    return service(s).question_bank(q, only)


class ExportRequest(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=2000)


@router.post("/export.xlsx")
def export(body: ExportRequest, s: AppState = Depends(state)):
    from fastapi.responses import Response

    return Response(service(s).export(body.ids), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="Selection_Qvidian.xlsx"'})


@router.get("/match/status")
def match_status(s: AppState = Depends(state)) -> dict[str, Any]:
    return service(s).match_status()


@router.post("/match/rebuild")
def match_rebuild(s: AppState = Depends(state)) -> dict[str, Any]:
    svc = service(s)
    snap = svc.snapshot()
    model = snap.path.with_name(f"{snap.path.stem}.matcher.json")
    model.unlink(missing_ok=True)  # réapprentissage complet
    svc.build_matcher(snap)
    return svc.match_status()


@router.post("/engine/packs/{pack}")
def download_pack(pack: str, s: AppState = Depends(state)) -> dict[str, Any]:
    """Pack « rapide » ou « precis » : ses modèles l'un après l'autre (clic explicite)."""
    from ..search.neural import PACKS

    if pack not in PACKS:
        raise bad_request(f"Pack inconnu : {pack}")
    svc = service(s)
    svc.search.downloads.start_many(PACKS[pack]["models"])
    return svc.engine_status()


@router.get("/engine/it-request")
def it_request_text(pack: str = "rapide") -> dict[str, Any]:
    """Demande toute prête pour l'IT (domaines à ouvrir, URL, tailles, SHA-256, licences)."""
    from ..search.install import it_request
    from ..search.neural import MODELS, PACKS

    ids = PACKS[pack]["models"] if pack in PACKS else PACKS["rapide"]["models"]
    return {"text": it_request(MODELS, ids)}


@router.post("/engine/downloads/stop")
def stop_downloads(s: AppState = Depends(state)) -> dict[str, Any]:
    service(s).search.downloads.stop()
    return service(s).engine_status()


@router.post("/engine/models/upload")
async def upload_models(files: list[UploadFile] = File(...), s: AppState = Depends(state)) -> dict[str, Any]:
    """Fichiers téléchargés dans le navigateur : reconnus par taille + SHA-256 (le nom ne compte pas), puis installés."""
    import shutil
    import tempfile

    svc = service(s)
    folder = Path(tempfile.mkdtemp(prefix="merlin-models-", dir=svc.search.models_root.parent if svc.search.models_root.parent.exists() else None))
    try:
        paths = []
        for k, f in enumerate(files):
            target = folder / f"{k}.bin"
            with target.open("wb") as out:
                shutil.copyfileobj(f.file, out, 1 << 20)
            paths.append(target)
        result = svc.search.downloads.install_files(paths)
        result["ignored"] = [files[int(Path(n).stem)].filename for n in result["ignored"] if Path(n).stem.isdigit()]
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if result["ready"]:
        svc.rebuild_index()
        svc.build_matcher()
    return {**result, "engine": svc.engine_status()}


class ScanRequest(BaseModel):
    folder: str = ""  # vide : dossier Téléchargements de la session Windows


@router.post("/engine/models/scan")
def scan_models(body: ScanRequest, s: AppState = Depends(state)) -> dict[str, Any]:
    from ..search.install import DownloadError

    svc = service(s)
    try:
        result = svc.search.downloads.scan(Path(body.folder) if body.folder.strip() else None)
    except DownloadError as error:
        raise bad_request(str(error), error.hint) from error
    if result["ready"]:
        svc.rebuild_index()
        svc.build_matcher()
    return {**result, "engine": svc.engine_status()}


@router.post("/engine/rebuild")
def rebuild(s: AppState = Depends(state)) -> dict[str, Any]:
    return service(s).rebuild_index()


@router.get("/api-stats")
def api_stats(s: AppState = Depends(state)) -> dict[str, Any]:
    """Appels Qvidian mesurés : latence p50 / p95, erreurs, cache, relances, débit, dernière synchronisation."""
    return service(s).api_stats()


@router.post("/api-stats/reset")
def api_stats_reset(s: AppState = Depends(state)) -> dict[str, Any]:
    service(s).reset_stats()
    return service(s).api_stats()


@router.get("/history")
def history(s: AppState = Depends(state)) -> dict[str, Any]:
    """Questions des anciens RFI rapprochées des textes Qvidian choisis (résumé + contenus les plus choisis)."""
    return _guard(service(s).history_summary)


@router.post("/history/rebuild")
def history_rebuild(s: AppState = Depends(state)) -> dict[str, Any]:
    return _guard(service(s).rebuild_history)


@router.get("/folders")
def folders(s: AppState = Depends(state)) -> list[dict[str, Any]]:
    return service(s).snapshot().folders()


@router.get("/audit")
def audit(depth: int = 2, s: AppState = Depends(state)) -> dict[str, Any]:
    return _guard(service(s).audit, None, max(1, min(depth, 4)))


@router.get("/contents/{content_id}")
def content(content_id: int, s: AppState = Depends(state)) -> dict[str, Any]:
    snap = service(s).snapshot()
    c = snap.get(content_id)
    if c is None:
        raise not_found("Contenu absent de l'instantané : relancez la synchronisation.")
    try:
        insight = service(s).insight(content_id)
    except Exception:  # noqa: BLE001 - le détail reste lisible même si le moteur ne l'est pas
        insight = None
    return {**c, "versions": snap.versions(content_id), "insight": insight}


@router.get("/suggest")
def suggest_answer(q: str, s: AppState = Depends(state)) -> dict[str, Any]:
    """Réponses de la bibliothèque pour une question, agrégées (utilisations × récence, versions regroupées)."""
    svc = service(s)
    choices = suggest(svc.snapshot(), q, half_life=svc.settings.half_life_days)
    return {"question": q, "half_life_days": svc.settings.half_life_days, "choices": [explain(c) for c in choices]}


class IdsRequest(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=2000)


@router.post("/ai/prompt")
def ai_prompt(body: IdsRequest, s: AppState = Depends(state)) -> dict[str, Any]:
    contents = service(s).snapshot().many(body.ids)
    if not contents:
        raise bad_request("Aucun contenu sélectionné.", "Cochez des contenus dans la carte ou la liste.")
    return build_prompts(contents)


class AiReplyRequest(BaseModel):
    text: str = Field(max_length=500_000)
    ids: list[int]


@router.post("/ai/reply")
def ai_reply(body: AiReplyRequest, s: AppState = Depends(state)) -> dict[str, Any]:
    svc = service(s)
    out = parse_reply(body.text, body.ids)
    if out["read"] == 0 and "| C" not in body.text and "|C" not in body.text:
        raise bad_request("Aucune ligne « | C123 | catégorie | gravité | problème | correction | » trouvée.",
                          "Collez toute la réponse de Copilot. Si Copilot n'a rien trouvé, il n'y a pas de tableau : c'est normal.")
    revisions = {c["id"]: c["revision"] for c in svc.snapshot().many(body.ids)}
    out["saved"] = svc.ai.save(out["findings"], revisions)
    out["findings"] = {str(k): v for k, v in out["findings"].items()}
    return out


def _complete_texts(s: AppState, snap, contents: list[dict[str, Any]]) -> None:
    """Textes encore coupés par Qvidian (extrait ~1000 caractères) : texte entier lu avant l'export, puis gardé dans
    l'instantané. Hors connexion, l'export part avec l'extrait et « texte_complet » à faux."""
    from concurrent.futures import ThreadPoolExecutor

    from ..qvidian.client import is_excerpt
    from ..qvidian.snapshot import full_text

    todo = [c for c in contents if is_excerpt(c)]
    if not todo:
        return
    svc = service(s)
    try:
        client = svc.client()
    except Exception:  # noqa: BLE001 - pas de connexion : export avec les extraits, signalés
        return
    if client is None:
        return
    with ThreadPoolExecutor(max_workers=max(1, min(8, svc.settings.concurrency)), thread_name_prefix="qvidian-full") as pool:
        done = [c for c, ok in zip(todo, pool.map(lambda c: full_text(client, c), todo)) if ok]
    if done:
        snap.upsert(done)


@router.post("/ai/export")
def ai_export(body: IdsRequest, s: AppState = Depends(state)):
    """Textes en JSON + prompt pour un chat (rendu attendu : Excel à onglets). Sans sélection : toute la bibliothèque
    active. Plusieurs parties si elle est grande : archive .zip, un JSON par partie, chacun avec le même prompt."""
    import io
    import json as _json
    import zipfile

    from fastapi.responses import Response

    from ..qvidian.ai import json_pack

    snap = service(s).snapshot()
    contents = snap.many(body.ids) if body.ids else [c for c in snap.all() if c.get("enabled", True)]
    if not contents:
        raise bad_request("Aucun texte à exporter.")
    _complete_texts(s, snap, contents)
    parts = json_pack(contents)
    stamp = date.today().isoformat()
    if len(parts) == 1:
        return Response(_json.dumps(parts[0], ensure_ascii=False, indent=1).encode("utf-8"), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="Qvidian_relecture_{stamp}.json"'})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k, p in enumerate(parts, 1):
            z.writestr(f"Qvidian_relecture_{stamp}_partie_{k}_sur_{len(parts)}.json", _json.dumps(p, ensure_ascii=False, indent=1))
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="Qvidian_relecture_{stamp}_{len(parts)}_parties.zip"'})


@router.get("/xp")
def xp_state(s: AppState = Depends(state)) -> dict[str, Any]:
    """Merge codes d'expérience : référentiel, état des codes dans Qvidian, propositions sur les textes (lecture seule)."""
    return _guard(service(s).xp_state)


@router.post("/xp/referential")
async def xp_referential(codes: UploadFile | None = File(None), years: UploadFile | None = File(None), s: AppState = Depends(state)) -> dict[str, Any]:
    """Classeur des codes (obligatoire la première fois) et classeur des années (facultatif, fait foi) ; gardés sur le poste."""
    svc = service(s)
    try:
        svc.xp_save_referential((codes.filename or "codes.xlsx", await codes.read()) if codes is not None else None,
                                (years.filename or "annees.xlsx", await years.read()) if years is not None else None)
    except FileNotFoundError as error:
        raise bad_request("Déposez d'abord le classeur des merge codes.") from error
    except Exception as error:  # noqa: BLE001 - classeur illisible
        raise bad_request(str(error)[:400], "1er champ : le classeur « Années d'expérience … pour Qvidian » (il porte les codes). "
                          "2e champ : le classeur « … pour PowerBI » (il porte les années). Votre référentiel précédent n'a pas été remplacé.") from error
    return _guard(svc.xp_state)


class XpValuesBody(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=400)
    password: str = ""


@router.post("/xp/values")
def xp_values(body: XpValuesBody, s: AppState = Depends(state), user: str = Depends(current_user)) -> dict[str, Any]:
    """Écrit la valeur du référentiel dans les merge codes choisis (mot de passe d'équipe)."""
    return _guard(service(s).xp_write_values, body.ids, body.password, user)


class XpTextBody(BaseModel):
    id: int
    keys: list[str] = Field(min_length=1, max_length=200)


@router.post("/xp/text-plan")
def xp_text_plan(body: XpTextBody, s: AppState = Depends(state)) -> dict[str, Any]:
    """Prévisualise la réécriture d'un texte avec les propositions cochées ; l'écriture passe par /bulk/apply."""
    return _guard(service(s).xp_text_plan, body.id, body.keys)


@router.get("/xp/plan")
def xp_plan(s: AppState = Depends(state)) -> dict[str, Any]:
    """Plan de modifications déposé : chaque ligne confrontée au texte actuel (prête, déjà faite, introuvable…)."""
    return _guard(service(s).xp_plan)


@router.get("/xp/plan-template.xlsx")
def xp_plan_template():
    from fastapi.responses import Response

    from ..qvidian.xpcodes import plan_template

    return Response(plan_template(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="Plan_modifications_Qvidian.xlsx"'})


@router.post("/xp/plan")
async def xp_plan_upload(file: UploadFile = File(...), s: AppState = Depends(state)) -> dict[str, Any]:
    svc = service(s)
    try:
        svc.xp_plan_save(file.filename or "plan.xlsx", await file.read())
    except Exception as error:  # noqa: BLE001 - classeur illisible ou colonnes absentes
        raise bad_request(str(error)[:300], "Le plan est un classeur Excel aux colonnes ID Qvidian, Texte à trouver, Texte de remplacement, Décision.") from error
    return _guard(svc.xp_plan)


class XpPlanPreviewBody(BaseModel):
    id: int


@router.post("/xp/plan/preview")
def xp_plan_preview(body: XpPlanPreviewBody, s: AppState = Depends(state)) -> dict[str, Any]:
    return _guard(service(s).xp_plan_preview, body.id)


class XpPlanApplyBody(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=300)
    password: str = ""
    force: bool = False


@router.post("/xp/plan/apply")
def xp_plan_apply(body: XpPlanApplyBody, s: AppState = Depends(state), user: str = Depends(current_user)) -> dict[str, Any]:
    """Écrit dans Qvidian les textes choisis du plan (mot de passe d'équipe ; chaque texte au journal, annulable)."""
    return _guard(service(s).xp_plan_apply, body.ids, body.password, body.force, user)


class AgentExportBody(BaseModel):
    path: str = Field("", max_length=600)
    mode: str = Field("bundles", pattern="^(texts|bundles)$")
    skill_path: str = Field("", max_length=600)
    include_expired: bool = True
    auto: bool = True
    run: bool = True


def _agent_export_state(s: AppState) -> dict[str, Any]:
    from ..qvidian.agent_export import INSTRUCTIONS, MAX_BUNDLES

    svc = service(s)
    return {**svc.agent_export.load(), "instructions": INSTRUCTIONS, "max_bundles": MAX_BUNDLES, "source": svc.mode}


@router.get("/agent-export")
def agent_export_get(s: AppState = Depends(state)) -> dict[str, Any]:
    """Réglages et dernier bilan de l'export vers le dossier de l'agent (Copilot), avec les consignes à lui donner."""
    return _agent_export_state(s)


@router.post("/agent-export")
def agent_export_post(body: AgentExportBody, s: AppState = Depends(state)) -> dict[str, Any]:
    """Enregistre les réglages puis met à jour le dossier (un Word par texte, ou 20 fichiers par thème)."""
    from pathlib import Path as _Path

    path = body.path.strip().strip('"')
    if path and not _Path(path).is_dir():
        raise bad_request("Ce dossier n'existe pas sur ce poste.", "Collez le chemin du dossier SharePoint synchronisé (clic droit dans l'Explorateur, « Copier en tant que chemin »).")
    skill_path = body.skill_path.strip().strip('"')
    if skill_path and not _Path(skill_path).is_dir():
        raise bad_request("Le dossier des skills n'existe pas sur ce poste.", "Collez le chemin du dossier où se trouvent les zips des skills.")
    svc = service(s)
    svc.agent_export.save({"path": path, "mode": body.mode, "skill_path": skill_path, "include_expired": body.include_expired, "auto": body.auto})
    if body.run and (path or skill_path):
        svc.export_for_agent()
    return _agent_export_state(s)


@router.post("/ai/import-xlsx")
async def ai_import_xlsx(files: list[UploadFile] = File(...), s: AppState = Depends(state)) -> dict[str, Any]:
    """Excel(s) rendu(s) par le chat : constats rangés sur chaque texte (carte des erreurs, Analyse IA)."""
    from ..qvidian.ai import parse_xlsx

    svc = service(s)
    known = {c["id"] for c in svc.snapshot().all()}
    total = {"read": 0, "unknown": [], "sheets": {}, "texts": 0}
    for f in files:
        try:
            out = parse_xlsx(await f.read(), known)
        except Exception as error:  # noqa: BLE001
            raise bad_request(f"{f.filename} : Excel illisible.", "Déposez le fichier .xlsx rendu par le chat.") from error
        revisions = {c["id"]: c["revision"] for c in svc.snapshot().many(list(out["findings"]))}
        svc.ai.save(out["findings"], revisions)
        total["read"] += out["read"]
        total["texts"] += len(out["findings"])
        total["unknown"] += out["unknown"]
        for k, v in out["sheets"].items():
            total["sheets"][k] = total["sheets"].get(k, 0) + v
    if total["read"] == 0:
        raise bad_request("Aucun constat lu dans l'Excel.", "Les onglets attendus : " + ", ".join(__import__("merlin.qvidian.ai", fromlist=["SHEETS"]).SHEETS)
                          + " ; colonnes : ID, Titre, Extrait concerné, Problème, Correction proposée, Gravité.")
    return total


class PlanRequest(BaseModel):
    ids: list[int] = Field(max_length=500)
    action: str
    params: dict[str, Any] = Field(default_factory=dict)


@router.post("/bulk/plan")
def bulk_plan(body: PlanRequest, s: AppState = Depends(state)) -> dict[str, Any]:
    """Prévisualisation (aucune écriture, pas de mot de passe)."""
    try:
        return service(s).plan(body.ids, body.action, body.params).public()
    except ValueError as error:
        raise bad_request("Valeur invalide.", str(error)) from error
    except QvidianError as error:
        raise bad_request(error.message, error.hint) from error


class ApplyRequest(BaseModel):
    plan_id: str
    password: str = Field(max_length=200)
    force: bool = False


@router.post("/bulk/apply")
def bulk_apply(body: ApplyRequest, s: AppState = Depends(state), user: str = Depends(current_user)) -> dict[str, Any]:
    return _guard(service(s).apply, body.plan_id, body.password, body.force, user)


@router.get("/journal")
def journal(s: AppState = Depends(state)) -> list[dict[str, Any]]:
    return list(reversed(service(s).journal.all()))[:50]


class UndoRequest(BaseModel):
    password: str = Field(max_length=200)


@router.post("/journal/{batch}/undo")
def undo(batch: str, body: UndoRequest, s: AppState = Depends(state), user: str = Depends(current_user)) -> dict[str, Any]:
    return _guard(service(s).undo, batch, body.password, user)


class ImportRequest(BaseModel):
    limit: int = Field(20, ge=1, le=200)


@router.post("/projects/import")
def import_projects(body: ImportRequest, s: AppState = Depends(state)) -> dict[str, Any]:
    """Documents des projets Qvidian (questionnaires déjà répondus) → anciens RFI du compléteur."""
    from ..rfi.precedents import get_index

    svc = service(s)
    if svc.mode == "demo" and s.data.mode != "mock":
        raise bad_request("Projets de démonstration : jamais mélangés aux vrais anciens RFI.",
                          "Connectez-vous à Qvidian pour importer les vrais projets.")
    return _guard(svc.import_projects, get_index(s.settings.data_dir / "rfi").store, body.limit)


__all__ = ["router", "service"]
