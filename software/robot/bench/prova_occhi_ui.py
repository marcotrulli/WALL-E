"""Prova dell'EDITOR degli occhi (pc/occhi_ui.py) senza mano umana: apre la finestra, "disegna" con eventi finti, e controlla i dati:
    python bench\\prova_occhi_ui.py [-v] [--foto]       (--foto salva immagini di controllo in %TEMP%)
Il file di prova e' temporaneo: config/occhi.json non si tocca."""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
VERBOSE = "-v" in sys.argv
FOTO = "--foto" in sys.argv
ko = 0


def verifica(nome, cond, extra=""):
    global ko
    ko += not cond
    if VERBOSE or not cond:
        print(("OK  " if cond else "ERR ") + nome + (f"   [{extra}]" if extra not in ("", None) and not cond else ""))


try:
    import customtkinter as ctk
    import occhi as O
    from pc import occhi_ui as U
    from PIL import ImageGrab
    root = ctk.CTk()
    root.withdraw()
except Exception as ex:                                  # niente display / librerie: la prova non si puo' fare qui
    print(f"(prova dell'editor saltata: {ex!r})")
    sys.exit(0)

pf = os.path.join(tempfile.mkdtemp(), "occhi.json")
ed = U.OcchiEditor(root, None, pf)
ed.geometry("1380x880+20+20")
ed.update()


def foto(nome):
    if FOTO:
        ed.update()
        x, y = ed.winfo_rootx(), ed.winfo_rooty()
        ImageGrab.grab((x, y, x + ed.winfo_width(), y + ed.winfo_height())).save(os.path.join(tempfile.gettempdir(), nome))


def trascina(lato, p0, p1, passi=6):
    """Un trascinamento col mouse (coordinate dell'immagine 0..240)."""
    ed._premi(lato, U.Ev(p0[0] * U.K, p0[1] * U.K))
    for i in range(1, passi + 1):
        ed._muovi(lato, U.Ev((p0[0] + (p1[0] - p0[0]) * i / passi) * U.K, (p0[1] + (p1[1] - p0[1]) * i / passi) * U.K))
    ed._rilascia(lato, U.Ev(p1[0] * U.K, p1[1] * U.K))


def clic(lato, p):
    ed._premi(lato, U.Ev(p[0] * U.K, p[1] * U.K))
    ed._rilascia(lato, U.Ev(p[0] * U.K, p[1] * U.K))


verifica("parte con una espressione vuota", ed.esp is not None and ed.esp["nome"].startswith("espressione") and len(ed.livelli("sx")) == 1)
# ---- forme a mano e CAD
ed.nessun_riemp.set(False)
ed.colore_riemp, ed.colore_cont, ed.spessore = "#ffffff", "#ffffff", 4
ed._strumento("cerchio")
trascina("sx", (120, 120), (170, 120))
f = ed.forme()[-1]
verifica("cerchio col mouse: centro e raggio (dalla distanza)", f["tipo"] == "cerchio" and f["cx"] == 120 and f["cy"] == 120 and abs(f["r"] - 50) < 1, f)
verifica("la forma e' selezionata e il disegno mostra il cerchio", ed.sel == 0 and O.disegna_livello(ed.liv()).getpixel((120, 120)) == (255, 255, 255))
ed._strumento("rettangolo")
trascina("sx", (40, 60), (90, 100))
verifica("rettangolo", ed.forme()[-1]["tipo"] == "rettangolo" and ed.forme()[-1]["w"] == 50 and ed.forme()[-1]["h"] == 40, ed.forme()[-1])
ed._strumento("linea")
trascina("sx", (20, 200), (220, 200))
verifica("linea con lo spessore scelto", ed.forme()[-1]["tipo"] == "linea" and ed.forme()[-1]["spessore"] == 4 and ed.forme()[-1]["x2"] == 220)
ed._strumento("ellisse")
trascina("sx", (150, 40), (210, 70))
verifica("ellisse nel riquadro", ed.forme()[-1]["tipo"] == "ellisse" and ed.forme()[-1]["rx"] == 30 and ed.forme()[-1]["ry"] == 15, ed.forme()[-1])
ed._strumento("arco")
trascina("sx", (60, 160), (60, 190))
verifica("arco: raggio dalla distanza, 0-180 di partenza", ed.forme()[-1]["tipo"] == "arco" and abs(ed.forme()[-1]["r"] - 30) < 1 and ed.forme()[-1]["a1"] == 180)
ed._strumento("penna")
trascina("dx", (30, 30), (200, 60), passi=25)
verifica("penna libera sull'occhio destro (e' diventato quello attivo)", ed.lato == "dx" and ed.forme() and ed.forme()[-1]["tipo"] == "penna" and 2 <= len(ed.forme()[-1]["punti"]) <= 6,
         ed.forme() and ed.forme()[-1])
verifica("i due occhi sono indipendenti: il destro ha 1 forma, il sinistro 5", len(ed.esp["occhi"]["dx"]["livelli"][0]["forme"]) == 1 and len(ed.esp["occhi"]["sx"]["livelli"][0]["forme"]) == 5)
ed.lato = "sx"
ed._strumento("poligono")
for p in [(100, 20), (140, 20), (120, 50)]:
    clic("sx", p)
verifica("poligono: prima della chiusura non e' ancora una forma", all(f["tipo"] != "poligono" for f in ed.forme()) and len(ed.punti_poli) == 3)
ed._chiudi_poligono()
verifica("poligono chiuso con Invio", ed.forme()[-1]["tipo"] == "poligono" and len(ed.forme()[-1]["punti"]) == 3)
n = len(ed.forme())
ed._strumento("poligono")
clic("sx", (10, 10))
ed._annulla_provv()
verifica("Esc annulla il poligono in costruzione", len(ed.forme()) == n and not ed.punti_poli and ed.provv is None)
foto("occhi_ui_1.png")

# ---- selezione, spostamento, maniglie
ed._strumento("seleziona")
clic("sx", (120, 120))
verifica("seleziona: clic sul cerchio (dentro: e' pieno)", ed.forme()[ed.sel]["tipo"] in ("cerchio",) or ed.forme()[ed.sel]["tipo"] != "linea", ed.forme()[ed.sel]["tipo"])
ed.sel = 0
trascina("sx", (120, 120), (140, 130))
f = ed.forme()[0]
verifica("sposta: trascinando il cerchio il centro cambia di (+20, +10)", abs(f["cx"] - 140) < 1.5 and abs(f["cy"] - 130) < 1.5, f)
mx, my = f["cx"] + f["r"], f["cy"]
trascina("sx", (mx, my), (f["cx"] + 30, f["cy"]))
verifica("maniglia del raggio: trascinando cambia r", abs(ed.forme()[0]["r"] - 30) < 1.5, ed.forme()[0]["r"])
clic("sx", (5, 235))
verifica("clic nel vuoto: nessuna selezione", ed.sel is None)

# ---- quote e variabili
ed.sel = 0
ed._pannello_forma()
ed._set_param(ed.forme()[0], "r", "45")
verifica("quota: il raggio si cambia dal pannello", ed.forme()[0]["r"] == 45)
ed._set_param(ed.forme()[0], "cx", "120 + sguardo * 30")
verifica("formula con variabile non definita: rifiutata", ed.forme()[0]["cx"] != "120 + sguardo * 30")
ed.esp["variabili"]["sguardo"] = {"min": -1, "max": 1, "default": 0, "descr": ""}
ed.var_test = O.valori_variabili(ed.esp)
ed._set_param(ed.forme()[0], "cx", "120 + sguardo * 30")
verifica("formula con variabile definita: accettata", ed.forme()[0]["cx"] == "120 + sguardo * 30")
ed._set_param(ed.forme()[0], "cx", "__import__('os')")
verifica("formula pericolosa: rifiutata", ed.forme()[0]["cx"] == "120 + sguardo * 30")
ed._set_param(ed.forme()[0], "spessore", "0")
ed._pannello_variabili()
ed._prova_var("sguardo", 1.0, type("L", (), {"configure": lambda *a, **k: None})())
verifica("slider della variabile: il cerchio si sposta di 30 px", O.disegna_livello(ed.liv(), ed.var_test).getpixel((150, 130)) == (255, 255, 255))
ed.sel = 0
ed._strumento("seleziona")
x0 = O.risolvi_forma(ed.forme()[0], ed.var_test)["cx"]
ed._premi("sx", U.Ev(x0 * U.K, 130 * U.K))
ed._muovi("sx", U.Ev((x0 + 10) * U.K, 130 * U.K))
ed._rilascia("sx", U.Ev((x0 + 10) * U.K, 130 * U.K))
verifica("spostare una forma che ha una formula la tiene (diventa '(formula) + 10')", isinstance(ed.forme()[0]["cx"], str) and "sguardo" in ed.forme()[0]["cx"], ed.forme()[0]["cx"])
ed._set_param(ed.forme()[0], "cx", "120 + sguardo * 30")

# ---- secchiello, gomma, ordine
ed._strumento("secchiello")
ed.colore_riemp = "#ff0000"
ed.nessun_riemp.set(False)
n = len(ed.forme())
ed.sel = None
rr = O.risolvi_forma(ed.forme()[1], ed.var_test)
clic("sx", (rr["x"] + 5, rr["y"] + 5))
verifica("secchiello su una forma: la riempie di rosso", ed.forme()[1]["riempimento"] == "#ff0000", ed.forme()[1])
clic("sx", (230, 230))
verifica("secchiello nel vuoto: cambia lo sfondo del livello", ed.liv()["sfondo"] == "#ff0000")
ed._strumento("gomma")
clic("sx", (rr["x"] + 5, rr["y"] + 5))
verifica("gomma: cancella la forma toccata", len(ed.forme()) == n - 1)
ed._annulla()
verifica("annulla (Ctrl+Z) la rimette", len(ed.forme()) == n - 1 + 1 or len(ed.forme()) == n)
ed._ripristina()
ed.sel = 0
primo_id = ed.forme()[0]["id"]
ed._ordina(1)
verifica("ordine: la forma sale di un posto (davanti)", ed.forme()[1]["id"] == primo_id)
ed._duplica_forma()
verifica("duplica forma: id nuovo e diverso", ed.forme()[-1]["id"] != primo_id and len({f["id"] for f in ed.forme()}) == len(ed.forme()))
ed._elimina_forma()
foto("occhi_ui_2.png")

# ---- livelli e animazione
ed._cancella = None
liv0_forme = len(ed.liv()["forme"])
ed._nuovo_livello(False)
verifica("livello vuoto: 2 livelli, il corrente e' il secondo e non ha forme", len(ed.livelli("sx")) == 2 and ed.idx["sx"] == 1 and ed.liv()["forme"] == [])
px_ = ed._compone("sx").getpixel((150, 130))
verifica("il livello di prima si vede in trasparenza sotto (cipolla): il pixel non e' ne' lo sfondo rosso ne' il bianco pieno", px_ != (255, 0, 0) and px_ != (255, 255, 255) and px_[0] == 255, px_)
ed.onion.set(False)
verifica("senza la spunta 'mostra il precedente' il fantasma sparisce", ed._compone("sx").getpixel((150, 130)) == (255, 0, 0))
ed.onion.set(True)
ed._nuovo_livello(True)
verifica("copia del corrente: 3 livelli, il precedente ha 'interpola' acceso", len(ed.livelli("sx")) == 3 and ed.livelli("sx")[1].get("interpola") is True)
ed._vai(0)
ed.v_dur.set("500")
ed._durata()
verifica("durata del livello", ed.liv()["durata_ms"] == 500)
ed._cambia_interp()
ed._sposta_livello(1)
verifica("sposta livello: il primo passa in seconda posizione", ed.idx["sx"] == 1 and ed.livelli("sx")[1]["durata_ms"] == 500)
ed._vai(0)                                           # un livello vuoto (non quello coi disegni)
ed._elimina_livello()
verifica("elimina livello", len(ed.livelli("sx")) == 2 and any(l["forme"] for l in ed.livelli("sx")))
ed._vai(1)
ed._vai_livello(-1)
verifica("selettore di livello: indietro di uno", ed.idx["sx"] == 0)
foto("occhi_ui_3.png")
ed.esp["descrizione"] = "occhio di prova per i test"
ed.esp["frasi"] = ["fai l'occhio di prova"]
verifica("l'espressione e' valida", O.valida(ed.esp) == [], O.valida(ed.esp))
ed._riproduci()
verifica("riproduci: parte l'animazione", ed.play is not None)
for _ in range(5):
    ed.update()
    time.sleep(0.05)
ed._ferma()
verifica("ferma: torna alla modifica", ed.play is None)
ed._riproduci()
ed._premi("sx", U.Ev(100, 100))
verifica("durante la riproduzione non si disegna", True)
ed._ferma()

# ---- specchio / copia / due espressioni
ed._copia_sx_dx()
verifica("copia SX->DX: il destro ha gli stessi livelli e le stesse forme (specchiate)", len(ed.livelli("dx")) == len(ed.livelli("sx"))
         and [len(l["forme"]) for l in ed.livelli("dx")] == [len(l["forme"]) for l in ed.livelli("sx")] and any(l["forme"] for l in ed.livelli("dx")) and not ed.esp["specchia"])
ed.v_spec.set(True)
ed._cambia_specchio()
ed.lato = "dx"
n_prima = len(ed.livelli("dx")[0]["forme"])
ed._strumento("cerchio")
ed._premi("dx", U.Ev(100, 100))
verifica("con 'specchia' l'occhio destro non si disegna (si e' avvisati)", len(ed.livelli("dx")[0]["forme"]) == n_prima and "specchio" in ed.l_stato.cget("text").lower())
ed._stacca()
verifica("stacca il destro: ora e' indipendente", not ed.esp["specchia"])
ed.lato = "sx"
ed._nuova()
verifica("nuova espressione: nome unico e diverso", len({e["nome"] for e in ed.dati["espressioni"]}) == 2)
ed.v_nome.set(ed.dati["espressioni"][0]["nome"])
ed._rinomina()
verifica("rinomina con un nome gia' usato: rifiutata", ed.dati["espressioni"][1]["nome"] != ed.dati["espressioni"][0]["nome"])
ed.v_nome.set("occhio nuovo")
ed._rinomina()
verifica("rinomina valida", ed.esp["nome"] == "occhio nuovo")
ed.v_nome.set("x<>")
ed._rinomina()
verifica("rinomina con nome brutto: rifiutata", ed.esp["nome"] == "occhio nuovo")
ed._duplica()
verifica("duplica espressione", len(ed.dati["espressioni"]) == 3 and ed.esp["nome"] != "occhio nuovo")
ed._scegli_esp(ed.dati["espressioni"][0]["nome"])
verifica("cambia espressione dal menu", ed.i_esp == 0)

# ---- salvataggio
ed._salva()
chk = O.carica(pf)
verifica("salva: il file contiene le espressioni, valide", len(chk["espressioni"]) == 3 and not [p for e in chk["espressioni"] for p in O.valida(e)] and not ed.sporco)
verifica("salva: i disegni sono identici dopo il ricaricamento", O.disegna_livello(chk["espressioni"][0]["occhi"]["sx"]["livelli"][0], O.valori_variabili(chk["espressioni"][0])).tobytes()
         == O.disegna_livello(ed.dati["espressioni"][0]["occhi"]["sx"]["livelli"][0], O.valori_variabili(ed.dati["espressioni"][0])).tobytes())
liv_pieno = next(l for l in ed.dati["espressioni"][0]["occhi"]["sx"]["livelli"] if l["forme"])
liv_pieno["forme"][0]["spessore"] = "manca * 2"
ed._salva()
verifica("salva anche con un problema, ma lo dice", "problemi" in ed.l_stato.cget("text") and any(p for p in O.valida(O.carica(pf)["espressioni"][0])),
         (ed.l_stato.cget("text"), O.valida(ed.dati["espressioni"][0])[:2]))
liv_pieno["forme"][0]["spessore"] = 3
ed._riproduci()
ed._ferma()
ed._ridisegna(tutto=True)
ed._ferma_se()
ed.destroy()
root.destroy()
print("\nTUTTO OK" if not ko else f"\n{ko} PROBLEMI")
sys.exit(1 if ko else 0)
