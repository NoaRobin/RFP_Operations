"""Export de la bibliothèque Qvidian vers un dossier lu par un agent (Copilot M365 : dossier SharePoint synchronisé).

Deux modes :
- « bundles » (défaut) : 20 fichiers Word au plus, de tailles voisines, par thème (gros thème coupé en plusieurs
  fichiers, petits thèmes réunis), chaque texte sous son propre titre. Pour un agent limité à 20 fichiers.
- « texts » : un fichier Word par texte, rangé par dossier Qvidian de premier niveau (si l'agent accepte un dossier
  entier comme une seule source).
Chaque texte porte en tête ses métadonnées (identifiant, statut, dates, niveau, fonds, utilisations) et les questions
de RFI auxquelles il a déjà répondu : c'est ce qui fait retrouver le bon texte à partir d'une question de client.

Incrémental : `_merlin_export.json` (dans le dossier) garde l'empreinte de chaque fichier ; seuls les fichiers dont le
contenu a changé sont réécrits (écriture atomique), et seuls des fichiers écrits par cet export sont retirés. Lecture
seule pour Qvidian ; rien d'autre n'est touché dans le dossier.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .levels import FundNames, classify, fund_folders

MANIFEST = "_merlin_export.json"
FORMAT = 1  # à augmenter si la présentation des fichiers change (tout est alors réécrit)
MAX_BUNDLES = 20
MODES = {"texts", "bundles", "skill"}

INSTRUCTIONS = """Tu es l'assistant de l'équipe RFP. Tes connaissances sont les réponses types de la bibliothèque Qvidian, \
tenues à jour automatiquement.
Chaque texte commence par une fiche : « Identifiant Qvidian », « Statut », « Dernière modification », « Niveau », \
« Fonds », « Utilisations », puis « Questions de RFI déjà posées » et la « Réponse ».

Règles :
1. Réponds uniquement à partir de ces textes. Si aucun ne répond, dis-le : n'invente jamais un chiffre, une date ou un nom.
2. Cite toujours l'identifiant Qvidian (ex. C1041) et la date de dernière modification de chaque texte utilisé.
3. Entre plusieurs textes proches, préfère le plus récent, puis le plus utilisé. Signale les contradictions.
4. Un texte au statut « expiré » ne se propose qu'en dernier recours, en le disant clairement.
5. Respecte le niveau : un texte « fonds » ou « part » ne vaut que pour le fonds ou la part cités dans sa fiche ; ne \
l'applique jamais à un autre fonds.
6. Réponds dans la langue de la question. Reprends le texte tel quel quand il convient ; sinon dis ce que tu as adapté.
7. Les chiffres (encours, performances, effectifs) datent de la dernière modification du texte : rappelle de les vérifier.
8. Ces fichiers SharePoint sont la bibliothèque du jour. Si un skill ou un autre fichier donne pour le même identifiant \
un texte plus ancien (« Dernière modification » antérieure), c'est le texte de ces fichiers qui fait foi."""


def _safe(name: str, limit: int) -> str:
    """Nom de fichier ou de dossier accepté par Windows, OneDrive et SharePoint, court (chemins longs)."""
    text = unicodedata.normalize("NFKC", str(name or ""))
    text = re.sub(r'[\\/:*?"<>|#%&{}~\x00-\x1f]+', " ", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text[:limit].rstrip(" .") or "Sans titre"


def _day(value: Any) -> str:
    return str(value or "")[:10]


def _is_expired(c: dict[str, Any], today: str) -> bool:
    return bool(c.get("expired")) or bool(_day(c.get("expires")) and _day(c.get("expires")) < today)


def _fiche(c: dict[str, Any], level, history: dict[str, Any] | None, today: str) -> list[tuple[str, str]]:
    public = level.public()
    rows = [("Identifiant Qvidian", f"C{c['id']}"),
            ("Statut", "expiré" if _is_expired(c, today) else "actif"),
            ("Dossier Qvidian", c.get("folder_path") or "—"),
            ("Langue", c.get("language") or "—"),
            ("Niveau", public["scope_label"]),
            ("Fonds", ", ".join(public["funds"]) or "—"),
            ("ISIN", ", ".join(public["isins"]) or "—"),
            ("Thèmes", ", ".join(public["theme_labels"]) or "—"),
            ("Dernière modification", _day(c.get("modified")) or "—"),
            ("Expire le", _day(c.get("expires")) or "—"),
            ("Utilisations", str(c.get("times_used") or 0)),
            ("Dernière utilisation", _day(c.get("last_used")) or "—")]
    if history and history.get("questions"):
        files = history.get("files") or 0
        count = files if isinstance(files, int) else len(files)
        rows.append(("Choisi dans d'anciens RFI", f"{count} fichier(s), dernier le {history.get('last') or '—'}"))
    return rows


def _entry(c: dict[str, Any], level, history: dict[str, Any] | None, today: str) -> dict[str, Any]:
    """Contenu d'un texte, indépendant du format : sert au fichier et à l'empreinte."""
    title = (c.get("title") or "").strip() or f"Texte {c['id']}"
    question = (c.get("question") or "").strip()
    asked = [q for q in (history or {}).get("questions", []) if q.strip()][:12]
    return {"id": c["id"], "title": title, "question": question if question and question != title else "",
            "fiche": _fiche(c, level, history, today), "asked": asked, "text": (c.get("text") or "").strip() or "(texte vide dans Qvidian)"}


def _digest(payload: Any) -> str:
    return hashlib.sha1(json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:20]


def _write_entry(doc, e: dict[str, Any], heading: int) -> None:
    doc.add_heading(f"C{e['id']} — {e['title']}", level=heading)
    if e["question"]:
        doc.add_paragraph(f"Question type : {e['question']}")
    for label, value in e["fiche"]:
        doc.add_paragraph(f"{label} : {value}")
    if e["asked"]:
        doc.add_heading("Questions de RFI déjà posées", level=heading + 1)
        for q in e["asked"]:
            doc.add_paragraph(q, style="List Bullet")
    doc.add_heading("Réponse", level=heading + 1)
    for block in re.split(r"\n\s*\n|\r\n\s*\r\n", e["text"]):
        if block.strip():
            doc.add_paragraph(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", block.strip()))


def _save(doc, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"~{target.stem[:40]}.tmp")
    doc.save(str(tmp))
    os.replace(tmp, target)  # écriture atomique : l'agent ne lit jamais un fichier à moitié écrit


def _plan_texts(entries: list[tuple[dict, dict]]) -> dict[str, dict[str, Any]]:
    """{chemin relatif: {"entries", "title"}} : un fichier par texte, rangé par dossier Qvidian de premier niveau."""
    plan = {}
    for c, e in entries:
        top = _safe((c.get("folder_path") or "").split(" / ")[0] or "Sans dossier", 40)
        plan[f"{top}/C{c['id']} - {_safe(e['title'], 60)}.docx"] = {"entries": [e], "title": None}
    return plan


def _plan_bundles(entries: list[tuple[dict, dict]], themes: dict[int, str]) -> dict[str, dict[str, Any]]:
    """20 fichiers Word au plus, de tailles voisines : les textes sont regroupés par thème ; un gros thème est coupé
    en plusieurs fichiers (textes d'un même dossier Qvidian gardés ensemble), les petits thèmes sont réunis dans
    « Autres thèmes ». Des fichiers équilibrés sont mieux fouillés par l'agent qu'un énorme fichier et dix-neuf petits."""
    groups: dict[str, list[tuple[dict, dict]]] = {}
    for c, e in entries:
        groups.setdefault(themes.get(c["id"]) or "Divers", []).append((c, e))
    size = lambda items: sum(len(e["text"]) + 400 for _, e in items)  # noqa: E731
    total = max(1, sum(size(g) for g in groups.values()))
    floor = total / MAX_BUNDLES / 4  # un thème plus petit qu'un quart de fichier moyen ne mérite pas son fichier
    small = [n for n in groups if n != "Autres thèmes" and size(groups[n]) < floor]
    while len(groups) > MAX_BUNDLES or (len(small) > 1):
        if not small:
            small = [min((n for n in groups if n != "Autres thèmes"), key=lambda n: size(groups[n]))]
        name = small.pop()
        groups.setdefault("Autres thèmes", []).extend(groups.pop(name))
    parts = {name: 1 for name in groups}
    while sum(parts.values()) < MAX_BUNDLES:  # les fichiers restants vont aux thèmes les plus lourds
        name = max(groups, key=lambda n: size(groups[n]) / parts[n])
        if size(groups[name]) / parts[name] <= total / MAX_BUNDLES or len(groups[name]) <= parts[name]:
            break
        parts[name] += 1
    plan: dict[str, dict[str, Any]] = {}
    for name, items in groups.items():
        items.sort(key=lambda ce: ((ce[0].get("folder_path") or "").lower(), ce[0]["id"]))
        k, target, chunks, current = parts[name], size(items) / parts[name], [[]], 0
        for c, e in items:
            if current >= target and len(chunks) < k:
                chunks.append([])
                current = 0
            chunks[-1].append(e)
            current += len(e["text"]) + 400
        for i, chunk in enumerate(chunks, 1):
            suffix = f" ({i} sur {len(chunks)})" if len(chunks) > 1 else ""
            plan[f"Qvidian - {_safe(name, 60)}{suffix}.docx"] = {"entries": chunk, "title": f"Réponses types Qvidian — {name}{suffix}"}
    return plan


# ============================================================== mode « skill » : bibliotheque.json.gz des skills de l'agent
SKILL_DATA = "donnees/bibliotheque.json.gz"
SKILL_FIELDS = ["id", "titre", "fonds", "part", "langue", "theme", "fichier", "maj", "utilisations", "archive", "alertes", "questions_clients", "texte"]
MAX_DROP = 0.2  # au-delà de 20 % de fiches retirées d'un coup, l'export refuse (instantané incomplet, démo, mauvais dossier)
_LANG = {"fr": "FR", "en": "EN", "an": "EN", "it": "IT", "es": "ES", "de": "DE", "al": "DE"}


def _squash(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _gz_json(records: list[dict[str, Any]]) -> bytes:
    import gzip
    import io

    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as z:  # mtime fixe : même contenu, mêmes octets
        z.write(json.dumps(records, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return buf.getvalue()


def _read_gz_json(raw: bytes) -> list[dict[str, Any]]:
    import gzip

    data = json.loads(gzip.decompress(raw).decode("utf-8"))
    if not isinstance(data, list) or any(not isinstance(r, dict) or not isinstance(r.get("id"), int) for r in data):
        raise ValueError("bibliotheque.json.gz : une liste de fiches avec un « id » entier est attendue.")
    return data


def _skill_targets(folder: Path) -> list[dict[str, Any]]:
    """Skills trouvés dans le dossier : zips contenant …/donnees/bibliotheque.json.gz, ou dossiers de skill décompressés."""
    import zipfile

    found = []
    for z in sorted(folder.glob("*.zip")):
        try:
            with zipfile.ZipFile(z) as zf:
                entry = next((n for n in zf.namelist() if n.replace("\\", "/").endswith(SKILL_DATA)), None)
                if entry:
                    found.append({"kind": "zip", "path": z, "entry": entry, "raw": zf.read(entry)})
        except (zipfile.BadZipFile, OSError):
            continue
    for f in sorted(folder.rglob("bibliotheque.json.gz")):
        if f.parent.name == "donnees" and "sauvegarde" not in f.parts:
            found.append({"kind": "file", "path": f, "raw": f.read_bytes()})
    return found


def _learn(pairs: list[tuple[str, str]]) -> dict[str, str]:
    """Valeur de l'app → valeur la plus fréquente du fichier existant (ses conventions priment : « FR », noms de thèmes…)."""
    counts: dict[str, dict[str, int]] = {}
    for mine, theirs in pairs:
        if mine:
            counts.setdefault(mine, {})[theirs] = counts.setdefault(mine, {}).get(theirs, 0) + 1
    return {mine: max(seen, key=seen.get) for mine, seen in counts.items()}


def _date_like(sample: str, iso: str) -> str:
    """Date ISO de l'app écrite comme dans le fichier existant (jj/mm/aaaa ou aaaa-mm-jj)."""
    if not iso:
        return ""
    if re.fullmatch(r"\d{2}/\d{2}/\d{4}.*", sample or ""):
        return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"
    return iso[:10]


def export_skill(contents: list[dict[str, Any]], folder: Path, source: str, include_expired: bool = True,
                 history: dict[int, dict[str, Any]] | None = None, today: str | None = None, force: bool = False) -> dict[str, Any]:
    """Met à jour donnees/bibliotheque.json.gz dans chaque skill du dossier (zips ou dossiers), au format existant.

    Le fichier actuel sert de modèle : champs inconnus conservés, conventions apprises sur les fiches communes (langue,
    thème, fonds, fichier, format de date). Fiche inchangée : gardée telle quelle (seules les utilisations et les
    questions clients bougent). Fiche modifiée dans Qvidian : texte, titre, date mis à jour, alertes vidées (elles
    portaient sur l'ancien texte). Fiche absente de Qvidian : retirée. Les zips d'origine sont sauvegardés une fois."""
    import zipfile

    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"Dossier introuvable : {folder}")
    today = today or date.today().isoformat()
    history = history or {}
    targets = _skill_targets(folder)
    base = _read_gz_json(targets[0]["raw"]) if targets else []
    old = {r["id"]: r for r in base}
    kept = [c for c in contents if include_expired or not _is_expired(c, today)]
    funds = FundNames(fund_folders([c.get("folder_path") or "" for c in contents]))
    levels = {c["id"]: classify(c.get("title") or "", c.get("text") or "", c.get("folder_path") or "", funds, c.get("question") or "").public()
              for c in kept}
    mine = {c["id"]: {"langue": (c.get("language") or "").strip().lower(), "theme": (levels[c["id"]]["theme_labels"] or [""])[0],
                      "fonds": (levels[c["id"]]["funds"] or [""])[0], "fichier": c.get("folder_path") or ""} for c in kept}
    common = [i for i in mine if i in old]
    maps = {f: _learn([(mine[i][f], str(old[i].get(f) or "")) for i in common]) for f in ("langue", "theme", "fonds", "fichier")}
    date_sample = next((str(r.get("maj")) for r in base if r.get("maj")), "")
    plain_questions = all(isinstance(q, str) for r in base for q in (r.get("questions_clients") or []))
    extra = [k for k in (base[0] if base else {}) if k not in SKILL_FIELDS]

    dropped = [i for i in old if i not in mine]
    if base and len(dropped) > MAX_DROP * len(base) and not force:
        raise ValueError(f"{len(dropped)} fiches sur {len(base)} disparaîtraient du skill : l'export est annulé. "
                         "Vérifiez que Qvidian est connecté et synchronisé (pas la démonstration), et que le dossier est le bon.")

    records, added, updated, same = [], 0, 0, 0
    for c in kept:
        i, m, prev = c["id"], mine[c["id"]], old.get(c["id"])
        archived = (not c.get("enabled", True)) or _is_expired(c, today)
        asked = [q for q in (history.get(i) or {}).get("questions", []) if isinstance(q, str) and q.strip()] if plain_questions else []
        text = (c.get("text") or "").strip()
        if prev is None:
            added += 1
            lang = maps["langue"].get(m["langue"]) or _LANG.get(m["langue"][:2], m["langue"].upper()[:2])
            rec = {"id": i, "titre": (c.get("title") or "").strip(), "fonds": maps["fonds"].get(m["fonds"], m["fonds"]),
                   "part": ", ".join(levels[i]["isins"]), "langue": lang, "theme": maps["theme"].get(m["theme"], m["theme"]),
                   "fichier": maps["fichier"].get(m["fichier"], m["fichier"]), "maj": _date_like(date_sample, _day(c.get("modified"))),
                   "utilisations": int(c.get("times_used") or 0), "archive": archived, "alertes": [], "questions_clients": asked[:12],
                   "texte": text, **{k: (type(base[0][k])() if base else "") for k in extra}}
        else:
            rec = dict(prev)  # champs inconnus et conventions du fichier conservés
            changed = _squash(prev.get("texte")) != _squash(text) and bool(text)
            if changed:
                updated += 1
                rec.update(titre=(c.get("title") or "").strip() or prev.get("titre", ""), texte=text, alertes=[],
                           maj=_date_like(date_sample, _day(c.get("modified"))) or prev.get("maj", ""), archive=archived)
            else:
                same += 1
                rec["archive"] = bool(prev.get("archive")) or archived
            rec["utilisations"] = max(int(prev.get("utilisations") or 0), int(c.get("times_used") or 0))
            if plain_questions:
                seen = {_squash(q).lower() for q in prev.get("questions_clients") or []}
                rec["questions_clients"] = list(prev.get("questions_clients") or []) + [q for q in asked if _squash(q).lower() not in seen][:12]
        records.append(rec)
    records.sort(key=lambda r: r["id"])
    payload = _gz_json(records)

    written = 0
    if not targets:  # premier export, aucun skill dans le dossier : le fichier seul, à placer dans donnees/
        target = folder / "bibliotheque.json.gz"
        if not target.exists() or target.read_bytes() != payload:
            tmp = target.with_name("~bibliotheque.tmp")
            tmp.write_bytes(payload)
            os.replace(tmp, target)
            written = 1
    for t in targets:
        if t["raw"] == payload:
            continue
        backup = folder / "sauvegarde" / t["path"].relative_to(folder)
        if not backup.exists():  # l'original est gardé une fois, jamais écrasé ensuite
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.write_bytes(t["path"].read_bytes())
        tmp = t["path"].with_name(f"~{t['path'].stem[:40]}.tmp")
        if t["kind"] == "file":
            tmp.write_bytes(payload)
        else:
            with zipfile.ZipFile(t["path"]) as src, zipfile.ZipFile(tmp, "w") as dst:
                for info in src.infolist():
                    dst.writestr(info, payload if info.filename == t["entry"] else src.read(info.filename),
                                 compress_type=zipfile.ZIP_STORED if info.filename == t["entry"] else info.compress_type)
        os.replace(tmp, t["path"])
        written += 1
    return {"at": datetime.now().isoformat(timespec="seconds"), "mode": "skill", "source": source, "texts": len(records),
            "files": len(targets), "written": written, "unchanged": same, "removed": len(dropped), "added": added, "updated": updated,
            "expired": sum(1 for r in records if r.get("archive")), "skills": [t["path"].name if t["kind"] == "zip" else t["path"].parent.parent.name for t in targets],
            "kept_fields": extra, "questions_added": plain_questions}


def _load_manifest(folder: Path) -> dict[str, Any]:
    try:
        data = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def export(contents: list[dict[str, Any]], folder: Path, source: str, mode: str = "bundles", include_expired: bool = True,
           history: dict[int, dict[str, Any]] | None = None, today: str | None = None) -> dict[str, Any]:
    """Écrit (ou met à jour) le dossier de l'agent. Renvoie le bilan : écrits, inchangés, retirés."""
    from docx import Document

    if mode not in MODES:
        raise ValueError(f"mode inconnu : {mode}")
    if mode == "skill":
        return export_skill(contents, folder, source, include_expired, history, today)
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"Dossier introuvable : {folder}")
    today = today or date.today().isoformat()
    history = history or {}
    kept = [c for c in contents if c.get("enabled", True) and (include_expired or not _is_expired(c, today))]
    funds = FundNames(fund_folders([c.get("folder_path") or "" for c in contents]))
    entries, themes = [], {}
    for c in kept:
        level = classify(c.get("title") or "", c.get("text") or "", c.get("folder_path") or "", funds, c.get("question") or "")
        labels = level.public()["theme_labels"]
        themes[c["id"]] = labels[0] if labels else ""
        entries.append((c, _entry(c, level, history.get(c["id"]), today)))
    plan = _plan_texts(entries) if mode == "texts" else _plan_bundles(entries, themes)

    manifest = _load_manifest(folder)
    same_series = manifest.get("source") == source and manifest.get("mode") == mode and manifest.get("format") == FORMAT
    known: dict[str, str] = manifest.get("files", {}) if isinstance(manifest.get("files"), dict) else {}
    written, unchanged, files = 0, 0, {}
    for rel, item in plan.items():
        digest = _digest(item)
        files[rel] = digest
        target = folder / rel
        if same_series and known.get(rel) == digest and target.exists():
            unchanged += 1
            continue
        doc = Document()
        if item["title"]:
            doc.add_heading(item["title"], level=0)
            doc.add_paragraph(f"{len(item['entries'])} texte(s) · mis à jour le {today}")
        for e in item["entries"]:
            _write_entry(doc, e, 1)
        _save(doc, target)
        written += 1
    removed = 0
    for rel in known:  # seulement des fichiers écrits par un export précédent
        if rel not in files and re.fullmatch(r"[^/\\]+(/[^/\\]+)?\.docx", rel):
            try:
                (folder / rel).unlink()
                removed += 1
            except OSError:
                pass
    for sub in {Path(rel).parent for rel in known if "/" in rel}:
        try:
            (folder / sub).rmdir()  # dossier vidé par l'export : retiré ; non vide : laissé
        except OSError:
            pass
    now = datetime.now().isoformat(timespec="seconds")
    result = {"at": now, "mode": mode, "source": source, "texts": len(kept), "files": len(files), "written": written,
              "unchanged": unchanged, "removed": removed, "expired": sum(_is_expired(c, today) for c in kept)}
    tmp = folder / f"~{MANIFEST}.tmp"
    tmp.write_text(json.dumps({"source": source, "mode": mode, "format": FORMAT, "last": result, "files": files}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, folder / MANIFEST)
    return result


class AgentExportConfig:
    """Réglages mémorisés sur le poste (data/qvidian/agent_export.json, jamais committé)."""

    DEFAULT = {"path": "", "mode": "bundles", "skill_path": "", "include_expired": True, "auto": True, "last": None,
               "last_skill": None, "error": None}

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, Any]:
        try:
            data = {**self.DEFAULT, **json.loads(self.path.read_text(encoding="utf-8"))}
            if data["mode"] == "skill":  # ancien réglage : le dossier des zips devient le réglage avancé
                data.update(skill_path=data["skill_path"] or data["path"], path="", mode="bundles")
            return data
        except (OSError, ValueError):
            return dict(self.DEFAULT)

    def save(self, values: dict[str, Any]) -> dict[str, Any]:
        data = {**self.load(), **{k: v for k, v in values.items() if k in self.DEFAULT}}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)
        return data
