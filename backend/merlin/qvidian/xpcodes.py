"""Merge codes d'expérience (<<XPINDUS_…>> années dans l'industrie, <<XPSDG_…>> années dans la société).

Trois contrôles, à partir du référentiel de l'équipe (deux classeurs déposés dans l'app, gardés sous data/qvidian/xp/,
jamais committés : ils portent des noms de collaborateurs) :
1. référentiel : le classeur « codes » (Nom, Merge code Exp Industrie / Société) et, s'il est fourni, le classeur
   « années » qui fait foi pour les nombres d'années ; rapprochement par le nom, écarts listés ;
2. valeurs dans Qvidian : chaque code doit exister (mergeCodeGetList), être « Auto-Evaluate » et porter une seule
   valeur, celle du référentiel (dropDownItemsGetList). L'API sait écrire une valeur (dropDownItemsSaveList) et en
   retirer une (dropDownItemDelete) ; elle ne sait pas créer un merge code : cela se fait dans l'écran Qvidian ;
3. textes : années écrites en dur près du nom d'une personne (à remplacer par son code), code du mauvais type, code
   loin de sa personne. Ce sont des propositions à relire : une moyenne d'équipe ou la durée d'un ancien poste
   ressemblent à une expérience. Rien n'est écrit sans choix explicite, prévisualisation et mot de passe.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

CODE_RE = re.compile(r"XP(?:INDUS|SDG)_\w*")
TOKEN_RE = re.compile(r"(?:<|&lt;){1,2}(XP(?:INDUS|SDG)_\w*)(?:>|&gt;){1,2}")
UNITS = r"ans|années|years?|anni"
YEARS = re.compile(rf"(?<!\d)(\d{{1,2}})(\s*(?:{UNITS})\b)")
# « Société » = la maison elle-même, jamais une autre entreprise citée dans un parcours (« Société Générale », « joined X »)
SOC = re.compile(r"(?:dans|au sein de) (?:la|notre) soci[ée]t[ée]|in (?:the |our )?(?:firm|company)|with (?:the|our) (?:firm|company)|"
                 r"rothschild|r\s?&\s?co|anciennet|tenure|nella societ[àa]|in azienda", re.I)
IND = re.compile(r"industrie|industry|exp[ée]rience|m[ée]tier|secteur|settore|esperienza", re.I)
# Ce qui ressemble à une expérience sans en être une : moyenne ou total d'équipe, durée d'un ancien poste, valeur approchée
DOUBT = re.compile(r"average|moyenne|\bmedia\b|spen[dt]|pass[ée]|trascors|pendant|durant|\bfor\s+$|\bafter\b|\bapr[èe]s\b|\bdopo\b|"
                   r"previously|auparavant|precedente|before joining|avant de rejoindre|\bthen\b|\bpuis\b|\bpoi\b|"
                   r"who have|they have|\bont\b|hanno|\bteam\b|[ée]quipe|\bover\b|plus de|oltre|more than|pr[èe]s de|nearly|environ", re.I)
EXPERIENCE_AFTER = re.compile(r"^.{0,3}(?:of |d['’]|di )?(?:exp[ée]rience|esperienza)|^.{0,12}(?:financial industry|industrie financi)", re.I)
LABEL = {"indus": "Industrie", "sdg": "Société"}
WINDOW = 220


def _n(text: Any) -> str:
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", plain).strip().lower()


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _complete(code: str) -> bool:
    return bool(code) and bool(re.fullmatch(r"XP(?:INDUS|SDG)_\w+", code))


def _rows(path: Path) -> list[dict[str, str]]:
    """Feuille « Data » d'un classeur de référentiel : une ligne par personne, colonnes reconnues par leur en-tête."""
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True, read_only=True)
    ws = wb["Data"] if "Data" in wb.sheetnames else wb[wb.sheetnames[0]]
    rows = ws.iter_rows(values_only=True)
    header = [_n(h) for h in next(rows, [])]

    def col(*words: str) -> int | None:
        return next((i for i, h in enumerate(header) if all(w in h for w in words)), None)

    cols = {"name": col("nom"), "team": col("equipe"), "indus": col("merge", "industrie"), "sdg": col("merge", "societe"),
            "yi": col("nombre", "experience"), "ys": col("nombre", "societe")}
    if cols["name"] is None:
        raise ValueError(f"{path.name} : colonne « Nom » introuvable dans la feuille « {ws.title} ».")
    out = []
    for r in rows:
        if not r or cols["name"] >= len(r) or not r[cols["name"]]:
            continue
        out.append({k: (_cell(r[i]) if i is not None and i < len(r) else "") for k, i in cols.items()})
    wb.close()
    return out


def read_referential(codes: Path, years: Path | None = None) -> dict[str, Any]:
    """Personnes (nom, équipe, codes, années) : codes du premier classeur, années du second s'il est fourni."""
    people = [dict(p) for p in _rows(codes)]
    if not any(p["indus"] or p["sdg"] for p in people):
        raise ValueError("Le classeur déposé comme « classeur des merge codes » ne contient pas de merge codes : il lui faut les colonnes "
                         "« Merge code (Exp Industrie) » et « Merge code (Exp Société) ». C'est le fichier « … pour Qvidian », pas celui du Power BI.")
    gaps: list[dict[str, str]] = []
    if years is not None:
        by_name = {_n(y["name"]): y for y in _rows(years)}
        seen = set()
        for p in people:
            y = by_name.get(_n(p["name"]))
            if y is None:
                gaps.append({"name": p["name"], "kind": "absent du classeur des années (années du classeur des codes gardées)", "detail": ""})
                continue
            seen.add(_n(p["name"]))
            if (p["yi"], p["ys"]) != (y["yi"], y["ys"]):
                gaps.append({"name": p["name"], "kind": "années différentes entre les deux classeurs (classeur des années retenu)",
                             "detail": f"industrie {p['yi'] or '—'} → {y['yi'] or '—'} · société {p['ys'] or '—'} → {y['ys'] or '—'}"})
            p.update(yi=y["yi"], ys=y["ys"], team=y["team"] or p["team"])
        for key, y in by_name.items():
            if key not in seen:
                gaps.append({"name": y["name"], "kind": "dans le classeur des années, sans merge code", "detail": ""})
                people.append({**y, "indus": "", "sdg": ""})
    for p in people:
        for k in ("indus", "sdg"):
            if p[k] and not _complete(p[k]):
                gaps.append({"name": p["name"], "kind": f"code {LABEL[k]} incomplet dans le référentiel", "detail": p[k]})
    return {"people": people, "gaps": gaps}


# ---------------------------------------------------------------------------- valeurs des codes dans Qvidian
def check_codes(people: list[dict[str, str]], codes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Une ligne par code attendu (et par code XP de Qvidian sans personne) : état, valeur actuelle, valeur attendue."""
    by_code = {c["code"].lower(): c for c in codes}
    rows, used = [], set()
    for p in people:
        for k, years in (("indus", p["yi"]), ("sdg", p["ys"])):
            code = p[k]
            base = {"person": p["name"], "team": p.get("team", ""), "kind": LABEL[k], "code": code, "expected": years, "id": None,
                    "current": [], "note": ""}
            if not _complete(code):
                rows.append({**base, "status": "ref", "label": "Code manquant ou incomplet dans le référentiel"})
                continue
            q = by_code.get(code.lower())
            if q is None:
                rows.append({**base, "status": "create", "label": "À créer dans Qvidian (Create merge code)"})
                continue
            used.add(code.lower())
            notes = []
            if q["code"] != code:
                notes.append(f"écrit « {q['code']} » dans Qvidian")
            if not q.get("auto"):
                notes.append("« Auto-Evaluate » décoché")
            base.update(id=q["id"], current=list(q.get("values") or []), note=" · ".join(notes))
            if not years:
                rows.append({**base, "status": "ref", "label": "Nombre d'années absent du référentiel"})
            elif base["current"] == [years]:
                rows.append({**base, "status": "ok", "label": "À jour"})
            else:
                rows.append({**base, "status": "update", "label": "Valeur à mettre à jour" if base["current"] else "Aucune valeur dans Qvidian"})
    for c in codes:
        if CODE_RE.fullmatch(c["code"]) and c["code"].lower() not in used:
            rows.append({"person": "", "team": "", "kind": "Industrie" if "INDUS" in c["code"].upper() else "Société", "code": c["code"],
                         "expected": "", "id": c["id"], "current": list(c.get("values") or []), "note": c.get("description") or "",
                         "status": "orphan", "label": "Dans Qvidian, personne absente du référentiel"})
    order = {"update": 0, "create": 1, "ref": 2, "orphan": 3, "ok": 4}
    rows.sort(key=lambda r: (order[r["status"]], _n(r["person"]), r["kind"]))
    return rows


def write_value(client, code_id: int, value: str) -> dict[str, Any]:
    """Écrit la valeur d'un code puis ne laisse qu'elle : anciennes valeurs retirées seulement une fois la nouvelle relue."""
    before = client.dropdown_values(code_id)
    client.save_dropdown(code_id, [value])
    middle = client.dropdown_values(code_id)
    if not any(v["text"] == value for v in middle):
        return {"ok": False, "before": [v["text"] for v in before], "after": [v["text"] for v in middle],
                "error": "la nouvelle valeur n'apparaît pas après l'écriture : rien n'a été retiré"}
    keep = next(v for v in reversed(middle) if v["text"] == value)
    for v in middle:
        if v is not keep:
            client.delete_dropdown(code_id, v)
    after = [v["text"] for v in client.dropdown_values(code_id)]
    return {"ok": after == [value], "before": [v["text"] for v in before], "after": after,
            "error": "" if after == [value] else "il reste plusieurs valeurs : à vérifier dans Qvidian"}


# ---------------------------------------------------------------------------- textes de la bibliothèque
def _excerpt(text: str, a: int, b: int, replacement: str | None = None) -> str:
    middle = replacement if replacement is not None else text[a:b]
    return re.sub(r"\s+", " ", f"{text[max(0, a - 70):a]}【{middle}】{text[b:b + 50]}")


def scan_library(contents: list[dict[str, Any]], people: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Propositions par texte actif. `fix` dit comment l'appliquer (None : à faire à la main)."""
    owner = {p[k]: (p, k) for p in people for k in ("indus", "sdg") if _complete(p[k])}
    out: list[dict[str, Any]] = []
    for c in contents:
        if not c.get("enabled", True) or c.get("expired"):
            continue
        t = c.get("text") or ""
        if not t:
            continue
        base = {"id": c["id"], "title": (c.get("title") or "")[:120], "uses": int(c.get("times_used") or 0),
                "folder": c.get("folder_path") or "", "inline": bool(c.get("inline_edit"))}

        def add(key: str, person: str, kind: str, confidence: str, a: int, b: int, after: str | None, fix: dict | None) -> None:
            out.append({**base, "key": f"{c['id']}:{key}", "person": person, "kind": kind, "confidence": confidence,
                        "before": _excerpt(t, a, b), "after": _excerpt(t, a, b, after) if after is not None else "", "fix": fix})

        seen_codes: dict[str, int] = {}
        for m in TOKEN_RE.finditer(t):
            code = m.group(1)
            nth = seen_codes[code] = seen_codes.get(code, -1) + 1
            if not re.fullmatch(r"<<XP\w+>>", m.group(0)):
                add(f"c{m.start()}", "", "Chevrons abîmés autour du code", "à faire à la main", m.start(), m.end(), f"<<{code}>>", None)
                continue
            if code not in owner:
                add(f"c{m.start()}", "", "Code absent du référentiel", "à trancher", m.start(), m.end(), None, None)
                continue
            p, k = owner[code]
            near = t[max(0, m.start() - 60):m.end() + 60]
            s, i = bool(SOC.search(near)), bool(IND.search(near))
            other = "sdg" if k == "indus" else "indus"
            if (k == "indus" and s and not i) or (k == "sdg" and i and not s):
                good = p[other] if _complete(p[other]) else ""
                add(f"c{m.start()}", p["name"], f"Mauvais type : code {LABEL[k]} dans une phrase {LABEL[other]}", "à vérifier", m.start(), m.end(),
                    f"<<{good}>>" if good else None, {"type": "code", "old": code, "new": good, "nth": nth} if good else None)
            around = _n(t[max(0, m.start() - 300):m.end() + 80])
            if _n(p["name"].split()[-1]) not in around and _n(p["name"].split()[0]) not in around:
                add(f"l{m.start()}", p["name"], "Code loin du nom de sa personne (mal placé ?)", "à faire à la main", m.start(), m.end(), None, None)

        names = sorted(((m.start(), m.end(), p) for p in people if p["name"] for m in re.finditer(re.escape(p["name"]), t)), key=lambda x: x[0])
        counts: dict[str, int] = {}
        for n, (a, b, p) in enumerate(names):
            name_nth = counts[p["name"]] = counts.get(p["name"], -1) + 1
            end = min(b + WINDOW, names[n + 1][0] if n + 1 < len(names) else len(t))
            for year_nth, y in enumerate(YEARS.finditer(t, b, end)):
                near = t[max(b, y.start() - 45):y.end() + 45]
                s, i = bool(SOC.search(near)), bool(IND.search(near))
                value = y.group(1)
                if not (s or i) and value not in (p["yi"], p["ys"]):
                    continue  # « 5 ans » sans rapport avec l'expérience (horizon de placement…)
                k = ("sdg" if s and not i else "indus" if i and not s else "sdg" if value == p["ys"] != p["yi"]
                     else "indus" if value == p["yi"] != p["ys"] else None)
                key = f"y{y.start()}"
                if k is None:
                    add(key, p["name"], "Années en dur : Industrie ou Société ?", "à trancher", y.start(), y.end(), None, None)
                    continue
                target, code = (p["yi"] if k == "indus" else p["ys"]), (p[k] if _complete(p[k]) else "")
                kind = (f"Années en dur, valeur fausse ({value} au lieu de {target or '?'})" if value != target else "Années en dur, valeur juste") + f" · {LABEL[k]}"
                between = t[b:y.start()]
                sure = (s != i and target.isdigit() and abs(int(value) - int(target)) <= 2  # un écart plus grand : sans doute autre chose
                        and not DOUBT.search(t[max(b, y.start() - 60):y.start()])
                        and not re.search(r"[.;:!?]\s", between)  # la phrase du nom s'est terminée avant le nombre
                        and (k == "sdg" or EXPERIENCE_AFTER.search(t[y.end():y.end() + 40])))
                confidence = "sûr" if sure else "à vérifier"
                if target == "0":
                    add(key, p["name"], kind, "à trancher", y.start(), y.end(), None, None)
                elif not code:
                    add(key, p["name"], kind + " · code manquant", "à trancher", y.start(), y.end(), None, None)
                else:
                    add(key, p["name"], kind, confidence, y.start(), y.end(), f"<<{code}>>{y.group(2)}",
                        {"type": "years", "name": p["name"], "name_nth": name_nth, "year_nth": year_nth, "value": value, "code": code})
    order = {"sûr": 0, "à vérifier": 1, "à trancher": 2, "à faire à la main": 3}
    out.sort(key=lambda r: (-r["uses"], r["id"], order[r["confidence"]]))
    return out


def apply_fixes(raw: str, fixes: list[dict[str, Any]]) -> tuple[str, int]:
    """Applique des corrections au texte brut (HTML ou non) ; renvoie (texte, nombre de corrections non retrouvées).
    En HTML, un code s'écrit &lt;&lt;CODE&gt;&gt; et des balises ou espaces insécables peuvent séparer nombre et unité."""
    html = bool(re.search(r"</(p|div|span|li|td|b|i|strong|em)>|<br\s*/?>", raw or "", re.I))
    opening, closing = ("&lt;&lt;", "&gt;&gt;") if html else ("<<", ">>")
    gap = r"(?:\s|&nbsp;| |<[^>]+>)*"
    edits: list[tuple[int, int, str]] = []
    missed = 0
    for fix in fixes:
        if fix["type"] == "code":
            hits = [m for m in re.finditer(re.escape(fix["old"]) + r"(?!\w)", raw)]
            if fix["nth"] < len(hits):
                edits.append((hits[fix["nth"]].start(), hits[fix["nth"]].end(), fix["new"]))
            else:
                missed += 1
            continue
        names = [m for m in re.finditer(re.escape(fix["name"]).replace(r"\ ", r"(?:\s|&nbsp;|\u00a0)+"), raw)]
        if fix["name_nth"] >= len(names):
            missed += 1
            continue
        start = names[fix["name_nth"]].end()
        years = [m for m in re.finditer(rf"(?<!\d)(\d{{1,2}})(?={gap}(?:{UNITS})\b)", raw[start:start + WINDOW * 6])]
        hit = years[fix["year_nth"]] if fix["year_nth"] < len(years) else None
        if hit is None or hit.group(1) != fix["value"]:
            missed += 1
            continue
        edits.append((start + hit.start(1), start + hit.end(1), f"{opening}{fix['code']}{closing}"))
    for a, b, new in sorted(set(edits), reverse=True):
        raw = raw[:a] + new + raw[b:]
    return raw, missed




# ---------------------------------------------------------------------------- plan de modifications (fichier standard)
# Une ligne = un remplacement exact dans un texte : l'app ne devine rien, elle applique ce que le fichier dit, là où il
# le dit. Le fichier vient d'une relecture (IA ou humaine) ; il vaut pour n'importe quel merge code, pas seulement
# l'expérience. Colonnes reconnues par leur en-tête, dans n'importe quel ordre.
PLAN_COLUMNS = ["ID Qvidian", "Titre", "Texte à trouver", "Texte de remplacement", "Merge code", "Motif", "Décision"]
PLAN_NOTICE = [
    "Une ligne = un remplacement dans un texte Qvidian.",
    "« ID Qvidian » : l'identifiant du texte (nombre).",
    "« Texte à trouver » : le passage tel qu'il est écrit dans le texte, avec assez de mots autour pour n'exister qu'une seule fois.",
    "« Texte de remplacement » : le même passage, corrigé (par exemple le nombre remplacé par <<CODE>>).",
    "« Merge code » : le ou les codes posés, pour information (l'app signale un code qui n'existe pas encore dans Qvidian).",
    "« Décision » : OK pour appliquer ; toute autre valeur (ou vide) laisse la ligne de côté.",
    "L'app n'applique une ligne que si le passage est retrouvé une seule fois dans le texte actuel ; sinon elle le dit.",
]
_GAP = r"(?:\s|&nbsp;| |<[^>]+>)+"


def plan_template() -> bytes:
    import io

    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Plan"
    ws.append(PLAN_COLUMNS)
    for c in ws[1]:
        c.font = Font(bold=True)
    for col, width in zip("ABCDEFG", [12, 40, 70, 70, 24, 40, 12]):
        ws.column_dimensions[col].width = width
    notice = wb.create_sheet("Notice")
    for line in PLAN_NOTICE:
        notice.append([line])
    notice.column_dimensions["A"].width = 130
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def read_plan(path: Path) -> list[dict[str, Any]]:
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True, read_only=True)
    ws = wb["Plan"] if "Plan" in wb.sheetnames else wb[wb.sheetnames[0]]
    rows = ws.iter_rows(values_only=True)
    header = [_n(h) for h in next(rows, [])]

    def col(*words: str) -> int | None:
        return next((i for i, h in enumerate(header) if all(w in h for w in words)), None)

    cols = {"id": col("id"), "title": col("titre"), "find": col("trouver"), "replace": col("remplacement"), "code": col("merge"),
            "reason": col("motif"), "decision": col("decision")}
    missing = [name for name, key in (("ID Qvidian", "id"), ("Texte à trouver", "find"), ("Texte de remplacement", "replace")) if cols[key] is None]
    if missing:
        raise ValueError(f"Colonne(s) manquante(s) dans le plan : {', '.join(missing)}. Téléchargez le modèle depuis la page.")
    out = []
    for n, r in enumerate(rows, start=2):
        get = lambda k: (r[cols[k]] if cols[k] is not None and cols[k] < len(r) else None)  # noqa: E731
        raw_id = re.sub(r"\D", "", _cell(get("id")))
        find, replace = str(get("find") or "").strip(), str(get("replace") or "").strip()
        if not raw_id or not find:
            continue
        decision = _n(get("decision")) if cols["decision"] is not None else "ok"
        out.append({"row": n, "id": int(raw_id), "title": _cell(get("title")), "find": find, "replace": replace, "code": _cell(get("code")),
                    "reason": _cell(get("reason")), "accepted": decision in {"ok", "oui", "yes", "x", "1"}})
    wb.close()
    return out


def _flex(text: str, html: bool) -> str:
    """Motif souple : espaces, espaces insécables et balises équivalents ; en HTML, < > & aussi sous forme d'entités."""
    parts = []
    for chunk in re.split(r"(\s+)", text):
        if not chunk:
            continue
        if chunk.isspace():
            parts.append(_GAP)
            continue
        esc = re.escape(chunk)
        if html:
            esc = esc.replace("<", "(?:<|&lt;)").replace(">", "(?:>|&gt;)").replace(r"\&", "(?:&|&amp;)")
            esc = re.sub(r"[’']", lambda _m: "(?:’|'|&rsquo;|&#39;)", esc)
        else:
            esc = re.sub(r"[’']", lambda _m: "[’']", esc)  # apostrophe droite ou typographique : la même chose
        parts.append(esc)
    return "".join(parts)


def locate_change(raw: str, find: str, replace: str) -> dict[str, Any]:
    """Où appliquer une ligne du plan dans le texte brut. Seul le cœur qui diffère entre « trouver » et « remplacement »
    est changé : la mise en forme autour ne bouge pas. status : ok | done | missing | ambiguous | same."""
    html = bool(re.search(r"</(p|div|span|li|td|b|i|strong|em)>|<br\s*/?>", raw or "", re.I))
    if find == replace:
        return {"status": "same"}
    p = 0
    while p < min(len(find), len(replace)) and find[p] == replace[p]:
        p += 1
    q = 0
    while q < min(len(find), len(replace)) - p and find[-1 - q] == replace[-1 - q]:
        q += 1
    while p and not find[p - 1].isspace() and p < len(find) and re.match(r"\w", find[p - 1]) and re.match(r"\w", find[p]):
        p -= 1  # ne pas couper un mot ou un nombre en deux
    before, core, after = find[:p], find[p:len(find) - q], find[len(find) - q:]
    new_core = replace[p:len(replace) - q]
    pattern = re.sub(re.escape(_GAP) + "$", "", _flex(before, html)) if before.strip() else ""
    lead = _GAP if before.strip() and before[-1:].isspace() else ""
    trail = _GAP if after.strip() and after[:1].isspace() else ""
    tail = re.sub("^" + re.escape(_GAP), "", _flex(after, html)) if after.strip() else ""
    regex = re.compile(f"{pattern}{lead}({_flex(core.strip(), html) if core.strip() else ''}){trail}{tail}")
    hits = list(regex.finditer(raw))
    if len(hits) == 1:
        written = new_core.strip()
        if html:
            written = written.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return {"status": "ok", "start": hits[0].start(1), "end": hits[0].end(1), "text": written}
    if not hits:
        done = re.search(_flex(replace, html), raw)
        return {"status": "done" if done else "missing"}
    return {"status": "ambiguous", "count": len(hits)}


def check_plan(rows: list[dict[str, Any]], contents: dict[int, dict[str, Any]], known_codes: set[str] | None = None) -> list[dict[str, Any]]:
    """Chaque ligne du plan confrontée au texte actuel : prête, déjà faite, introuvable, ambiguë, texte inconnu."""
    labels = {"ok": "Prête", "done": "Déjà fait", "missing": "Passage introuvable dans le texte actuel", "same": "Rien à changer",
              "unknown": "Texte absent de la bibliothèque (ou désactivé)", "skipped": "Écartée (Décision ≠ OK)"}
    out = []
    for r in rows:
        c = contents.get(r["id"])
        row = {**r, "uses": int((c or {}).get("times_used") or 0), "inline": bool((c or {}).get("inline_edit")),
               "title": r["title"] or (c or {}).get("title", ""), "note": ""}
        if not r["accepted"]:
            status = "skipped"
        elif c is None:
            status = "unknown"
        else:
            found = locate_change(c.get("raw_text") or c.get("text") or "", r["find"], r["replace"])
            status = found["status"]
            if status == "ambiguous":
                labels["ambiguous"] = "Passage présent plusieurs fois : ajoutez des mots autour"
                row["note"] = f"{found['count']} occurrences"
        if known_codes is not None:
            absent = [code for code in re.findall(r"<<\s*([^<>\s]+)\s*>>", r["replace"]) if code.lower() not in known_codes]
            if absent:
                row["note"] = (row["note"] + " · " if row["note"] else "") + "code à créer dans Qvidian : " + ", ".join(absent)
        out.append({**row, "status": status, "label": labels.get(status, status)})
    return out


def apply_plan(raw: str, rows: list[dict[str, Any]]) -> tuple[str, int]:
    """Applique au texte brut les lignes prêtes d'un même texte ; renvoie (texte, lignes non appliquées)."""
    edits, missed = [], 0
    for r in rows:
        found = locate_change(raw, r["find"], r["replace"])
        if found["status"] == "ok":
            edits.append((found["start"], found["end"], found["text"]))
        elif found["status"] != "done":
            missed += 1
    edits.sort(reverse=True)
    last = len(raw) + 1
    for a, b, new in edits:
        if b > last:  # deux lignes visent le même passage : la seconde est laissée
            missed += 1
            continue
        raw, last = raw[:a] + new + raw[b:], a
    return raw, missed


__all__ = ["read_referential", "check_codes", "write_value", "scan_library", "apply_fixes", "plan_template", "read_plan", "check_plan",
           "apply_plan", "locate_change", "PLAN_COLUMNS"]
