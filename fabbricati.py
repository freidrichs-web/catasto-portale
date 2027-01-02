"""I fabbricati del catasto: le case, che nello scarico massivo non ci sono (lì ci sono solo fogli e particelle).
L'Agenzia delle Entrate li mostra solo come immagini, nel suo servizio di mappe (WMS, livello "fabbricati", CC-BY 4.0): qui si leggono una volta e se ne ricavano le sagome.
In Trentino-Alto Adige il catasto è delle due province, che le sagome le danno già pronte nello scarico semestrale (OPENkat, CC-BY 4.0): lì non si legge nessuna immagine.

python3 fabbricati.py leggi SARDEGNA [minuti]   legge la regione un pezzo alla volta; si può fermare e rilanciare, riparte da dove era
python3 fabbricati.py stato SARDEGNA            a che punto è
python3 fabbricati.py consegna SARDEGNA         a lettura finita, il risultato compresso in pezzi da circa 20 MB
python3 fabbricati.py prossima                 quale regione tocca adesso (la usa il lavoro su GitHub), vuoto se sono tutte fresche
python3 fabbricati.py controlla SARDEGNA         a lettura finita, la confronta con il catasto in 60 punti a caso e segna il risultato in dati/fabbricati/stato.json
python3 fabbricati.py turno PUGLIA [minuti]     come leggi, e segna in dati/fabbricati/stato.json quando la regione è finita
Su Windows basta un doppio clic su fabbricati.bat, che scarica quello che serve e fa tutto.

Ogni riga di lavoro/fabbricati_<REGIONE>.jsonl è un pezzo di mappa (tessera zoom 15): {"t": "17232-12264", "e": 7, "f": [[contorno, buco, ...], ...]}, ogni anello è lon,lat,lon,lat... in gradi / 10^e, a partire
dall'angolo nord-ovest della tessera. Due case attaccate sono due sagome: nel catasto le divide una riga nera. Se "e" manca sono milionesimi (letture vecchie e Trentino-Alto Adige). Le posizioni sono quelle del catasto, spostato anche di decine di metri dal vero: chi le usa le riallinea.
"""
import datetime, gzip, http.client, json, lzma, math, os, sys, time, urllib.parse, urllib.request
from multiprocessing import Pool
import cv2, numpy as np

WMS = "https://wms.cartografia.agenziaentrate.gov.it/inspire/wms/ows01.php?service=WMS&version=1.3.0&request=GetMap&layers=fabbricati&styles=default&crs=EPSG:6706&format=image/png&transparent=true"
Z = 15; N = 2 ** Z; PX = 2048; FINE = 4; SCRITTA = 36  # punti in fondo a ogni immagine dove il servizio scrive in rosso il suo nome, anche sopra le case: non si usano
BORDO = 45  # metri in più intorno a ogni pezzo, così un edificio a cavallo di due non viene tagliato
INSIEME = 3  # richieste insieme: con di più il servizio chiude le connessioni
UTILE = PX - SCRITTA
INGRANDISCE = 4
MINIMO = .1  # m²: si tiene tutto quello che il catasto disegna, anche tettoie, ripostigli e vani contatori; sotto restano solo i pochi punti sporchi dell'immagine
CORTILE = .5  # m²: il più piccolo cortile o cavedio; una riga nera sola dentro una casa non è un cortile
LETTURA = 2  # come si legge: 1 = una sola immagine per pezzo, mezzo metro per punto; 2 = lettura fine. Le regioni lette in un modo vecchio si rileggono
# in che ordine si leggono
REGIONI = "SARDEGNA VALLE-AOSTA LOMBARDIA LAZIO PIEMONTE CAMPANIA VENETO EMILIA-ROMAGNA TOSCANA SICILIA PUGLIA LIGURIA CALABRIA ABRUZZO MARCHE FRIULI-VENEZIA-GIULIA UMBRIA BASILICATA MOLISE TRENTINO-ALTO-ADIGE".split()
PROVINCE = {"TRENTINO-ALTO-ADIGE": ("TN", "BZ")}  # dove le sagome si scaricano dalle province
OGNI = 182  # giorni: il catasto si rilegge ogni sei mesi
STATO = "dati/fabbricati/stato.json"

lon = lambda x: x / N * 360 - 180
lat = lambda y: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / N))))
lato = lambda y: 40075016.7 * math.cos(math.radians(lat(y + .5))) / N
X = lambda l: (l + 180) / 360 * N
Y = lambda l: (1 - math.asinh(math.tan(math.radians(l))) / math.pi) / 2 * N

linea = None  # la connessione di questo processo: resta aperta da una richiesta all'altra
TEMPI = {"n": 0, "s": 0.0, "errori": {}}

def scarica(url):
    global linea
    u = urllib.parse.urlsplit(url)
    if linea is None:
        proxy = urllib.request.getproxies().get("https"); q = urllib.parse.urlsplit(proxy) if proxy else None
        linea = http.client.HTTPSConnection(q.hostname, q.port, timeout=60) if q else http.client.HTTPSConnection(u.hostname, timeout=60)
        if q: linea.set_tunnel(u.hostname, 443)
    try:
        linea.request("GET", f"{u.path}?{u.query}", headers={"User-Agent": "catasto-portale (github.com/freidrichs-web/catasto-portale)"}); r = linea.getresponse(); b = r.read()
        if r.status != 200: raise OSError(f"risposta {r.status}")
        return b
    except Exception: linea.close(); linea = None; raise

def riquadro(x, y, q=None):
    """l'immagine di un pezzo intero, oppure di uno dei suoi FINE x FINE riquadri (riga, colonna): a destra e in basso il riquadro ha SCRITTA punti in più, da buttare"""
    z = BORDO / lato(y); su, giu, sx, dx = lat(y - z), lat(y + 1 + z), lon(x - z), lon(x + 1 + z)
    if q: i, j = q; h, w = (su - giu) / FINE, (dx - sx) / FINE; su, sx = su - i * h, sx + j * w; giu, dx = su - h * PX / UTILE, sx + w * PX / UTILE
    url = f"{WMS}&bbox={giu:.9f},{sx:.9f},{su:.9f},{dx:.9f}&width={PX}&height={PX}"
    for t in range(8):
        a = time.time()
        try:
            b = scarica(url); TEMPI["n"] += 1; TEMPI["s"] += time.time() - a
            if b[:4] != b"\x89PNG": raise OSError("non è un'immagine: " + b[:60].decode("latin1"))
            im = cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_UNCHANGED)
            if im is not None and im.ndim == 3 and im.shape[2] == 4: return im
        except Exception as e: k = f"{type(e).__name__} {str(e)[:70]}"; TEMPI["errori"][k] = TEMPI["errori"].get(k, 0) + 1
        time.sleep(min(60, 1 + 4 * t))
    return None

def immagine(x, y):
    """il pezzo a circa 0,12 m per punto: prima una lettura normale, che dice dove c'è qualcosa, poi solo quei riquadri, messi insieme in un'immagine sola così nessun edificio viene tagliato.
    Torna False se il pezzo è vuoto, None se il servizio non risponde"""
    im = riquadro(x, y)
    if im is None: return None
    # ogni punto disegnato, anche solo il bordo nero: di un fabbricato di 2 m² a mezzo metro per punto l'arancione può non vedersi
    im[-SCRITTA:, :400] = 0
    c = cv2.dilate((im[:, :, 3] > 0).astype(np.uint8), np.ones((5, 5), np.uint8)); m = PX // FINE
    l = [(i, j) for i in range(FINE) for j in range(FINE) if c[i * m:(i + 1) * m, j * m:(j + 1) * m].any()]
    if not l: return False
    grande = np.zeros((UTILE * FINE, UTILE * FINE, 4), np.uint8)
    for i, j in l:
        q = riquadro(x, y, (i, j))
        if q is None: return None
        grande[i * UTILE:(i + 1) * UTILE, j * UTILE:(j + 1) * UTILE] = q[:UTILE, :UTILE]
    return grande

def sagome(im, l):
    """le sagome in metri dal centro dell'immagine (x verso est, y verso nord); l: quanti metri è larga"""
    P = im.shape[0]; k = P / l; b, g, r, a = cv2.split(im)
    pieno = ((a > 120) & (r > 180) & (g > 80) & (g < 190) & (b < 90)).astype(np.uint8); del g
    if not pieno.any(): return []
    n, L, st, _ = cv2.connectedComponentsWithStats(pieno, connectivity=4); esito = []
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if area / k / k < MINIMO * .6: continue  # senza il bordo nero; la misura vera è sotto
        # un capannone di centinaia di metri non ha bisogno di essere ingrandito tanto
        U = INGRANDISCE if max(w, h) < 2000 else 2
        x0, y0, x1, y1 = max(0, x - 3), max(0, y - 3), min(P, x + w + 3), min(P, y + h + 3); qui = L[y0:y1, x0:x1]; io = (qui == i).astype(np.uint8)
        # quanto è arancione ogni punto: le sfumature del bordo dicono dove passa il muro meglio di un punto intero
        R, A = r[y0:y1, x0:x1].astype(np.float32), a[y0:y1, x0:x1].astype(np.float32); q = np.clip((R * A / 255 - 60) / 160, 0, 1) * (b[y0:y1, x0:x1] < 150)
        q = (q * cv2.dilate(io, np.ones((3, 3), np.uint8)) * ((qui == i) | (qui == 0))).astype(np.float32)
        q = np.pad((cv2.resize(q, None, fx=U, fy=U, interpolation=cv2.INTER_CUBIC) > .45).astype(np.uint8), 4)
        # la riga nera è larga un punto e il muro sta nel mezzo: ci si allarga di mezzo punto
        if U == 4: q = cv2.dilate(q, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
        c, ger = cv2.findContours(q, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        if not c: continue
        fuori = [j for j in range(len(c)) if ger[0][j][3] < 0]; m = max(fuori, key=lambda j: cv2.contourArea(c[j])); u = (k * U) ** 2
        anelli = []
        for j in [m] + [j for j in range(len(c)) if ger[0][j][3] == m and cv2.contourArea(c[j]) / u > CORTILE and cv2.contourArea(c[j]) / cv2.arcLength(c[j], True) / k / U > .1]:
            p = cv2.approxPolyDP(c[j], .85 * U, True)[:, 0, :]
            if len(p) < 3:
                if j == m: break
                continue
            anelli.append([(((v[0] - 3.5) / U + x0) / k - l / 2, l / 2 - ((v[1] - 3.5) / U + y0) / k) for v in p])
        if anelli and cv2.contourArea(c[m]) / u >= MINIMO: esito.append(anelli)
    return esito

def pezzo(t):
    if os.environ.get("GITHUB_ACTIONS") and TEMPI["n"] and TEMPI["n"] % 50 == 0: print("  una richiesta dura", round(TEMPI["s"] / TEMPI["n"], 2), "s; errori", TEMPI["errori"], flush=True)
    x, y = t; im = immagine(x, y)
    if im is None: return t, None
    if im is False: return t, []
    l = lato(y); f = []; gx = 360 / N * 1e7; gy = (lat(y) - lat(y + 1)) * 1e7
    for anelli in sagome(im, l + 2 * BORDO):
        p = anelli[0]; cx = (min(v[0] for v in p) + max(v[0] for v in p)) / 2; cy = (min(v[1] for v in p) + max(v[1] for v in p)) / 2
        # ogni edificio una volta sola: nel pezzo dove sta il suo centro
        if not (-l / 2 <= cx < l / 2 and -l / 2 < cy <= l / 2): continue
        f.append([[n for v in q for n in (round((v[0] / l + .5) * gx), round((v[1] / l - .5) * gy))] for q in anelli])
    return t, f

def pezzi(regione):
    """le tessere che toccano un foglio di mappa della regione"""
    d = json.load(gzip.open(f"dati/fogli/fogli_{regione}.geojson.gz")); s = set()
    for e in d["features"]:
        g = e["geometry"]; P = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        for p in P:
            # qualche foglio ha un punto sbagliato a centinaia di km (Siligo, fogli 2 e 3): conta solo quello che sta vicino al resto
            mx = sorted(v[0] for v in p[0])[len(p[0]) // 2]; my = sorted(v[1] for v in p[0])[len(p[0]) // 2]; q = [v for v in p[0] if abs(v[0] - mx) < .2 and abs(v[1] - my) < .2]
            if not q: continue
            xs = [X(v[0]) for v in q]; ys = [Y(v[1]) for v in q]
            for x in range(int(min(xs)), int(max(xs)) + 1):
                for y in range(int(min(ys)), int(max(ys)) + 1): s.add((x, y))
    return sorted(s)

def fatti(f):
    o = set()
    if os.path.exists(f):
        for r in open(f):
            try: o.add(tuple(map(int, json.loads(r)["t"].split("-"))))
            except Exception: pass  # l'ultima riga può essere rimasta a metà
    return o

def sveglio():
    """su Windows: il computer non va in sospensione finché si legge (lo schermo si può spegnere)"""
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)

def leggi(regione, minuti):
    os.makedirs("lavoro", exist_ok=True); f = f"lavoro/fabbricati_{regione}.jsonl"; tutti = pezzi(regione); gia = fatti(f); l = [t for t in tutti if t not in gia]; t0 = time.time(); n = e = male = 0
    print(len(tutti), "pezzi di mappa,", len(l), "ancora da leggere", flush=True); sveglio()
    if os.path.exists(f) and os.path.getsize(f):
        with open(f, "rb+") as v:
            v.seek(-1, 2)
            if v.read(1) != b"\n": v.write(b"\n")
    with Pool(INSIEME) as p, open(f, "a", newline="\n") as out:
        for t, s in p.imap_unordered(pezzo, l):
            if s is None: male += 1
            else: out.write(json.dumps({"t": f"{t[0]}-{t[1]}", "e": 7, "f": s}, separators=(",", ":")) + "\n"); n += 1; e += len(s)
            if (n + male) % 50 == 0:
                out.flush(); d = len(gia) + n; ore = (time.time() - t0) / max(1, n) * (len(tutti) - d) / 3600
                print(f"{d / len(tutti) * 100:5.1f}%   {d} pezzi su {len(tutti)}   case trovate ora: {e}   mancano circa {int(ore)} ore e {int(ore % 1 * 60)} minuti" + (f"   non arrivati: {male}" if male else ""), flush=True)
            if time.time() - t0 > minuti * 60 or male > 100 + n: p.terminate(); break
    print("letti", n, "case", e, "non arrivati", male); return stato(regione)

def consegna(regione):
    os.makedirs("risultato", exist_ok=True); k = 0; w = None
    for f in os.listdir("risultato"): os.remove("risultato/" + f)
    for r in righe(regione):
        if w is None or grandi > 100e6: k += 1; grandi = 0; w and w.close(); w = lzma.open(f"risultato/fabbricati_{regione}_{k}.jsonl.xz", "wt", encoding="utf8", newline="\n")
        w.write(r); grandi += len(r)
    w and w.close(); print("scritti", k, "file nella cartella risultato")

def stato(regione):
    tutti = pezzi(regione); f = f"lavoro/fabbricati_{regione}.jsonl"; g = fatti(f); m = len([t for t in tutti if t not in g]); print("mancano", m, "di", len(tutti))
    if os.environ.get("GITHUB_OUTPUT"): open(os.environ["GITHUB_OUTPUT"], "a").write(f"mancano={m}\n")
    return m

def leggi_stato(): return json.load(open(STATO)) if os.path.exists(STATO) else {}

def scrivi_stato(d):
    os.makedirs(os.path.dirname(STATO), exist_ok=True)
    with open(STATO, "w") as v: json.dump(d, v, indent=1, ensure_ascii=False); v.write("\n")

def prossima():
    """prima quella lasciata a metà, poi quelle mai lette o lette in un modo vecchio, poi quella letta da più tempo se sono passati sei mesi"""
    d = leggi_stato(); r = d.get("regioni", {}); oggi = datetime.date.today()
    if d.get("dal", "") > oggi.isoformat(): return ""
    for n in REGIONI:
        if r.get(n, {}).get("in_corso"): return n
    for n in REGIONI:
        if not r.get(n, {}).get("letta") or (n not in PROVINCE and r[n].get("lettura", 1) < LETTURA): return n
    n = min(REGIONI, key=lambda n: r[n]["letta"])
    return n if (oggi - datetime.date.fromisoformat(r[n]["letta"])).days >= OGNI else ""

def turno(regione, minuti):
    t0 = time.time(); prima = stato(regione); manca = leggi(regione, minuti); tutti = len(pezzi(regione)); d = leggi_stato(); q = d.setdefault("regioni", {}).setdefault(regione, {}); oggi = datetime.date.today().isoformat()
    # finita quando non manca niente, o quando li ha provati tutti e resta fuori qualche pezzo che il servizio non dà
    finita = manca == 0 or (time.time() - t0 < minuti * 60 and manca <= tutti * .002)
    if finita: case = sum(len(json.loads(r)["f"]) for r in righe(regione)); q.pop("in_corso", None); q.pop("pezzi_letti", None); q.pop("nota", None); q.update(letta=oggi, lettura=LETTURA, pezzi=tutti, non_arrivati=manca, case=case)
    else: q.setdefault("in_corso", oggi); q.update(pezzi=tutti, pezzi_letti=tutti - manca)
    scrivi_stato(d)
    if os.environ.get("GITHUB_OUTPUT"): open(os.environ["GITHUB_OUTPUT"], "a").write(f"finita={'si' if finita else 'no'}\navanti={'si' if finita or manca < prima else 'no'}\n")

def controlla(regione, punti=60):
    """la prova a campione: riguarda il catasto in punti a caso, metà in paesi e città e metà in campagna, con riquadri messi in modo diverso da quelli della lettura, e dice quanto le sagome salvate combaciano (1 = nessuna differenza più larga di 20 cm) e quanti fabbricati mancano"""
    import random
    caso = random.Random(datetime.date.today().isoformat() + regione); tutti = {}
    for r in righe(regione):
        d = json.loads(r)
        if d["f"] and "e" in d: tutti[tuple(map(int, d["t"].split("-")))] = len(d["f"])
    l = sorted(tutti, key=tutti.get); densi = l[int(len(l) * .9):]; radi = l[:int(len(l) * .9)]; scelti = caso.sample(densi, min(punti // 2, len(densi))) + caso.sample(radi, min(punti // 2, len(radi)))
    servono = {(x + i, y + j) for x, y in scelti for i in (-1, 0, 1) for j in (-1, 0, 1)}; S = {}
    for r in righe(regione):
        d = json.loads(r); t = tuple(map(int, d["t"].split("-")))
        if t in servono: S[t] = [[(np.array(a, float).reshape(-1, 2) / 10 ** d.get("e", 6)) + (lon(t[0]), lat(t[1])) for a in f] for f in d["f"]]
    voti = []; visti = mancano = 0; peggio = []
    for x, y in scelti:
        c = caso.choice(S[x, y])[0].mean(0); w = 200 / lato(y) * 360 / N; h = 200 / lato(y) * (lat(y) - lat(y + 1)); sx, giu = c - np.array([w, h]) * caso.uniform(.35, .65); P = 2000
        try: im = cv2.imdecode(np.frombuffer(scarica(f"{WMS}&bbox={giu:.9f},{sx:.9f},{giu + h:.9f},{sx + w:.9f}&width={P}&height={P}"), np.uint8), cv2.IMREAD_UNCHANGED)
        except Exception: continue
        if im is None or im.ndim != 3 or im.shape[2] != 4: continue
        m = np.zeros((P, P), np.uint8)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for f in S.get((x + i, y + j), []): cv2.fillPoly(m, [np.round((a - (sx, giu + h)) * (P / w, -P / h) * 16 - 8).astype(np.int32) for a in f], 1, shift=4)
        vero = (im[:, :, 3] > 100).astype(np.uint8); vero[-SCRITTA:] = m[-SCRITTA:] = 0; o = int((vero | m).sum())
        if not o: continue
        v = 1 - float(cv2.morphologyEx(vero ^ m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)).sum()) / o; voti.append(v); peggio.append((round(v, 3), round(float(c[1]), 5), round(float(c[0]), 5)))
        n, L, st, _ = cv2.connectedComponentsWithStats(vero, connectivity=4); presi = np.bincount(L.ravel(), m.ravel(), n)
        for k in range(1, n):
            a, b, e, g, area = st[k]
            if area < 50 or a == 0 or b == 0 or a + e >= P or b + g >= P - SCRITTA: continue
            visti += 1; mancano += presi[k] < area * .5
    q = {"punti": len(voti), "combacia": round(float(np.mean(voti)), 4) if voti else None, "fabbricati_guardati": visti, "mancano": int(mancano), "peggiori": sorted(peggio)[:3]}
    print("controllo a campione:", q); d = leggi_stato(); d["regioni"][regione]["controllo"] = q; scrivi_stato(d)

def dalle_province(regione):
    """le sagome dallo scarico semestrale delle province: i pezzi di particella segnati come fabbricato (S) o tettoia e rudere (T)"""
    import io, zipfile, pyogrio, shapely, catasto
    from pyproj import Transformer
    torna = Transformer.from_crs(25832, 4326, always_xy=True); per = {}; fatte = set(); conta = {}
    def archivi(b):
        """gli archivi in fondo: uno per comune catastale"""
        z = zipfile.ZipFile(b); dentro = [n for n in z.namelist() if n.lower().endswith(".zip")]
        if any(n.lower().endswith(".shp") for n in z.namelist()): yield z
        for n in dentro: yield from archivi(io.BytesIO(z.read(n)))
    for sigla in PROVINCE[regione]:
        visti = set()
        for k, u in enumerate(catasto.zip_tavolari(sigla)):
            f = f"lavoro/{sigla}_{k}.zip"; catasto.curl("-f", "--max-time", "3600", u, out=f)
            if not os.path.exists(f) or not zipfile.is_zipfile(f): raise SystemExit(f"non arrivato: {u}")
            for z in archivi(f):
                for n in z.namelist():
                    b = os.path.basename(n).lower()
                    # lo stesso comune catastale può stare in due archivi
                    if not b.endswith("_vl_parcel_poly.shp") or b in visti: continue
                    visti.add(b); base = n[:-4]; d = "lavoro/comune"; os.makedirs(d, exist_ok=True)
                    for v in os.listdir(d): os.remove(f"{d}/{v}")
                    for v in z.namelist():
                        if v[:-4] == base: open(f"{d}/c{v[-4:].lower()}", "wb").write(z.read(v))
                    m, _, g, c = pyogrio.raw.read(f"{d}/c.shp", encoding="latin1"); t = c[list(m["fields"]).index("PT_FABB")]
                    for p in shapely.get_parts(shapely.make_valid(shapely.from_wkb(g[np.isin(t, ["S", "T"])]))):
                        if p.geom_type != "Polygon" or p.area < MINIMO: continue
                        q = (round(p.centroid.x, 1), round(p.centroid.y, 1), round(p.area))
                        if q in fatte: continue
                        fatte.add(q); conta[sigla] = conta.get(sigla, 0) + 1
                        r = [np.column_stack(torna.transform(*np.array(a.coords)[:-1, :2].T)) for a in (p.exterior, *p.interiors)]
                        cx, cy = (r[0].min(0) + r[0].max(0)) / 2; x, y = int(X(cx)), int(Y(cy))
                        per.setdefault((x, y), []).append([[int(w) for w in np.round((a - (lon(x), lat(y))) * 1e6).ravel()] for a in r])
            os.remove(f)
        print(sigla, len(visti), "comuni catastali,", conta.get(sigla, 0), "case", flush=True)
        if not conta.get(sigla): raise SystemExit(f"nessuna casa da {sigla}: lo scarico è cambiato?")
    with open(f"lavoro/fabbricati_{regione}.jsonl", "w", newline="\n") as o:
        for (x, y), l in sorted(per.items()): o.write(json.dumps({"t": f"{x}-{y}", "f": l}, separators=(",", ":")) + "\n")
    d = leggi_stato(); d.setdefault("regioni", {})[regione] = {"pezzi": len(per), "letta": datetime.date.today().isoformat(), "non_arrivati": 0, "case": sum(conta.values()), "nota": "sagome dallo scarico semestrale delle province di Trento e Bolzano"}; scrivi_stato(d)
    if os.environ.get("GITHUB_OUTPUT"): open(os.environ["GITHUB_OUTPUT"], "a").write("finita=si\n")

def righe(regione):
    for r in open(f"lavoro/fabbricati_{regione}.jsonl", encoding="utf8"):
        try: json.loads(r)
        except Exception: continue
        yield r

if __name__ == "__main__":
    if sys.argv[1] == "leggi":
        if leggi(sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 1e9): sys.exit(2)  # chi lo ha lanciato riprova
    elif sys.argv[1] == "turno" and sys.argv[2] in PROVINCE: dalle_province(sys.argv[2])
    elif sys.argv[1] == "turno": turno(sys.argv[2], float(sys.argv[3]))
    elif sys.argv[1] == "controlla": controlla(sys.argv[2])
    elif sys.argv[1] == "prossima": print(prossima())
    elif sys.argv[1] == "consegna": consegna(sys.argv[2])
    else: stato(sys.argv[2])
