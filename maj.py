import json, math, os, urllib.request
from datetime import datetime, timedelta, timezone

SEUIL = 0.65
LOGOS = {}
LIGUES = {
    "Foot": ["soccer/fra.1", "soccer/eng.1", "soccer/esp.1", "soccer/ita.1", "soccer/ger.1", "soccer/ned.1", "soccer/por.1",
             "soccer/uefa.champions", "soccer/uefa.europa", "soccer/uefa.europa.conf",
             "soccer/ksa.1", "soccer/ger.2", "soccer/eng.2", "soccer/bel.1", "soccer/esp.2", "soccer/tur.1"],
    "Hockey": ["hockey/nhl"],
    "Basket": ["basketball/nba"],
}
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

def marches(sport, ld, le, dom, ext):
    if sport == "Basket":
        p = 0.5 * (1 + math.erf((ld - le) / (15 * math.sqrt(2))))
        return {f"Victoire {dom}": p, f"Victoire {ext}": 1 - p}
    a, b = poisson(ld), poisson(le)
    g = {(i, j): a[i] * b[j] for i in range(15) for j in range(15)}
    tot = sum(g.values())
    P = lambda cond: sum(v for k, v in g.items() if cond(*k)) / tot
    v, n = P(lambda i, j: i > j), P(lambda i, j: i == j)
    if sport == "Hockey":
        over = P(lambda i, j: i + j > 5)
        return {f"Victoire {dom}": v + n/2, f"Victoire {ext}": 1 - v - n/2,
                "Plus de 5,5 buts": over, "Moins de 5,5 buts": 1 - over}
    btts = P(lambda i, j: i > 0 and j > 0)
    o25, o35 = P(lambda i, j: i + j > 2), P(lambda i, j: i + j > 3)
    return {f"Victoire {dom}": v, f"Victoire {ext}": 1 - v - n,
            "BTTS oui": btts, "BTTS non": 1 - btts,
            "Plus de 2,5 buts": o25, "Moins de 2,5 buts": 1 - o25,
            "Plus de 3,5 buts": o35, "Moins de 3,5 buts": 1 - o35}

def gagne(p, bd, be):
    m = p["marche"]
    if m.startswith("Victoire"):
        return bd > be if m == f"Victoire {p['dom']}" else be > bd
    if m.startswith("BTTS"):
        return (bd > 0 and be > 0) == m.endswith("oui")
    ligne = float(m.split()[2].replace(",", "."))
    return (bd + be > ligne) == m.startswith("Plus")

suivi = {}
if os.path.exists("data.json"):
    with open("data.json", encoding="utf-8") as f:
        suivi = {p["cle"]: p for p in json.load(f)["pronos"]
                 # retire les pronos encore trop lointains
                 if datetime.fromisoformat(p["date"].replace("Z", "+00:00")) <= NOW + timedelta(days=3)}

for sport, ligues in LIGUES.items():
    for ligue in ligues:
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
        md, me, f = forces(finis)
        for m in matchs.values():
            h, a = f.get(m["dom"]), f.get(m["ext"])
            debut = datetime.fromisoformat(m["date"].replace("Z", "+00:00"))
            if m["etat"] != "pre" or debut <= NOW or debut > NOW + timedelta(days=3) or not h or not a or min(h[2], a[2]) < 8:
                continue
            for nom, proba in marches(sport, md*h[0]*a[1], me*a[0]*h[1], m["dom"], m["ext"]).items():
                cle = f"{m['id']}|{nom}"
                if proba >= SEUIL and cle not in suivi:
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
            for nom, proba in marches(sport, md0*h[0]*a[1], me0*a[0]*h[1], m["dom"], m["ext"]).items():
                if proba >= SEUIL:
                    p = {"cle": f"{m['id']}|{nom}", "id": m["id"], "sport": sport, "ligue": ligue,
                         "date": m["date"], "dom": m["dom"], "ext": m["ext"],
                         "marche": nom, "proba": round(proba, 3), "test": True}
                    p["ok"] = gagne(p, m["bd"], m["be"])
                    suivi[p["cle"]] = p
        print(ligue, "OK")

for p in suivi.values():
    if p["id"] in LOGOS:
        p["ld"], p["le"] = LOGOS[p["id"]]

with open("data.json", "w", encoding="utf-8") as f:
    json.dump({"maj": NOW.isoformat(), "pronos": list(suivi.values())}, f, ensure_ascii=False)
