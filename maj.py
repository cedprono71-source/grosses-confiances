import json, math, os, re, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

SEUIL = 0.65
SEUIL_BTTS = 0.60  # BTTS atteint rarement 65 %
SEUIL_SUR = 0.80  # marchés foot naturellement très probables
LOGOS = {}
LIGUES = {
    "Foot": ["soccer/fra.1", "soccer/eng.1", "soccer/esp.1", "soccer/ita.1", "soccer/ger.1", "soccer/ned.1", "soccer/por.1",
             "soccer/uefa.champions", "soccer/uefa.europa", "soccer/uefa.europa.conf",
             "soccer/ksa.1", "soccer/ger.2", "soccer/eng.2", "soccer/bel.1", "soccer/esp.2", "soccer/tur.1",
             "soccer/fra.coupe_de_france", "soccer/rsa.1", "soccer/aus.1", "soccer/jpn.1",
             "soccer/ita.2", "soccer/sco.1", "soccer/gre.1",
             "soccer/eng.3", "soccer/eng.4", "soccer/eng.5", "soccer/ind.1", "soccer/tha.1", "soccer/idn.1",
             "soccer/per.1", "soccer/bol.1", "soccer/ven.1",
             "soccer/isr.1", "soccer/uga.1"],
    "Hockey": ["hockey/nhl", "ahl", "khl"],
    "Basket": ["basketball/nba", "basketball/nbl"],
    "NFL": ["football/nfl"],
}
# compétitions absentes de la liste ANJ (onglet "Hors France")
HORS_FRANCE = {"soccer/eng.3", "soccer/eng.4", "soccer/eng.5", "soccer/ind.1", "soccer/tha.1", "soccer/idn.1",
               "soccer/per.1", "soccer/bol.1", "soccer/ven.1",
               "soccer/isr.1", "soccer/uga.1"}
NOW = datetime.now(timezone.utc)

def lire(ligue, mois):
    url = (f"https://site.api.espn.com/apis/site/v2/sports/{ligue}/scoreboard"
           f"?dates={mois}&limit=1000")
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            events = json.load(r).get("events", [])
    except Exception as e:
        print("Erreur", ligue, e)
        return []
    out = []
    for ev in events:
        try:
            if ev.get("season", {}).get("type") == 1 and not ligue.startswith("soccer"):
                continue  # pré-saison
            c = {x["homeAway"]: x for x in ev["competitions"][0]["competitors"]}
            t = ev["status"]["type"]
            LOGOS[ev["id"]] = (c["home"]["team"].get("logo", ""), c["away"]["team"].get("logo", ""))
            out.append({"id": ev["id"], "date": ev["date"], "etat": t["state"], "fini": t["completed"],
                        "dom": c["home"]["team"]["displayName"], "ext": c["away"]["team"]["displayName"],
                        "bd": int(c["home"].get("score") or 0), "be": int(c["away"].get("score") or 0)})
        except (KeyError, ValueError, IndexError):
            pass
    return out

SAISON = NOW.year if NOW.month >= 9 else NOW.year - 1

def get(url, params):
    with urllib.request.urlopen(url + "?" + urllib.parse.urlencode(params), timeout=30) as r:
        return json.load(r)

def match(ident, debut, fini, avenir, dom, ext, bd, be, ld, le):
    LOGOS[ident] = (ld, le)
    return {"id": ident, "date": f"{debut.astimezone(timezone.utc):%Y-%m-%dT%H:%MZ}",
            "etat": "pre" if avenir else "post", "fini": fini, "dom": dom, "ext": ext, "bd": bd, "be": be}

def lire_ahl():
    jours = max(0, (NOW - datetime(SAISON, 10, 1, tzinfo=timezone.utc)).days)
    for key in ("ccb91f29d6744675", "50c2cd9b5e18e390"):
        try:
            games = get("https://lscluster.hockeytech.com/feed/index.php", {
                "feed": "modulekit", "view": "scorebar", "client_code": "ahl", "key": key,
                "fmt": "json", "lang": "en", "numberofdaysback": jours,
                "numberofdaysahead": 4, "limit": 2000})["SiteKit"]["Scorebar"]
            break
        except Exception as e:
            print("Erreur ahl", type(e).__name__)
    else:
        return []
    out = []
    for g in games:
        try:
            s = str(g["GameStatus"])
            out.append(match(f"ahl-{g['ID']}", datetime.fromisoformat(g["GameDateISO8601"].replace("Z", "+00:00")),
                             s == "4", s == "1", g["HomeLongName"], g["VisitorLongName"],
                             int(g.get("HomeGoals") or 0), int(g.get("VisitorGoals") or 0),
                             g.get("HomeLogo", ""), g.get("VisitorLogo", "")))
        except (KeyError, ValueError, TypeError):
            pass
    return out

def lire_khl():
    debut = int(datetime(SAISON, 9, 1, tzinfo=timezone.utc).timestamp())
    fin = int((NOW + timedelta(days=4)).timestamp())
    out = {}
    for page in range(1, 81):
        try:
            data = get("https://khl.api.webcaster.pro/api/khl_mobile/events_v2.json", {
                "locale": "en", "order_direction": "asc", "page": page,
                "q[start_at_gt_time_from_unixtime]": debut, "q[start_at_lt_time_from_unixtime]": fin})
        except Exception as e:
            print("Erreur khl", type(e).__name__)
            break
        avant = len(out)
        for item in data:
            try:
                e = item.get("event", item)
                sc = re.match(r"\s*(\d+)\s*:\s*(\d+)", str(e.get("score") or ""))
                bd, be = (int(sc[1]), int(sc[2])) if sc else (0, 0)
                a, b, etat = e["team_a"], e["team_b"], e.get("game_state_key")
                out[e["id"]] = match(f"khl-{e['id']}", datetime.fromtimestamp(e["start_at"] / 1000, timezone.utc),
                                     etat == "finished" and bd != be, etat == "not_yet_started",
                                     a["name"], b["name"], bd, be, a.get("image") or "", b.get("image") or "")
            except (KeyError, TypeError, ValueError):
                pass
        if len(out) == avant:
            break
    return list(out.values())

def forces(matchs):
    md = sum(m["bd"] for m in matchs) / len(matchs)
    me = sum(m["be"] for m in matchs) / len(matchs)
    moy, eq = (md + me) / 2, {}
    for m in matchs:
        for nom, pour, contre in ((m["dom"], m["bd"], m["be"]), (m["ext"], m["be"], m["bd"])):
            e = eq.setdefault(nom, [0, 0, 0])
            e[0] += pour; e[1] += contre; e[2] += 1
    # 8 matchs "moyens" ajoutés pour éviter les excès de confiance
    f = {n: ((p + 8*moy) / (j+8) / moy, (c + 8*moy) / (j+8) / moy, j) for n, (p, c, j) in eq.items()}
    return md, me, f

def poisson(l, n=15):
    return [math.exp(-l) * l**k / math.factorial(k) for k in range(n)]

def marches(sport, ld, le, dom, ext, ligne=5, ligue=""):
    if sport in ("Basket", "NFL"):
        # écart-type de l'écart, écart-type du total, lignes de total de points
        nbl = ligue == "basketball/nbl"  # NBL australienne : matchs bien moins prolifiques
        if nbl:
            sd_diff, sd_tot, lignes = 12, 15, (165.5, 170.5, 175.5, 180.5, 185.5)
        elif sport == "Basket":
            sd_diff, sd_tot, lignes = 15, 18, (225.5, 230.5, 235.5, 240.5)
        else:
            sd_diff, sd_tot, lignes = 13.5, 13.5, (34.5, 38.5, 42.5, 46.5, 50.5, 54.5)
        p = 0.5 * (1 + math.erf((ld - le) / (sd_diff * math.sqrt(2))))
        r = {f"Victoire {dom}": p, f"Victoire {ext}": 1 - p}
        # total de points : on garde la ligne la plus exigeante qui atteint le seuil
        plus = lambda x: 0.5 * (1 + math.erf((ld + le - x) / (sd_tot * math.sqrt(2))))
        for x in reversed(lignes):
            if plus(x) >= SEUIL:
                r[f"Plus de {x} points".replace(".", ",")] = plus(x)
                break
        for x in lignes:
            if 1 - plus(x) >= SEUIL:
                r[f"Moins de {x} points".replace(".", ",")] = 1 - plus(x)
                break
        if sport == "Basket":
            # points d'une équipe : ligne la plus haute qui atteint le seuil (écart-type 12)
            for cote, moyenne in (("Domicile", ld), ("Extérieur", le)):
                for x in ((95.5, 92.5, 89.5, 86.5, 83.5) if nbl else (120.5, 115.5, 110.5, 105.5)):
                    q = 0.5 * (1 + math.erf((moyenne - x) / ((9 if nbl else 12) * math.sqrt(2))))
                    if q >= SEUIL:
                        r[f"{cote} plus de {x} points".replace(".5", ",5")] = q
                        break
        return r
    a, b = poisson(ld), poisson(le)
    g = {(i, j): a[i] * b[j] for i in range(15) for j in range(15)}
    tot = sum(g.values())
    P = lambda cond: sum(v for k, v in g.items() if cond(*k)) / tot
    v, n = P(lambda i, j: i > j), P(lambda i, j: i == j)
    if sport == "Hockey":
        over = P(lambda i, j: i + j > ligne)
        return {"Domicile plus de 2,5 buts": P(lambda i, j: i > 2),
                "Extérieur plus de 2,5 buts": P(lambda i, j: j > 2),
                f"Victoire {dom}": v + n/2, f"Victoire {ext}": 1 - v - n/2,
                f"Plus de {ligne},5 buts": over, f"Moins de {ligne},5 buts": 1 - over}
    btts = P(lambda i, j: i > 0 and j > 0)
    o25, o35 = P(lambda i, j: i + j > 2), P(lambda i, j: i + j > 3)
    surs = {"Double chance 1X": v + n, "Double chance X2": 1 - v, "Double chance 12": 1 - n,
            "Plus de 1,5 buts": P(lambda i, j: i + j > 1),
            "Domicile plus de 0,5 but": P(lambda i, j: i > 0),
            "Extérieur plus de 0,5 but": P(lambda i, j: j > 0)}
    return {**{k: x for k, x in surs.items() if x >= SEUIL_SUR},
            f"Victoire {dom}": v, f"Victoire {ext}": 1 - v - n,
            "BTTS oui": btts, "BTTS non": 1 - btts,
            "Plus de 2,5 buts": o25,
            "Plus de 3,5 buts": o35}

def seuil_de(marche):
    return SEUIL_BTTS if marche.startswith("BTTS") else SEUIL

def gagne(p, bd, be):
    m = p["marche"]
    if m.startswith("Victoire"):
        return bd > be if m == f"Victoire {p['dom']}" else be > bd
    if m.startswith(("Domicile", "Extérieur")):
        buts = bd if m.startswith("Domicile") else be
        return buts > float(m.split()[3].replace(",", "."))
    if m.startswith("Double chance"):
        return {"1X": bd >= be, "X2": be >= bd, "12": bd != be}[m.split()[-1]]
    if m.startswith("BTTS"):
        return (bd > 0 and be > 0) == m.endswith("oui")
    ligne = float(m.split()[2].replace(",", "."))
    return (bd + be > ligne) == m.startswith("Plus")

suivi = {}
if os.path.exists("data.json"):
    with open("data.json", encoding="utf-8") as f:
        suivi = {p["cle"]: p for p in json.load(f)["pronos"]
                 # plus de "Moins de X buts" au foot : on retire ceux encore en attente
                 if not (p["sport"] == "Foot" and p["marche"].startswith("Moins") and p["ok"] is None)
                 # retire les pronos encore trop lointains
                 and datetime.fromisoformat(p["date"].replace("Z", "+00:00")) <= NOW + timedelta(days=3)}

for sport, ligues in LIGUES.items():
    for ligue in ligues:
        if ligue in ("ahl", "khl"):
            matchs = {m["id"]: m for m in (lire_ahl() if ligue == "ahl" else lire_khl())}
        else:
            matchs = {}
            mois = sorted({f"{NOW + timedelta(days=j):%Y%m}" for j in range(-300, 4)})
            for x in mois:  # ESPN n'accepte plus les plages de dates : un mois à la fois
                for m in lire(ligue, x):
                    matchs[m["id"]] = m
        finis = [m for m in matchs.values() if m["fini"]]
        for p in suivi.values():
            m = matchs.get(p["id"])
            if p["ligue"] == ligue and p["ok"] is None and m and m["fini"]:
                p["ok"] = gagne(p, m["bd"], m["be"])
        if len(finis) < 40:
            print(ligue, "historique insuffisant :", len(finis))
            continue
        # les données sont là : on efface les anciens tests de cette ligue avant de les recalculer
        suivi = {k: p for k, p in suivi.items() if not (p.get("test") and p["ligue"] == ligue)}
        md, me, f = forces(finis)
        for m in matchs.values():
            h, a = f.get(m["dom"]), f.get(m["ext"])
            debut = datetime.fromisoformat(m["date"].replace("Z", "+00:00"))
            if m["etat"] != "pre" or debut <= NOW or debut > NOW + timedelta(days=3) or not h or not a or min(h[2], a[2]) < 8:
                continue
            for nom, proba in marches(sport, md*h[0]*a[1], me*a[0]*h[1], m["dom"], m["ext"], 4 if ligue == "khl" else 5, ligue).items():
                cle = f"{m['id']}|{nom}"
                if proba >= seuil_de(nom) and cle not in suivi:
                    suivi[cle] = {"cle": cle, "id": m["id"], "sport": sport, "ligue": ligue,
                                  "date": m["date"], "dom": m["dom"], "ext": m["ext"],
                                  "marche": nom, "proba": round(proba, 3), "ok": None}
        # matchs déjà joués (30 jours) : calcul avec les seuls résultats d'AVANT le match
        directs = {p["id"] for p in suivi.values() if not p.get("test")}
        limite = f"{NOW - timedelta(days=30):%Y-%m-%d}"
        for m in finis:
            if m["date"][:10] < limite or m["id"] in directs:
                continue
            avant = [x for x in finis if x["date"][:10] < m["date"][:10]]
            if len(avant) < 40:
                continue
            md0, me0, f0 = forces(avant)
            h, a = f0.get(m["dom"]), f0.get(m["ext"])
            if not h or not a or min(h[2], a[2]) < 8:
                continue
            for nom, proba in marches(sport, md0*h[0]*a[1], me0*a[0]*h[1], m["dom"], m["ext"], 4 if ligue == "khl" else 5, ligue).items():
                if proba >= seuil_de(nom):
                    p = {"cle": f"{m['id']}|{nom}", "id": m["id"], "sport": sport, "ligue": ligue,
                         "date": m["date"], "dom": m["dom"], "ext": m["ext"],
                         "marche": nom, "proba": round(proba, 3), "test": True}
                    p["ok"] = gagne(p, m["bd"], m["be"])
                    suivi[p["cle"]] = p
        print(ligue, "OK")

# ---------- TENNIS : classement Elo, "Victoire joueur" uniquement ----------
def lire_tennis(circuit):
    out = {}
    genre = "mens-singles" if circuit == "atp" else "womens-singles"
    # un an d'historique, semaine par semaine, puis les 4 prochains jours
    jours = list(range(-364, 0, 7)) + list(range(0, 4))
    for j in jours:
        try:
            data = get(f"https://site.api.espn.com/apis/site/v2/sports/tennis/{circuit}/scoreboard",
                       {"dates": f"{NOW + timedelta(days=j):%Y%m%d}"})
        except Exception as e:
            print("Erreur tennis", circuit, type(e).__name__)
            continue
        for ev in data.get("events", []):
            for gr in ev.get("groupings", []):
                if gr.get("grouping", {}).get("slug") != genre:
                    continue
                for c in gr.get("competitions", []):
                    try:
                        j1, j2 = c["competitors"]
                        a1, a2 = j1["athlete"], j2["athlete"]
                        t = c["status"]["type"]
                        ident = f"tennis-{c['id']}"
                        out[ident] = {"id": ident, "tournoi": ev.get("name", "?"), "date": c.get("date") or c["startDate"], "etat": t["state"],
                                      "statut": t.get("name", ""), "dom": a1["displayName"], "ext": a2["displayName"],
                                      "g1": bool(j1.get("winner")), "g2": bool(j2.get("winner"))}
                        LOGOS[ident] = (a1.get("flag", {}).get("href", ""), a2.get("flag", {}).get("href", ""))
                    except (KeyError, ValueError, TypeError):
                        pass
    return out

# surface d'après le nom du tournoi ; tout ce qui n'est pas listé = dur
TERRE = ("Chile Open", "Argentina Open", "Rio Open", "Clay Court", "Hassan II", "Tiriac", "BMW Open", "Barcelona",
         "Mutua Madrid", "Villa de Madrid", "Monte-Carlo", "Geneva", "Hamburg", "Internazionali", "Roland Garros",
         "Gstaad", "Generali Open", "Estoril", "Nordea", "Umag", "Colsanitas", "Charleston", "Oeiras Jamor Ladies",
         "Oeiras Open CETO", "Dubrovnik", "Megasaray", "Catalonia", "Saint Malo", "Rouen", "Porsche", "Linz",
         "Huzhou", "Lalla Meryem", "Strasbourg", "Istanbul", "Parma", "Trophée Clarins", "Makarska", "Fontana",
         "Puglie", "ATV Bancomat", "Palermo", "Iasi", "Grand Est", "Montreux", "Ljubljana", "Antalya", "Valencia",
         "Tolentino", "Quito", "Cali Open", "Curitiba", "LP Open")
GAZON = ("Wimbledon", "Boss Open", "HSBC Championships", "Eastbourne", "Libéma", "Terra Wortmann",
         "Mallorca Championships", "Bad Homburg", "Berlin Tennis", "Birmingham", "Ilkley", "Nottingham", "Hall of Fame")

def surface(tournoi):
    if any(x in tournoi for x in GAZON):
        return "gazon"
    return "terre" if any(x in tournoi for x in TERRE) else "dur"

for circuit in ("atp", "wta"):
    ligue = f"tennis/{circuit}"
    matchs = lire_tennis(circuit)
    # abandons et forfaits exclus
    finis = sorted((m for m in matchs.values() if m["statut"] == "STATUS_FINAL" and m["g1"] != m["g2"]),
                   key=lambda m: m["date"])
    print(ligue, "matchs trouvés :", len(matchs), "| terminés :", len(finis))
    for cle, p in list(suivi.items()):
        m = matchs.get(p["id"])
        if p["ligue"] != ligue or p.get("test") or p["ok"] is not None or not m or m["etat"] != "post":
            continue
        if m in finis:
            p["ok"] = m["g1"] if p["marche"] == f"Victoire {m['dom']}" else m["g2"]
        else:
            del suivi[cle]  # abandon, forfait ou annulation
    if len(finis) < 200:
        print(ligue, "historique insuffisant")
        continue
    suivi = {k: p for k, p in suivi.items() if not (p.get("test") and p["ligue"] == ligue)}
    elo, nb = {}, {}
    es, ns_ = {}, {}  # classement et nombre de matchs par surface
    bilan = {"sans": [0, 0], "avec": [0, 0]}
    six_mois = f"{NOW - timedelta(days=180):%Y-%m-%d}"

    def note(nom_j, surf):
        # le classement de surface pèse jusqu'à 50 %, selon le nombre de matchs sur cette surface
        k = (surf, nom_j)
        w = 0.5 * min(ns_.get(k, 0), 10) / 10
        return (1 - w) * elo[nom_j] + w * es.get(k, 1500)

    def pronos(m):
        a, b = m["dom"], m["ext"]
        if min(nb.get(a, 0), nb.get(b, 0)) < 10:
            return []
        surf = surface(m["tournoi"])
        x = 1 / (1 + 10 ** ((note(b, surf) - note(a, surf)) / 400))
        return [{"cle": f"{m['id']}|Victoire {n}", "id": m["id"], "sport": "Tennis", "ligue": ligue,
                 "date": m["date"], "dom": a, "ext": b, "marche": f"Victoire {n}", "proba": round(q, 3)}
                for n, q in ((a, x), (b, 1 - x)) if q >= SEUIL]

    directs = {p["id"] for p in suivi.values() if not p.get("test")}
    limite = f"{NOW - timedelta(days=30):%Y-%m-%d}"
    for jour in sorted({m["date"][:10] for m in finis}):
        du_jour = [m for m in finis if m["date"][:10] == jour]
        # contrôle sur 6 mois : avec et sans surface
        if jour >= six_mois:
            for m in du_jour:
                a, b = m["dom"], m["ext"]
                if min(nb.get(a, 0), nb.get(b, 0)) < 10:
                    continue
                surf = surface(m["tournoi"])
                for mode, ra, rb in (("sans", elo[a], elo[b]), ("avec", note(a, surf), note(b, surf))):
                    x = 1 / (1 + 10 ** ((rb - ra) / 400))
                    if max(x, 1 - x) >= SEUIL:
                        bilan[mode][0] += m["g1"] == (x > 0.5)
                        bilan[mode][1] += 1
        # on prédit toute la journée AVANT d'intégrer ses résultats
        if jour >= limite:
            for m in du_jour:
                if m["id"] not in directs:
                    for p in pronos(m):
                        p["test"] = True
                        p["ok"] = m["g1"] if p["marche"] == f"Victoire {m['dom']}" else m["g2"]
                        suivi[p["cle"]] = p
        for m in du_jour:
            a, b = m["dom"], m["ext"]
            ra, rb = elo.get(a, 1500), elo.get(b, 1500)
            attendu = 1 / (1 + 10 ** ((rb - ra) / 400))
            ecart = (1 if m["g1"] else 0) - attendu
            for n, r, signe in ((a, ra, 1), (b, rb, -1)):
                elo[n] = r + signe * ecart * 250 / (nb.get(n, 0) + 5) ** 0.4
                nb[n] = nb.get(n, 0) + 1
            k1, k2 = (surface(m["tournoi"]), a), (surface(m["tournoi"]), b)
            r1, r2 = es.get(k1, 1500), es.get(k2, 1500)
            ecart_s = (1 if m["g1"] else 0) - 1 / (1 + 10 ** ((r2 - r1) / 400))
            for k, r, signe in ((k1, r1, 1), (k2, r2, -1)):
                es[k] = r + signe * ecart_s * 250 / (ns_.get(k, 0) + 5) ** 0.4
                ns_[k] = ns_.get(k, 0) + 1
    for mode, (ok, tot) in bilan.items():
        if tot:
            print(f"{ligue} contrôle 6 mois, {mode} surface : {ok}/{tot} = {100 * ok / tot:.1f} %")
    for m in matchs.values():
        debut = datetime.fromisoformat(m["date"].replace("Z", "+00:00"))
        if m["etat"] == "pre" and NOW < debut <= NOW + timedelta(days=3):
            for p in pronos(m):
                if p["cle"] not in suivi:
                    p["ok"] = None
                    suivi[p["cle"]] = p

for p in suivi.values():
    p["hf"] = p["ligue"] in HORS_FRANCE
    if p["id"] in LOGOS:
        p["ld"], p["le"] = LOGOS[p["id"]]

with open("data.json", "w", encoding="utf-8") as f:
    json.dump({"maj": NOW.isoformat(), "pronos": list(suivi.values())}, f, ensure_ascii=False)
