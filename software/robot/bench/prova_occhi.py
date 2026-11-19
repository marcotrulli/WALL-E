"""Prova del modulo OCCHI (occhi.py): formule sicure, forme, variabili, livelli, interpolazione, specchio, animatore, file.   python bench\\prova_occhi.py [-v]"""
import copy
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import occhi as O  # noqa: E402

VERBOSE = "-v" in sys.argv
ko = 0


def verifica(nome, cond, extra=""):
    global ko
    ko += not cond
    if VERBOSE or not cond:
        print(("OK  " if cond else "ERR ") + nome + (f"   [{extra}]" if extra not in ("", None) and not cond else ""))


def px(img, x, y):
    return img.convert("RGB").getpixel((int(x), int(y)))


def liv(*forme, sfondo="#000000", durata=300, interpola=False):
    return {"nome": "1", "durata_ms": durata, "sfondo": sfondo, "interpola": interpola, "forme": list(forme)}


# ============================================================================================================ formule
verifica("formula: numeri e operazioni", O.valuta("2 + 3 * 4") == 14 and O.valuta("(2 + 3) * 4") == 20 and O.valuta("7 // 2") == 3 and O.valuta("7 % 4") == 3)
verifica("formula: variabili", O.valuta("120 + x * 30", {"x": 0.5}) == 135)
verifica("formula: funzioni", O.valuta("max(1, min(5, 3))") == 3 and O.valuta("abs(-4)") == 4 and abs(O.valuta("sin(pi / 2)") - 1) < 1e-9
         and O.valuta("clamp(15, 0, 10)") == 10 and O.valuta("mix(0, 10, 0.5)") == 5 and O.valuta("sqrt(16)") == 4 and O.valuta("round(2.6)") == 3)
verifica("formula: confronti e condizioni", O.valuta("a > 0.5", {"a": 0.7}) == 1 and O.valuta("a > 0.5", {"a": 0.2}) == 0
         and O.valuta("10 if a > 1 else 20", {"a": 2}) == 10 and O.valuta("a > 1 and a < 3", {"a": 2}) == 1)
verifica("formula: divisione per zero non rompe (da' 0)", O.valuta("5 / 0") == 0 and O.valuta("5 % 0") == 0)
verifica("formula: numeri enormi limitati", abs(O.valuta("9999999 * 9999999")) <= 1e6)
for brutta in ["__import__('os').system('dir')", "open('x')", "().__class__", "lambda: 1", "[1,2]", "'ciao'", "x.y", "2 ** 9999", "a[0]", "exec('1')",
               "print(1)", "min(*[1])", "1; 2", "f'{1}'", "sin(1, key=2)", "import os", "(yield)", "x := 1"]:
    try:
        O.valuta(brutta, {"x": 1, "a": 1})
        verifica(f"formula pericolosa/non valida RIFIUTATA: {brutta!r}", False, "accettata!")
    except O.FormulaErrore:
        verifica(f"formula pericolosa/non valida rifiutata: {brutta!r}", True)
    except Exception as ex:
        verifica(f"formula pericolosa: {brutta!r} solleva un'eccezione NON gestita", False, repr(ex))
try:
    O.valuta("y + 1", {"x": 1})
    verifica("variabile sconosciuta: errore chiaro", False)
except O.FormulaErrore as ex:
    verifica("variabile sconosciuta: errore chiaro", "variabile sconosciuta 'y'" in str(ex), str(ex))
verifica("colori", O.colore("#fff") == (255, 255, 255) and O.colore("#ff8000") == (255, 128, 0) and O.colore(None) is None and O.colore("boh") is None
         and O.colore("nessuno", (1, 2, 3)) == (1, 2, 3) and O.esadecimale((255, 0, 16)) == "#ff0010")

# ============================================================================================================ forme
c = O.disegna_livello(liv(O.nuova_forma("cerchio", riempimento="#ff0000", contorno=None, cx=100, cy=100, r=30)))
verifica("cerchio pieno: rosso al centro, nero fuori", px(c, 100, 100) == (255, 0, 0) and px(c, 100, 140) == (0, 0, 0) and px(c, 100, 75) == (255, 0, 0), (px(c, 100, 100), px(c, 100, 140)))
c = O.disegna_livello(liv(O.nuova_forma("cerchio", riempimento=None, contorno="#00ff00", spessore=6, cx=120, cy=120, r=50)))
verifica("cerchio vuoto: contorno verde, centro nero", px(c, 120, 120) == (0, 0, 0) and px(c, 120 + 50, 120)[1] > 150 and px(c, 120 + 50, 120)[0] == 0, (px(c, 120, 120), px(c, 170, 120)))
c = O.disegna_livello(liv(O.nuova_forma("linea", contorno="#ffffff", spessore=8, x1=40, y1=120, x2=200, y2=120)))
verifica("linea: bianca sul percorso, nera sopra", px(c, 120, 120) == (255, 255, 255) and px(c, 120, 100) == (0, 0, 0) and px(c, 120, 123) == (255, 255, 255))
c = O.disegna_livello(liv(O.nuova_forma("linea", contorno="#ffffff", spessore=2, x1=40, y1=120, x2=200, y2=120)))
c2 = O.disegna_livello(liv(O.nuova_forma("linea", contorno="#ffffff", spessore=20, x1=40, y1=120, x2=200, y2=120)))
verifica("linea: lo spessore e' una quota che si cambia (2 px vs 20 px)", px(c, 120, 127) == (0, 0, 0) and px(c2, 120, 127) == (255, 255, 255))
c = O.disegna_livello(liv(O.nuova_forma("rettangolo", riempimento="#0000ff", contorno=None, x=60, y=80, w=120, h=80)))
verifica("rettangolo: pieno dentro, vuoto fuori", px(c, 120, 120) == (0, 0, 255) and px(c, 50, 120) == (0, 0, 0) and px(c, 120, 170) == (0, 0, 0))
c = O.disegna_livello(liv(O.nuova_forma("rettangolo", riempimento="#0000ff", contorno=None, x=60, y=80, w=120, h=80, raggio=30)))
verifica("rettangolo arrotondato: l'angolo e' vuoto", px(c, 62, 82) == (0, 0, 0) and px(c, 120, 120) == (0, 0, 255), px(c, 62, 82))
c = O.disegna_livello(liv(O.nuova_forma("rettangolo", riempimento="#ffffff", contorno=None, x=100, y=110, w=100, h=20, rot=90)))
verifica("rettangolo ruotato di 90 gradi: diventa verticale", px(c, 150, 70) == (255, 255, 255) and px(c, 120, 120) == (0, 0, 0) or px(c, 150, 100) == (255, 255, 255), (px(c, 150, 70), px(c, 120, 120)))
c = O.disegna_livello(liv(O.nuova_forma("ellisse", riempimento="#ffff00", contorno=None, cx=120, cy=120, rx=80, ry=20)))
verifica("ellisse: larga ma bassa", px(c, 120 + 70, 120) == (255, 255, 0) and px(c, 120, 120 + 40) == (0, 0, 0))
c = O.disegna_livello(liv(O.nuova_forma("arco", riempimento=None, contorno="#ffffff", spessore=8, cx=120, cy=120, r=60, a0=0, a1=180)))
verifica("arco 0-180: la meta' bassa (angoli in senso orario da destra)", px(c, 120, 180)[0] > 200 and px(c, 120, 60) == (0, 0, 0), (px(c, 120, 180), px(c, 120, 60)))
c = O.disegna_livello(liv(O.nuova_forma("poligono", riempimento="#ffffff", contorno=None, punti=[[60, 60], [180, 60], [120, 180]])))
verifica("poligono (triangolo)", px(c, 120, 90) == (255, 255, 255) and px(c, 70, 150) == (0, 0, 0))
c = O.disegna_livello(liv(O.nuova_forma("penna", contorno="#ff00ff", spessore=5, punti=[[40, 40], [100, 80], [160, 60], [200, 120]])))
verifica("penna libera: segue i punti", px(c, 100, 80)[0] > 200 and px(c, 100, 200) == (0, 0, 0))
verifica("sfondo colorato", px(O.disegna_livello(liv(sfondo="#102030")), 5, 5) == (16, 32, 48))
verifica("forme sovrapposte: l'ultima e' sopra", px(O.disegna_livello(liv(O.nuova_forma("cerchio", riempimento="#ff0000", contorno=None, r=40),
                                                                       O.nuova_forma("cerchio", riempimento="#00ff00", contorno=None, r=20))), 120, 120) == (0, 255, 0))
t_ = O.disegna_livello(liv(O.nuova_forma("cerchio", riempimento="#ff0000", contorno=None, r=40)), trasparente=True)
verifica("trasparente: RGBA senza sfondo (per la sovrapposizione del livello precedente)", t_.mode == "RGBA" and t_.getpixel((5, 5))[3] == 0 and t_.getpixel((120, 120))[3] == 255)
verifica("immagine di 240x240 e anche di altre misure", O.disegna_livello(liv()).size == (240, 240) and O.disegna_livello(liv(), lato=120).size == (120, 120))
m_ = O.maschera_tonda(O.disegna_livello(liv(sfondo="#ffffff")))
verifica("maschera tonda: angoli neri, centro bianco", px(m_, 2, 2) == (0, 0, 0) and px(m_, 120, 120) == (255, 255, 255))
b = O.a_rgb565(O.disegna_livello(liv(sfondo="#ffffff")))
verifica("RGB565: bianco = 0xFFFF, dimensione 240*240*2", len(b) == 240 * 240 * 2 and b[:2] == b"\xff\xff", b[:4])
verifica("RGB565: rosso = 0xF800 (big-endian) e blu = 0x001F", O.a_rgb565(O.disegna_livello(liv(sfondo="#ff0000")))[:2] == b"\xf8\x00"
         and O.a_rgb565(O.disegna_livello(liv(sfondo="#0000ff")))[:2] == b"\x00\x1f")
verifica("forme con dati rovinati non rompono il disegno", O.disegna_livello(liv({"tipo": "cerchio", "r": "sciocchezze((", "cx": None}, {"tipo": "boh"},
                                                                         {"tipo": "poligono", "punti": [[1]]}, {"tipo": "cerchio", "r": 1e9, "riempimento": "#fff"})).size == (240, 240))

# ============================================================================================================ variabili
esp = {"nome": "occhio con pupilla", "variabili": {"sguardo": {"min": -1, "max": 1, "default": 0}, "apertura": {"min": 0, "max": 1, "default": 1}},
       "occhi": {"sx": {"livelli": [liv(O.nuova_forma("cerchio", id_="pupilla", riempimento="#ffffff", contorno=None, cx="120 + sguardo * 40", cy=120, r=20),
                                        O.nuova_forma("rettangolo", id_="palpebra", riempimento="#ff0000", contorno=None, x=0, y=0, w=240, h="(1 - apertura) * 240",
                                                      visibile="apertura < 1"))]}}}
verifica("variabili: valori di partenza e limiti", O.valori_variabili(esp) == {"sguardo": 0.0, "apertura": 1.0} and O.valori_variabili(esp, {"sguardo": 9})["sguardo"] == 1.0
         and O.valori_variabili(esp, {"sguardo": -9})["sguardo"] == -1.0 and O.valori_variabili(esp, {"inesistente": 5}) == {"sguardo": 0.0, "apertura": 1.0})
L = esp["occhi"]["sx"]["livelli"][0]
v0, v1 = O.valori_variabili(esp), O.valori_variabili(esp, {"sguardo": 1})
verifica("variabile: la pupilla segue 'sguardo' (centro -> a destra di 40 px)", px(O.disegna_livello(L, v0), 120, 120) == (255, 255, 255) and px(O.disegna_livello(L, v1), 160, 120) == (255, 255, 255)
         and px(O.disegna_livello(L, v1), 120, 120) == (0, 0, 0))
vc = O.valori_variabili(esp, {"apertura": 0.5})
verifica("variabile: 'visibile' con condizione (la palpebra compare solo se apertura < 1) e altezza da formula",
         px(O.disegna_livello(L, v0), 20, 10) == (0, 0, 0) and px(O.disegna_livello(L, vc), 20, 10) == (255, 0, 0) and px(O.disegna_livello(L, vc), 20, 150) == (0, 0, 0))
verifica("formula con variabile mancante: la forma usa il valore di partenza e il disegno non si rompe",
         O.disegna_livello(liv(O.nuova_forma("cerchio", cx="manca * 2")), {}).size == (240, 240))

# ============================================================================================================ interpolazione
a = liv(O.nuova_forma("cerchio", id_="occhio", riempimento="#000000", contorno=None, cx=60, cy=120, r=20))
b = liv(O.nuova_forma("cerchio", id_="occhio", riempimento="#ffffff", contorno=None, cx=180, cy=120, r=60), sfondo="#ffffff")
ra, rb = O.risolvi_livello(a, {}), O.risolvi_livello(b, {})
mid = O.interpola(ra, rb, 0.5)
verifica("interpola: a meta' raggio, posizione e colore sono la media", abs(mid["forme"][0]["r"] - 40) < 1e-6 and abs(mid["forme"][0]["cx"] - 120) < 1e-6
         and mid["forme"][0]["riempimento"] == (128, 128, 128) and mid["sfondo"] == (128, 128, 128), mid)
verifica("interpola: t=0 e t=1 sono i due livelli", O.interpola(ra, rb, 0)["forme"][0]["r"] == 20 and O.interpola(ra, rb, 1)["forme"][0]["r"] == 60 and O.interpola(ra, rb, -5)["forme"][0]["r"] == 20
         and O.interpola(ra, rb, 7)["forme"][0]["r"] == 60)
c1 = liv(O.nuova_forma("cerchio", id_="a"), O.nuova_forma("linea", id_="solo_qui"))
c2 = liv(O.nuova_forma("cerchio", id_="a", r=80), O.nuova_forma("rettangolo", id_="solo_la"))
r1, r2 = O.risolvi_livello(c1, {}), O.risolvi_livello(c2, {})
verifica("interpola: una forma che c'e' solo nel primo livello sparisce a meta', una solo nel secondo compare a meta'",
         [f["id"] for f in O.interpola(r1, r2, 0.2)["forme"]] == ["a", "solo_qui"] and [f["id"] for f in O.interpola(r1, r2, 0.8)["forme"]] == ["a", "solo_la"])
verifica("interpola: stesso id ma tipo diverso = due forme diverse (non si confondono)",
         len(O.interpola(O.risolvi_livello(liv(O.nuova_forma("cerchio", id_="x")), {}), O.risolvi_livello(liv(O.nuova_forma("linea", id_="x")), {}), 0.8)["forme"]) == 1)
p1 = liv(O.nuova_forma("penna", id_="p", punti=[[0, 0], [100, 100]]))
p2 = liv(O.nuova_forma("penna", id_="p", punti=[[0, 100], [100, 200]]))
verifica("interpola: stessi punti della penna si muovono", O.interpola(O.risolvi_livello(p1, {}), O.risolvi_livello(p2, {}), 0.5)["forme"][0]["punti"][0] == (0.0, 50.0))

# ============================================================================================================ specchio
sx = O.nuova_forma("cerchio", riempimento="#ffffff", contorno=None, cx=60, cy=100, r=20)
espec = {"nome": "specchiata", "specchia": True, "occhi": {"sx": {"livelli": [liv(sx, O.nuova_forma("rettangolo", riempimento="#ff0000", contorno=None, x=30, y=200, w=40, h=20),
                                                                       O.nuova_forma("arco", riempimento=None, contorno="#00ff00", spessore=6, cx=60, cy=60, r=30, a0=0, a1=90))]}}}
isx, idx = O.disegna_livello(O.livelli_occhio(espec, "sx")[0]), O.disegna_livello(O.livelli_occhio(espec, "dx")[0])
verifica("specchia: il cerchio a x=60 sul destro e' a x=180", px(isx, 60, 100) == (255, 255, 255) and px(idx, 180, 100) == (255, 255, 255) and px(idx, 60, 100) == (0, 0, 0))
verifica("specchia: il rettangolo x=30..70 diventa 170..210", px(isx, 50, 210) == (255, 0, 0) and px(idx, 190, 210) == (255, 0, 0) and px(idx, 50, 210) == (0, 0, 0))
verifica("specchia: l'arco 0-90 (basso a destra) diventa 90-180 (basso a sinistra)", px(isx, 60 + 28, 60 + 10)[1] > 150 and px(idx, 180 - 28, 60 + 10)[1] > 150 and px(idx, 60 + 28, 60 + 10) == (0, 0, 0))
verifica("senza 'specchia' i due occhi sono indipendenti", O.livelli_occhio({"occhi": {"sx": {"livelli": [liv()]}, "dx": {"livelli": [liv(sx), liv()]}}}, "dx").__len__() == 2)

# ============================================================================================================ animatore
tre = {"nome": "tre passi", "fps": 10, "ripeti": 1, "occhi": {"sx": {"livelli": [liv(sfondo="#ff0000", durata=100), liv(sfondo="#00ff00", durata=200), liv(sfondo="#0000ff", durata=300)]}}}
an = O.Animatore(tre, "sx", ss=1)
verifica("animatore: durata totale e livelli nel tempo", an.totale == 600 and px(an.immagine(0), 1, 1) == (255, 0, 0) and px(an.immagine(99), 1, 1) == (255, 0, 0)
         and px(an.immagine(100), 1, 1) == (0, 255, 0) and px(an.immagine(299), 1, 1) == (0, 255, 0) and px(an.immagine(300), 1, 1) == (0, 0, 255))
verifica("animatore: dopo la fine resta l'ultimo livello (ripeti=1)", px(an.immagine(5000), 1, 1) == (0, 0, 255) and an.finita(600) and not an.finita(599))
tre["ripeti"] = 0
an = O.Animatore(tre, "sx", ss=1)
verifica("animatore: ripeti=0 e' un loop", px(an.immagine(600), 1, 1) == (255, 0, 0) and px(an.immagine(750), 1, 1) == (0, 255, 0) and not an.finita(10 ** 9))
tre["ripeti"] = 2
an = O.Animatore(tre, "sx", ss=1)
verifica("animatore: ripeti=2 fa due giri e poi si ferma", px(an.immagine(650), 1, 1) == (255, 0, 0) and px(an.immagine(1199), 1, 1) == (0, 0, 255) and an.finita(1200))
tw = {"nome": "tween", "fps": 10, "ripeti": 1, "occhi": {"sx": {"livelli": [liv(O.nuova_forma("cerchio", id_="c", riempimento="#ffffff", contorno=None, r=20), durata=1000, interpola=True),
                                                                          liv(O.nuova_forma("cerchio", id_="c", riempimento="#ffffff", contorno=None, r=100), durata=500)]}}}
an = O.Animatore(tw, "sx", ss=1)
raggi = [sum(1 for x in range(0, 240) if px(an.immagine(t), x, 120) == (255, 255, 255)) for t in (0, 250, 500, 750, 999)]
verifica("animatore con interpolazione: il cerchio cresce con continuita' (da 20 a 100 di raggio)", raggi == sorted(raggi) and raggi[0] < 60 and raggi[-1] > 150 and len(set(raggi)) >= 4, raggi)
n_cache = len(an._cache)
lungo = {"nome": "lungo", "fps": 25, "ripeti": 1, "occhi": {"sx": {"livelli": [liv(O.nuova_forma("cerchio", id_="c", riempimento="#ffffff", contorno=None, r=20), durata=20000, interpola=True),
                                                                         liv(O.nuova_forma("cerchio", id_="c", riempimento="#ffffff", contorno=None, r=100), durata=500)]}}}
al = O.Animatore(lungo, "sx", ss=1, lato_px=60)
for t_ in range(0, 20000, 40):
    al.immagine(t_)
verifica(f"animatore: la cache e' limitata ({len(al._cache)} immagini dopo 500 fotogrammi di un'animazione di 20 s)", len(al._cache) <= O.CACHE_MAX, len(al._cache))
for t in range(0, 1000, 5):
    an.immagine(t)
verifica(f"animatore: a 10 fps i fotogrammi interpolati sono 10 (non uno per ms): {len(an._cache)}", len(an._cache) <= 11 and n_cache <= 11, len(an._cache))
an.imposta({"x": 1})
verifica("animatore: cambiare le variabili svuota la cache", len(an._cache) == 0)
verifica("animatore: espressione vuota non solleva", O.Animatore({"nome": "vuota", "occhi": {}}, "sx").immagine(0).size == (240, 240))
verifica("animatore: un solo livello con interpola e senza successivo resta fermo", O.Animatore({"nome": "x", "occhi": {"sx": {"livelli": [liv(interpola=True)]}}}, "sx").immagine(100).size == (240, 240))
t0 = time.time()
an = O.Animatore(esp, "sx")
for i in range(40):
    an.imposta({"sguardo": (i % 10) / 5 - 1})
    an.immagine(0)
ms = (time.time() - t0) / 40 * 1000
verifica(f"velocita': {ms:.0f} ms per disegnare un occhio con 2 forme a doppia risoluzione sul PC (< 40 ms)", ms < 40, ms)

# ============================================================================================================ controlli
buona = O.nuova_espressione("occhio base")
buona["occhi"]["sx"]["livelli"][0]["forme"].append(O.nuova_forma("cerchio", id_="a", cx="120 + x", r=30))
buona["variabili"]["x"] = {"min": -10, "max": 10, "default": 0}
verifica("valida: un'espressione buona non ha problemi", O.valida(buona) == [], O.valida(buona))
verifica("valida: la nuova espressione vuota e' valida", O.valida(O.nuova_espressione()) == [])


def male(f, atteso):
    e = copy.deepcopy(buona)
    f(e)
    p = O.valida(e)
    verifica(f"valida: rileva '{atteso}'", any(atteso in x for x in p), p)


male(lambda e: e.update(nome="a"), "nome non valido")
male(lambda e: e.update(nome="x<script>"), "nome non valido")
male(lambda e: e["variabili"].update({"1x": {"min": 0, "max": 1, "default": 0}}), "variabile non valido")
male(lambda e: e["variabili"].update({"sin": {"min": 0, "max": 1, "default": 0}}), "variabile non valido")
male(lambda e: e["variabili"].update({"v": {"min": "a", "max": 1, "default": 0}}), "numeri")
male(lambda e: e["occhi"]["sx"]["livelli"][0]["forme"][0].update(cx="y + 1"), "variabile non definita")
male(lambda e: e["occhi"]["sx"]["livelli"][0]["forme"][0].update(cx="__import__('os')"), "non si puo' usare")
male(lambda e: e["occhi"]["sx"]["livelli"][0]["forme"][0].update(tipo="stella"), "tipo sconosciuto")
male(lambda e: e["occhi"]["sx"]["livelli"][0]["forme"].append(O.nuova_forma("cerchio", id_="a")), "id ripetuto")
male(lambda e: e["occhi"]["sx"]["livelli"][0]["forme"][0].update(riempimento="rosso"), "colore")
male(lambda e: e["occhi"]["sx"]["livelli"][0].update(durata_ms=5), "durata")
male(lambda e: e["occhi"]["sx"]["livelli"][0].update(sfondo="boh"), "sfondo")
male(lambda e: e["occhi"]["sx"].update(livelli=[]), "almeno un livello")
male(lambda e: e.update(fps=500), "fps")
male(lambda e: e.update(ripeti=-1), "ripeti")
male(lambda e: e["occhi"]["sx"].update(livelli=[copy.deepcopy(e["occhi"]["sx"]["livelli"][0]) for _ in range(61)]), "livelli")
male(lambda e: e["occhi"]["sx"]["livelli"][0].update(forme=[O.nuova_forma("cerchio") for _ in range(151)]), "forme")
male(lambda e: e["occhi"]["sx"]["livelli"][0]["forme"].append(O.nuova_forma("penna", id_="p", punti=[[1, 1]] * 401)), "punti")
verifica("valida: con 'specchia' il destro non serve", not O.valida({**buona, "specchia": True, "occhi": {"sx": buona["occhi"]["sx"]}}))
verifica("valida: cose che non sono dizionari non sollevano", O.valida(None) and O.valida("x") and O.valida([]))

d = tempfile.mkdtemp()
pf = os.path.join(d, "sub", "occhi.json")
dati = {"versione": 1, "espressioni": [buona]}
O.salva(dati, pf)
verifica("salva/carica: giro completo (con accenti)", O.carica(pf) == dati and not [f for f in os.listdir(os.path.dirname(pf)) if f.endswith(".tmp")])
buona2 = copy.deepcopy(buona)
buona2["nome"] = "Ciò che è"
O.salva({"versione": 1, "espressioni": [buona2]}, pf)
verifica("salva: i nomi con accenti sopravvivono", O.carica(pf)["espressioni"][0]["nome"] == "Ciò che è")
open(pf, "w").write("{non json")
verifica("carica: file rovinato = nessuna espressione, senza errori", O.carica(pf) == {"versione": 1, "espressioni": []})
verifica("carica: file che non esiste = vuoto", O.carica(os.path.join(d, "non_c_e.json"))["espressioni"] == [])
open(pf, "w").write(json.dumps({"espressioni": [{"nome": "ok"}, "stringa", {"senza_nome": 1}, 5]}))
verifica("carica: elementi strani scartati", [e["nome"] for e in O.carica(pf)["espressioni"]] == ["ok"])
O.salva({"versione": 1, "espressioni": [buona]}, pf)
cat = {"aperti": "occhi normali", "tristi": "tristi"}
O.aggiungi_al_catalogo(cat, {"espressioni": [dict(buona, descrizione="occhio di prova"), dict(buona, nome="aperti", descrizione="finto"),
                                             dict(buona, nome="x<>", descrizione="nome brutto"), dict(buona, nome="senza descrizione", descrizione="")]})
verifica("catalogo: aggiunge le espressioni valide, non sovrascrive i nomi esistenti, scarta le non valide",
         cat.get("occhio base") == "occhio di prova" and cat["aperti"] == "occhi normali" and "x<>" not in cat and cat.get("senza descrizione") == "espressione disegnata a mano", cat)
verifica("trova(): per nome, senza badare alle maiuscole", O.trova("OCCHIO BASE", {"espressioni": [buona]}) is buona and O.trova("boh", {"espressioni": [buona]}) is None)

# ============================================================================================================ occhi di base
import json as _json  # noqa: E402
from PIL import Image as _Im  # noqa: E402

base = O.espressioni_base()
cfg_occhi = _json.load(open(os.path.join(os.path.dirname(HERE), "config", "robot.json"), encoding="utf-8"))["occhi"]
verifica("occhi di base: c'e' un disegno per OGNI nome del catalogo (robot.json)", set(cfg_occhi) <= set(base), set(cfg_occhi) - set(base))
for nome, e in base.items():
    verifica(f"occhi di base '{nome}': valido", O.valida(e) == [], O.valida(e)[:2])
    for lato in ("sx", "dx"):
        an = O.Animatore(e, lato, ss=1)
        px_colorati = int(__import__("numpy").asarray(O.maschera_tonda(an.immagine(0))).any(axis=2).sum())
        verifica(f"occhi di base '{nome}' {lato}: disegna qualcosa dentro il cerchio", px_colorati > (500 if nome == "chiusi" else 1500), px_colorati)
chiusi_px = int(__import__("numpy").asarray(O.disegna_livello(base["chiusi"]["occhi"]["sx"]["livelli"][0], ss=1)).any(axis=2).sum())
aperti_px = int(__import__("numpy").asarray(O.disegna_livello(base["aperti"]["occhi"]["sx"]["livelli"][0], ss=1)).any(axis=2).sum())
verifica("aperti disegna molto piu' di chiusi", aperti_px > 4 * chiusi_px, (aperti_px, chiusi_px))
sx_t, dx_t = (O.disegna_livello(O.livelli_occhio(base["tristi"], lt)[0], ss=1) for lt in ("sx", "dx"))
diff = sum(1 for a_, b_ in zip(sx_t.transpose(_Im.FLIP_LEFT_RIGHT).tobytes(), dx_t.tobytes()) if a_ != b_)
verifica("tristi: l'occhio destro e' lo specchio del sinistro (specchia)", diff < 3000, diff)
sp = O.Animatore(base["spaventati"], "sx", ss=1)
verifica("spaventati: due fotogrammi alternati in loop (tremano)", sp.ripeti == 0 and sp.immagine(0).tobytes() != sp.immagine(80).tobytes() and sp.immagine(0).tobytes() == sp.immagine(140).tobytes())
verifica("espressione_per_nome: la disegnata batte la base", O.espressione_per_nome("aperti", {"espressioni": [dict(O.nuova_espressione("aperti"), descrizione="mia")]})["descrizione"] == "mia"
         and O.espressione_per_nome("aperti", {"espressioni": []})["base"] and O.espressione_per_nome("inesistente", {"espressioni": []}) is None)

print("\nTUTTO OK" if not ko else f"\n{ko} PROBLEMI")
sys.exit(1 if ko else 0)
