"""Prova della MEMORIA RAG, delle persone e della curiosita', senza robot e senza camera:  python bench\\prova_memoria.py [-v]

  1. memoria: episodi con i passi in ordine, esiti, persone, fatti, volti (impronte), ricerca RAG, contesto per l'LLM, pulizia;
  2. persone: nomi e fatti estratti dalle frasi (e quelle che NON devono esserlo);
  3. presenza: scenari completi con volti finti (impronte casuali) e orologio finto: nuova persona -> domanda -> nome -> fatto ->
     riconoscimento -> saluto, persone simili, limiti alle domande, nessuna domanda durante una missione;
  4. volti VERI: i modelli YuNet+SFace (se ci sono) su un'immagine con due persone: stessa persona = vicina, persone diverse = lontane.
"""
import os
import sys
import tempfile

import numpy as np

os.environ["WALLE_MEMORIA"] = os.path.join(tempfile.mkdtemp(), "prova.db")       # PRIMA di importare pc.memoria
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from pc import persone  # noqa: E402
from pc.memoria import Memoria, esito_missione, parole_chiave, quando  # noqa: E402
from pc.persone import estrai_fatto, estrai_nome, estrai_ricorda  # noqa: E402
from pc.presenza import Presenza  # noqa: E402

VERBOSE = "-v" in sys.argv
ko = 0


def verifica(nome, cond, extra=""):
    global ko
    ko += not cond
    if VERBOSE or not cond:
        print(("OK  " if cond else "ERR ") + nome + (f"   [{extra}]" if extra not in ("", None) and not cond else ""))


# =========================================================================================================== 1) memoria
m = Memoria(":memory:")
m.da_registro("missione_inizio", {"tipo": "cerca", "obiettivo": "la palla rossa"}, "r1")
for i, (mo, os_) in enumerate([("esplora", "vedo un divano"), ("gira_destra", "cerco la palla"), ("vai_verso", "vedo la palla sul tappeto")]):
    m.da_registro("passo_missione", {"risposta": {"modo_pilota": mo, "bersaglio": "sports ball" if i == 2 else "nessuno", "osservazione": os_}}, f"p{i}")
m.da_registro("missione_fine", {"tipo": "cerca", "motivo": "obiettivo raggiunto", "passi": 3, "durata_s": 41}, "r2")
e = m.recenti(1)[0]
verifica("missione: esito ok", e["esito"] == "ok" and e["tipo"] == "missione", e)
verifica("missione: 3 passi nell'ordine giusto", [p.split(" — ")[0] for p in e["passi"]] == ["esplora", "gira_destra", "vai_verso sports ball"], e["passi"])
m.da_registro("missione_inizio", {"tipo": "avanti", "obiettivo": "arrivare davanti alla porta"}, "r3")
m.da_registro("missione_fine", {"tipo": "avanti", "motivo": "ostacolo davanti", "passi": 1, "durata_s": 9}, "r4")
e = m.recenti(1)[0]
verifica("missione bloccata: fallita con lezione", e["esito"] == "fallita" and "ostacolo" in e["lezione"], e)
m.da_registro("missione_inizio", {"tipo": "esplora", "obiettivo": "esplorare la casa"}, "r5")
m.da_registro("missione_inizio", {"tipo": "cerca", "obiettivo": "le chiavi"}, "r6")
verifica("una missione che parte mentre un'altra e' in corso chiude la prima come interrotta",
         [x["esito"] for x in m.recenti(2)] == ["in corso", "interrotta"], [x["esito"] for x in m.recenti(2)])
m.da_registro("missione_fine", {"tipo": "cerca", "motivo": "stop a voce", "passi": 0, "durata_s": 3}, "r7")
verifica("fine senza inizio non rompe niente", m.da_registro("missione_fine", {"tipo": "x", "motivo": "x"}, "r8") is None)
for motivo, atteso in [("obiettivo raggiunto", "ok"), ("ostacolo davanti", "fallita"), ("tempo scaduto", "parziale"), ("guasto: WATCHDOG", "fallita"),
                       ("nuova missione", "interrotta"), ("chiesto a voce", "interrotta"), ("stop", "interrotta"), ("", "interrotta")]:
    verifica(f"esito '{motivo}' -> {atteso}", esito_missione(motivo)[0] == atteso, esito_missione(motivo))
m.da_registro("corpo", {"frase": "fai un quadrato", "azione": {"descr": "quadrato", "sequenza": []}, "ok": True, "errore": ""}, "c1")
m.da_registro("corpo", {"frase": "che ore sono", "azione": {"descr": "ora", "info": ["12:00"]}, "ok": True, "errore": ""}, "c2")
n = m.statistiche()["episodi"]
m.da_registro("corpo", {"frase": "gira a destra", "azione": {"descr": "giro", "gira": {"dir": "DX", "gradi": 90, "vel": 40}}, "ok": False, "errore": "rifiutato"}, "c3")
e = m.recenti(1)[0]
verifica("azione rifiutata: fallita con motivo", e["tipo"] == "azione" and e["esito"] == "fallita" and "rifiutata" in e["lezione"], e)
verifica("le azioni solo-informazione (che ore sono) non sono ricordi", n == m.statistiche()["episodi"] - 1, n)
m.da_registro("decisione", {"frase": "come stai oggi", "da_robot": False, "risposta": {"comportamento": "felice", "emozione": "Felice", "parla": ""}}, "d1")
m.da_registro("decisione", {"frase": "[evento]", "da_robot": True, "risposta": {}}, "d2")
verifica("le decisioni da evento del robot non sono dialoghi", len(m.recenti(10, tipi=("dialogo",))) == 1)
m.da_registro("giudizio", {"rif": "d1", "voto": -1, "correzione": "dire che sta bene"})
e = m.recenti(1, tipi=("dialogo",))[0]
verifica("giudizio negativo: importanza alta e lezione", e["importanza"] >= 0.9 and "dire che sta bene" in e["lezione"], e)
m.da_registro("evento", {"evento": "FORZA", "parte": "spalla"}, None)
m.da_registro("evento", {"evento": "TEMP_ALTA"}, None)
m.da_registro("evento", {"evento": "BANALE"}, None)
verifica("eventi: solo quelli importanti", len(m.recenti(10, tipi=("evento",))) == 2)
m.da_registro("piano_ia", {"richiesta": "vai verso le gambe di una persona", "gruppo": {"nome": "gambe", "fasi": [{"nome": "scansiona"}, {"nome": "raggiungi"}]}}, "pl")
verifica("piano dell'IA: i passi sono le fasi", m.recenti(1)[0]["passi"] == ["scansiona", "raggiungi"], m.recenti(1)[0])
m.da_registro("tipo_che_non_esiste", {"x": 1}, "zz")
m.da_registro("passo_missione", {"risposta": "non un dizionario"}, "yy")
m.da_registro("corpo", {"azione": "stringa"}, "xx")
verifica("voci strane del registro non sollevano eccezioni", True)

# --- RAG
def primo(q, **kw):
    r = m.cerca(q, **kw)
    return r[0] if r else None


r = primo("com'e' andata la ricerca della palla")
verifica("RAG: 'la ricerca della palla' trova la missione cerca (sinonimo ricerca=cerca)", r and "palla" in r["testo"] and r["tipo"] == "missione", r)
r = primo("che compito era quello della porta")
verifica("RAG: 'la porta' trova la missione bloccata", r and "porta" in r["testo"], r)
r = primo("ricordi qualche missione fallita")
verifica("RAG: 'missione fallita' mette in testa quella fallita", r and "ostacolo" in r["testo"], r)
verifica("RAG: domanda senza niente di pertinente = nessun risultato", m.cerca("qualcosa di inesistente come l'ippopotamo") == [])
verifica("RAG: domanda vuota o solo parole vuote = nessun risultato", m.cerca("") == [] and m.cerca("il la di che") == [])
verifica("RAG: query con caratteri strani non rompe FTS", isinstance(m.cerca('palla" OR * ( ) NEAR'), list))
verifica("RAG: k limita i risultati", len(m.cerca("missione", k=1)) == 1)
verifica("parole_chiave toglie le parole vuote", parole_chiave("Che cosa piace a Marco? il caffè!") == ["piace", "marco", "caffe"], parole_chiave("Che cosa piace a Marco? il caffè!"))
c = m.contesto("cerca di nuovo la palla")
verifica("contesto: contiene il ricordo della ricerca e i recenti", "palla" in c and "RECENTE" in c, c)
verifica("contesto: rispetta il limite di caratteri", len(m.contesto("missione palla porta", max_chars=200)) <= 200)
verifica("contesto vuoto con memoria vuota", Memoria(":memory:").contesto("ciao") == "")
verifica("quando(): adesso / minuti / ieri", quando(__import__("time").time() - 10) == "adesso" and "minuti" in quando(__import__("time").time() - 600)
         and quando(__import__("time").time() - 90000).startswith(("ieri", "oggi")))

# --- persone, fatti, volti
rng = np.random.default_rng(1)
va, vb = rng.normal(size=128), rng.normal(size=128)
pid = m.persona_crea("marco")
verifica("persona: nome normalizzato", m.persona(pid)["nome"] == "Marco")
verifica("persona: stesso nome = stessa persona", m.persona_crea("MARCO") == pid and m.persona_crea("Marco") == pid)
verifica("persona: nomi non validi rifiutati", m.persona_crea("") is None and m.persona_crea("x") is None and m.persona_crea("a" * 40) is None
         and m.persona_crea("123") is None)
verifica("nome: tolti i caratteri strani", m.pulisci_nome("  <Marco>;DROP TABLE  ") == "Marco Drop Table" or m.pulisci_nome("Mar'co") == "Mar'co")
f1 = m.fatto_aggiungi(pid, "Marco ha detto: mi piace il caffè senza zucchero")
verifica("fatto: doppione = stessa riga", m.fatto_aggiungi(pid, "Marco ha detto: mi piace il caffe' senza zucchero".replace("'", "")) in (f1, None) or len(m.fatti(pid)) <= 2)
n0 = len(m.fatti(pid))
m.fatto_aggiungi(pid, "Marco ha detto: mi piace il caffè senza zucchero")
verifica("fatto: lo stesso fatto non si duplica", len(m.fatti(pid)) == n0, len(m.fatti(pid)))
m.fatto_aggiungi(pid, "Marco ha un cane che si chiama Briciola")
p2 = m.persona_crea("Giulia")
m.fatto_aggiungi(p2, "Giulia ha detto: adoro il tè verde")
r = primo("cosa beve Marco")
verifica("RAG persone: 'cosa beve Marco' trova il caffe'", r and "caffè" in r["testo"], r)
r = primo("tè verde")
verifica("RAG persone: 'te verde' trova Giulia (accento ignorato)", r and "Giulia" in r["testo"], r)
r = primo("chi ha un cane")
verifica("RAG persone: 'chi ha un cane' trova Briciola", r and "Briciola" in r["testo"], r)
c = m.contesto("cosa gli piace? il caffe", persone=[pid])
verifica("contesto con la persona presente: nome, visite e fatti", "PERSONA Marco" in c and "caffè" in c and "Briciola" in c, c)
verifica("contesto: un fatto gia' nella riga PERSONA non si ripete come RICORDO", c.count("senza zucchero") == 1, c)
verifica("contesto: il testo dei fatti non ha il nome duplicato", "Marco Marco" not in c, c)
m.volto_aggiungi(pid, va + rng.normal(size=128) * 0.2)
m.volto_aggiungi(p2, vb)
t = m.riconosci(va + rng.normal(size=128) * 0.2)
verifica("riconosci: la persona giusta con somiglianza alta", t[0] == pid and t[2] > 0.8, t)
t = m.riconosci(rng.normal(size=128))
verifica("riconosci: un volto sconosciuto ha somiglianza bassa", t[2] < 0.3, t)
verifica("riconosci: memoria senza volti", Memoria(":memory:").riconosci(va) == (None, None, -1.0))
for _ in range(30):
    m.volto_aggiungi(pid, va + rng.normal(size=128) * 0.6)
verifica("volti: al massimo 16 per persona", m._q("SELECT COUNT(*) c FROM volti WHERE persona_id=?", (pid,), uno=True)["c"] <= 16)
sn = m.statistiche()
m.persona_elimina(pid)
s2 = m.statistiche()
verifica("persona_elimina: via la persona, i fatti e i volti", s2["persone"] == sn["persone"] - 1 and s2["fatti"] == sn["fatti"] - 2 and s2["volti"] == 1, (sn, s2))
verifica("persona_elimina: i suoi fatti non si trovano piu'", primo("caffe") is None and primo("Briciola") is None)
verifica("persona_elimina: i ricordi non-personali restano", primo("palla") is not None)

# --- pulizia e disco
mp = Memoria(":memory:")
adesso = __import__("time").time()
eid = mp.episodio_unico("dialogo", "vecchio", "ok", testo="un dialogo vecchio")
mp._w("UPDATE episodi SET t=? WHERE id=?", (adesso - 90 * 86400, eid))
eid2 = mp.episodio_unico("missione", "vecchia", "ok", testo="una missione vecchia")
mp._w("UPDATE episodi SET t=? WHERE id=?", (adesso - 90 * 86400, eid2))
verifica("pulisci: dimentica i dialoghi vecchi ma non le missioni", mp.pulisci() == 1 and mp.statistiche()["episodi"] == 1)
verifica("pulisci: i dialoghi cancellati non si trovano piu'", all(x["tipo"] != "dialogo" for x in mp.cerca("dialogo vecchio")) and len(mp.cerca("missione vecchia")) == 1)
d = tempfile.mkdtemp()
pth = os.path.join(d, "sotto", "m.db")
a1 = Memoria(pth)
a1.persona_crea("Persistente")
a1.con.close()
a2 = Memoria(pth)
verifica("la memoria sopravvive alla chiusura (file su disco)", a2.persona_per_nome("Persistente") is not None)
a2.con.close()

# =========================================================================================================== 2) persone: parsing
for frase, atteso, nome in [("Mi chiamo Marco", False, "Marco"), ("mi chiamo marco", False, "Marco"), ("Il mio nome è Giulia Bianchi", False, "Giulia Bianchi"),
                            ("Chiamami Gigi", False, "Gigi"), ("Marco", True, "Marco"), ("marco rossi", True, "Marco Rossi"), ("Sono Luca", True, "Luca"),
                            ("sono luca", True, "Luca"), ("Sono Marco e ho 30 anni", True, "Marco"), ("Marco, piacere", True, "Marco"),
                            ("Mi chiamano Pippo", False, "Pippo"), ("Io sono Anna", False, "Anna"), ("mi chiamo Marco e ho trent'anni", False, "Marco"),
                            ("Sono Anna.", True, "Anna")]:
    verifica(f"nome {frase!r} (atteso={atteso}) -> {nome}", estrai_nome(frase, atteso) == nome, estrai_nome(frase, atteso))
for frase, atteso in [("Sono stanco", True), ("sono stanco", False), ("No", True), ("boh", True), ("Ciao", True), ("vai avanti", True), ("sono Marco", False),
                      ("Marco", False), ("Come ti chiami?", True), ("non voglio dirtelo", True), ("Piacere", True), ("sono", True), ("mi chiamo X", False),
                      ("Sono contento di vederti", True), ("grazie mille", True), ("", True), ("cerca la palla", True), ("alza il braccio", True)]:
    verifica(f"NON e' un nome: {frase!r} (atteso={atteso})", estrai_nome(frase, atteso) is None, estrai_nome(frase, atteso))
for frase in ["mi piace il caffè", "Non mi piacciono i ragni", "adoro la pizza con le acciughe", "ho un cane che si chiama Briciola", "ho due figli",
              "ho 35 anni", "il mio colore preferito è il blu", "il mio compleanno è il 3 marzo", "vivo a Milano", "lavoro come medico", "faccio il pizzaiolo",
              "domani ho un esame", "sono un medico", "sono nato a Roma", "studio ingegneria", "la mia macchina è rossa"]:
    verifica(f"fatto personale: {frase!r}", estrai_fatto(frase) is not None, estrai_fatto(frase))
for frase in ["ho fame", "ho sonno", "ti piace il caffè?", "che cosa mi piace?", "vai avanti", "mi piace", "cerca la palla", "alza il braccio destro", "come stai",
              "ho un problema", "grazie", "", "dove vivi?", "sai chi sono?", "fai un quadrato", "amo?"]:
    verifica(f"NON e' un fatto: {frase!r}", estrai_fatto(frase) is None, estrai_fatto(frase))
verifica("ricorda: 'ricordati che ...'", estrai_ricorda("Ricordati che domani ho un esame") == "domani ho un esame")
verifica("ricorda: 'tieni a mente che ...'", estrai_ricorda("tieni a mente che odio i ragni") == "odio i ragni")
verifica("ricorda: 'ricordi la palla?' non e' un ordine", estrai_ricorda("ricordi la palla?") is None and estrai_ricorda("ricordati") is None)


# =========================================================================================================== 3) presenza (volti finti, orologio finto)
class Robot:
    def __init__(self):
        self.chat, self.esprimi_calls = [], []

    def show(self, fase=None, testo=None, chat=None, tipo="sys"):
        if chat:
            self.chat.append((tipo, chat))
        return True

    def esprimi(self, **k):
        self.esprimi_calls.append(k)
        return True, ""


class FakeVolti:
    disponibile = True


CAT = {"comportamenti": {"curioso": "", "saluto": "", "felice": ""}, "occhi": {"curiosi": "", "felici": "", "aperti": ""},
       "emozioni": {"Curioso": ["c1.mp3"], "Felice": ["f1.mp3"], "Triste": ["t1.mp3"]}}


def faccia(emb, box=(300, 200, 90, 100), ok=True, impara=True):
    return {"box": box, "score": 0.95, "nitidezza": 90.0, "emb": emb / np.linalg.norm(emb), "ok": ok, "impara": impara}


def nuovo_mondo():
    mem = Memoria(":memory:")
    robot = Robot()
    t = {"t": 1000.0}
    pr = Presenza(mem, FakeVolti(), robot, CAT, orologio=lambda: t["t"])
    persone.STATO.update({"corrente": None, "t": 0.0, "presenti": {}})
    return mem, robot, pr, t


def guarda(pr, t, emb, secondi=3.0, passo=0.4, **kw):
    fine = t["t"] + secondi
    while t["t"] < fine:
        pr.elabora([faccia(emb + rng.normal(size=128) * 0.12, **kw)], t["t"])
        t["t"] += passo


def passa(pr, t, secondi):
    fine = t["t"] + secondi
    while t["t"] < fine:
        pr.elabora([], t["t"])
        t["t"] += 0.5


A, B = rng.normal(size=128), rng.normal(size=128)
mem, robot, pr, t = nuovo_mondo()
aperture = []
pr.on_attesa = aperture.append
guarda(pr, t, A, 3.0)
verifica("presenza: un volto nuovo stabile genera l'evento 'nuovo'", any(e[0] == "nuovo" for e in pr.eventi), pr.eventi)
verifica("presenza: WALL-E chiede il nome (frase in italiano sul display, tipo 'say')",
         any(tp == "say" and "chiami" in c for tp, c in robot.chat), robot.chat)
verifica("presenza: con un verso curioso e il gesto curioso", robot.esprimi_calls and robot.esprimi_calls[-1].get("emozione") == "Curioso"
         and robot.esprimi_calls[-1].get("comportamento") == "curioso" and robot.esprimi_calls[-1].get("suono") == "c1.mp3", robot.esprimi_calls)
verifica("presenza: in attesa del nome", pr.attesa and pr.attesa["tipo"] == "nome", pr.attesa)
verifica("presenza: avvisa l'assistente di ascoltare la risposta senza 'Wall-E' (finestra di conversazione)", aperture and aperture[0] == 30, aperture)
guarda(pr, t, A, 5.0)
verifica("presenza: la domanda si fa UNA volta sola per quel volto", sum("chiami" in c for tp, c in robot.chat) == 1, robot.chat)
r = pr.ascolta("Wall-E, Marco", t["t"])
verifica("nome detto: gestito (non va all'IA) e persona creata (anche con 'Wall-E,' davanti)", r and r["_corpo"] and mem.persona_per_nome("Marco") is not None, r)
pidM = mem.persona_per_nome("Marco")["id"]
verifica("nome detto: volto imparato (impronte salvate)", mem._q("SELECT COUNT(*) c FROM volti WHERE persona_id=?", (pidM,), uno=True)["c"] >= 2)
verifica("nome detto: 'Piacere, Marco... cosa ti piace?' sul display", any("Marco" in c and ("piace" in c.lower() or "racconti" in c.lower()) for tp, c in robot.chat), robot.chat)
verifica("nome detto: Marco e' la persona corrente", persone.persona_corrente() == pidM)
verifica("nome detto: resta un ricordo dell'incontro", any(e["tipo"] == "incontro" for e in mem.recenti(5)))
r = pr.ascolta("mi piace il caffè senza zucchero", t["t"])
verifica("risposta alla curiosita': gestita e salvata come fatto", r and any("caffè" in f["testo"] for f in mem.fatti(pidM)), r)
verifica("risposta: WALL-E ringrazia sul display", any("Marco" in c or "Interessante" in c or "Lo segno" in c or "ricordo" in c.lower() for tp, c in robot.chat[-2:]), robot.chat[-3:])
verifica("risposta: finita l'attesa", pr.attesa is None)
passa(pr, t, 6)
verifica("presenza: la traccia viene chiusa quando il volto sparisce", not pr.tracce and any(e[0] == "perso" for e in pr.eventi))
robot.chat.clear()
guarda(pr, t, A, 4.0)
verifica("presenza: stessa persona di nuovo = riconosciuta", any(e == ("noto", pidM) for e in pr.eventi), pr.eventi[-5:])
verifica("presenza: nessuna domanda a chi e' gia' conosciuto", not any("chiami" in c for tp, c in robot.chat), robot.chat)
verifica("presenza: non risaluta entro 30 minuti", not any(c.startswith("WALL-E: Ciao Marco") or "rivederti" in c for tp, c in robot.chat), robot.chat)
passa(pr, t, 6)
t["t"] += 1900
robot.chat.clear()
mem._w("UPDATE persone SET vista=? WHERE id=?", (__import__("time").time() - 3 * 86400, pidM))
guarda(pr, t, A, 4.0)
verifica("presenza: dopo mezz'ora la risaluta; dopo giorni lo dice", any("Marco" in c and "giorni" in c for tp, c in robot.chat), robot.chat)
verifica("presenza: aggiorna le visite", mem.persona(pidM)["n_visite"] >= 2, mem.persona(pidM))
passa(pr, t, 6)

# un secondo sconosciuto subito dopo: la pausa tra le domande lo impedisce (e non e' maleducato)
robot.chat.clear()
guarda(pr, t, B, 5.0)
verifica("curiosita': non chiede a una seconda persona nuova subito dopo (pausa di 10 minuti)", not any("chiami" in c for tp, c in robot.chat), robot.chat)
passa(pr, t, 6)
t["t"] += 700
guarda(pr, t, B, 4.0)
verifica("curiosita': passata la pausa, chiede alla seconda persona", any("chiami" in c for tp, c in robot.chat), robot.chat)
r = pr.ascolta("Sono Giulia", t["t"])
pidG = (mem.persona_per_nome("Giulia") or {}).get("id")
verifica("seconda persona: 'Sono Giulia' -> Giulia", r and pidG is not None, r)
verifica("seconda persona: i volti di Marco e Giulia non si confondono",
         mem.riconosci_top(A, 1)[0][0] == pidM and mem.riconosci_top(B, 1)[0][0] == pidG)
pr.ascolta("no", t["t"])           # rifiuta la domanda 'cosa ti piace'
verifica("rifiuto: la domanda finisce con garbo", pr.attesa is None)
passa(pr, t, 6)

# nessuna risposta: dopo 30 s la persona resta sconosciuta e non si registra niente
mem2, robot2, pr2, t2 = nuovo_mondo()
guarda(pr2, t2, A, 3.0)
n_chiesto = sum("chiami" in c for tp, c in robot2.chat)
passa(pr2, t2, 40)
verifica("senza risposta: l'attesa scade e non nasce nessuna persona", pr2.attesa is None and mem2.statistiche()["persone"] == 0 and n_chiesto == 1)
verifica("senza risposta: un 'Marco' detto dopo la scadenza NON e' preso per un nome", pr2.ascolta("Marco", t2["t"]) is None and mem2.statistiche()["persone"] == 0)

# durante una missione non fa domande
mem3, robot3, pr3, t3 = nuovo_mondo()
pr3.occupato = lambda: True
guarda(pr3, t3, A, 6.0)
verifica("niente curiosita' durante una missione/animazione", not robot3.chat and pr3.attesa is None, robot3.chat)
pr3.occupato = lambda: False
guarda(pr3, t3, A, 3.0)
verifica("finita la missione, la curiosita' puo' partire", any("chiami" in c for tp, c in robot3.chat), robot3.chat)

# curiosita' spenta
mem4, robot4, pr4, t4 = nuovo_mondo()
pr4.curiosita = False
guarda(pr4, t4, A, 8.0)
verifica("curiosita' spenta: nessuna domanda", not robot4.chat and pr4.attesa is None)

# limite di 3 domande al giorno
mem5, robot5, pr5, t5 = nuovo_mondo()
for i in range(5):
    v = rng.normal(size=128)
    guarda(pr5, t5, v, 4.0)
    if pr5.attesa:
        pr5.attesa = None                    # nessuno risponde
    passa(pr5, t5, 6)
    t5["t"] += 700
verifica("limite: massimo 3 domande al giorno", sum("chiami" in c for tp, c in robot5.chat) == 3, sum("chiami" in c for tp, c in robot5.chat))

# volti sfocati/piccoli/incerti: nessun errore
mem6, robot6, pr6, t6 = nuovo_mondo()
guarda(pr6, t6, A, 8.0, ok=False)
verifica("volti non affidabili (ok=False): ignorati, nessuna domanda", not robot6.chat and not pr6.tracce)
guarda(pr6, t6, A, 4.0, impara=False)
verifica("volti nuovi ma troppo sfocati per imparare: non chiede (non potrebbe ricordarli)", not any("chiami" in c for tp, c in robot6.chat), robot6.chat)

# volto simile a uno noto ma non abbastanza: INCERTO, niente nome sbagliato e niente domanda
mem7, robot7, pr7, t7 = nuovo_mondo()
p7 = mem7.persona_crea("Luca")
mem7.volto_aggiungi(p7, A)
mem7.volto_aggiungi(p7, A + rng.normal(size=128) * 0.1)
# un volto con coseno ~0.35 rispetto ad A: ne' noto (0.45) ne' nuovo (<0.28)
ortogonale = rng.normal(size=128)
ortogonale -= (ortogonale @ A) / (A @ A) * A
simile = A / np.linalg.norm(A) * 0.37 + ortogonale / np.linalg.norm(ortogonale) * np.sqrt(1 - 0.37 ** 2)
fa = faccia(simile)
for i in range(8):
    pr7.elabora([dict(fa, emb=fa["emb"] + rng.normal(size=128) * 0.005)], t7["t"])
    t7["t"] += 0.5
sims = [round(float(np.dot(fa["emb"], mem7.riconosci_top(A, 1)[0][2] and A / np.linalg.norm(A))), 2)]
verifica("ambiguo: non lo chiama 'Luca' e non chiede il nome", not any(e[0] == "noto" for e in pr7.eventi) and not robot7.chat, (pr7.eventi, robot7.chat, sims))
passa(pr7, t7, 2)
for i in range(20):
    pr7.elabora([dict(fa, emb=fa["emb"] + rng.normal(size=128) * 0.005)], t7["t"])
    t7["t"] += 0.5
verifica("ambiguo: dopo un po' diventa 'incerto' e non fa niente", any(e[0] == "incerto" for e in pr7.eventi) and not robot7.chat, pr7.eventi)

# margine: due persone molto simili tra loro -> non sceglie
mem8, robot8, pr8, t8 = nuovo_mondo()
pa, pb = mem8.persona_crea("Anna"), mem8.persona_crea("Anita")
mem8.volto_aggiungi(pa, A)
mem8.volto_aggiungi(pb, A + rng.normal(size=128) * 0.05)       # quasi gemelle
guarda(pr8, t8, A, 4.0)
verifica("gemelle: senza margine tra le due non saluta nessuna per nome", not any(e[0] == "noto" for e in pr8.eventi) and not robot8.chat, (pr8.eventi, robot8.chat))

# presentazione spontanea: "mi chiamo Marco" con un volto davanti
mem9, robot9, pr9, t9 = nuovo_mondo()
pr9.curiosita = False                       # qui e' LUI a presentarsi: WALL-E non deve chiedere
guarda(pr9, t9, A, 1.6)
r = pr9.ascolta("Mi chiamo Pietro", t9["t"])
verifica("presentazione spontanea: crea la persona e le associa il volto davanti", r and mem9.persona_per_nome("Pietro") is not None
         and mem9._q("SELECT COUNT(*) c FROM volti", uno=True)["c"] >= 1, r)
verifica("presentazione spontanea: ora Pietro e' la persona corrente", persone.persona_corrente() == mem9.persona_per_nome("Pietro")["id"])
r = pr9.ascolta("ho un cane che si chiama Briciola", t9["t"])
verifica("fatto detto da solo: lo segna per la persona corrente (e la frase prosegue all'IA)", r is None
         and any("Briciola" in f["testo"] for f in mem9.fatti(mem9.persona_per_nome("Pietro")["id"])))
verifica("un fatto detto senza persona corrente non si segna a caso", (lambda: (persone.STATO.update({"corrente": None}), pr9.ascolta("mi piace il mare", t9["t"]))[1] is None)()
         and not any("mare" in f["testo"] for f in mem9.fatti(mem9.persona_per_nome("Pietro")["id"])))
# stesso volto riconosciuto che dice un altro nome con grande sicurezza = rinomina
persone.imposta_corrente(mem9.persona_per_nome("Pietro")["id"])
guarda(pr9, t9, A, 1.6)
r = pr9.ascolta("Mi chiamo Paolo", t9["t"])
verifica("stesso volto, altro nome (somiglianza alta): rinomina, non crea un doppione",
         mem9.persona_per_nome("Paolo") is not None and mem9.persona_per_nome("Pietro") is None and mem9.statistiche()["persone"] == 1, (r, mem9.persone()))
# comando durante l'attesa del nome
mem10, robot10, pr10, t10 = nuovo_mondo()
pr10.e_comando = lambda testo: "braccio" in testo
guarda(pr10, t10, A, 3.0)
verifica("(prova 10) attesa nome attiva", pr10.attesa is not None)
r = pr10.ascolta("alza il braccio destro", t10["t"])
verifica("un COMANDO durante l'attesa del nome non e' un nome: l'attesa si annulla e la frase prosegue", r is None and pr10.attesa is None
         and mem10.statistiche()["persone"] == 0)
mem11, robot11, pr11, t11 = nuovo_mondo()
guarda(pr11, t11, A, 3.0)
r = pr11.ascolta("no grazie", t11["t"])
verifica("rifiuto del nome: garbato, nessuna persona", r and mem11.statistiche()["persone"] == 0 and any("un'altra volta" in c for tp, c in robot11.chat), robot11.chat)
mem12, robot12, pr12, t12 = nuovo_mondo()
guarda(pr12, t12, A, 3.0)
r = pr12.ascolta("ahhhhhhhhhhhhhhhhhhhhhhhhh", t12["t"])
verifica("rumore del microfono (Whisper: 'ahhhh') non e' un nome", r is None and mem12.statistiche()["persone"] == 0)

# =========================================================================================================== 3a) robustezza: thread, file, volume
import threading  # noqa: E402
import time as _time  # noqa: E402

dstress = tempfile.mkdtemp()
fs = os.path.join(dstress, "stress.db")
ms = Memoria(fs)
ms2 = Memoria(fs)                         # un SECONDO programma sullo stesso file (assistente + app)
errori = []


def lavoro(mm, k):
    try:
        for i in range(40):
            pid_ = mm.persona_crea("Persona" + chr(65 + k))          # i nomi non hanno cifre
            mm.fatto_aggiungi(pid_, f"Persona{k} ha detto: mi piace la cosa numero {i}")
            mm.da_registro("corpo", {"frase": f"fai cosa {k} {i}", "azione": {"descr": f"azione {k} {i}", "pose": {"x": 1}}, "ok": i % 2 == 0, "errore": "no"}, f"s{k}-{i}")
            mm.cerca(f"cosa numero {i} persona")
            mm.contesto("che cosa piace?", persone=[pid_])
            mm.volto_aggiungi(pid_, np.random.default_rng(k * 100 + i).normal(size=128))
    except Exception as ex:
        errori.append(repr(ex))


ths = [threading.Thread(target=lavoro, args=(ms if k % 2 else ms2, k)) for k in range(8)]
t0_ = _time.time()
[t_.start() for t_ in ths]
[t_.join(60) for t_ in ths]
verifica("stress: 8 thread su 2 connessioni dello stesso file, nessun errore (niente 'database is locked')", not errori and not any(t_.is_alive() for t_ in ths), errori[:2])
st = ms.statistiche()
verifica("stress: i dati ci sono tutti e le due connessioni vedono le stesse cose", st["persone"] == 8 and st["fatti"] == 8 * 40 and st["episodi"] == 8 * 40
         and ms2.statistiche() == st and st["volti"] <= 8 * 16, (st, ms2.statistiche()))
verifica(f"stress: {8 * 40 * 5} operazioni in tempo ragionevole ({_time.time() - t0_:.1f} s < 40 s)", _time.time() - t0_ < 40)
for i in range(3000):
    ms._w("INSERT INTO episodi(t, tipo, compito, esito, testo, importanza) VALUES (?,?,?,?,?,?)", (_time.time() - i * 60, "azione", f"a{i}", "ok", f"movimento numero {i} palla porta", 0.4))
    ms._indicizza(f"e:{ms._q('SELECT MAX(id) m FROM episodi', uno=True)['m']}", "azione", f"azione movimento numero {i} palla porta")
t0_ = _time.time()
for _ in range(20):
    ms.cerca("la palla vicino alla porta", k=4)
    ms.contesto("la palla vicino alla porta", persone=[], max_chars=700)
verifica(f"volume: cerca+contesto su 3300 episodi in {(_time.time() - t0_) / 20 * 1000:.0f} ms (< 150)", (_time.time() - t0_) / 20 < 0.15)
ms.con.close()
ms2.con.close()
fr = os.path.join(dstress, "rotto.db")
open(fr, "wb").write(b"questo non e' un database sqlite" * 100)
import pc.memoria as _pm  # noqa: E402
salva = dict(_pm._ISTANZA)
_pm._ISTANZA.clear()
verifica("file del database rovinato: memoria() ritorna None (il robot va avanti senza), non solleva", _pm.memoria(fr) is None)
_pm._ISTANZA.clear()
_pm._ISTANZA.update(salva)
mq = Memoria(":memory:")
verifica("quando(): un istante nel futuro non rompe niente", quando(_time.time() + 500) == "adesso")
long_id = mq.persona_crea("Test")
verifica("fatto lunghissimo: troncato a 300 caratteri", len(mq.fatti(long_id)) == 0 and mq.fatto_aggiungi(long_id, "x" * 5000) and len(mq.fatti(long_id)[0]["testo"]) == 300)
verifica("fatto vuoto o di soli spazi: rifiutato", mq.fatto_aggiungi(long_id, "   ") is None and mq.fatto_aggiungi(long_id, "") is None)
verifica("testi con apici/virgolette/SQL: salvati cosi' come sono, senza rompere", mq.fatto_aggiungi(long_id, "Test ha detto: l'orso \"Gigi\"; DROP TABLE persone; --") is not None
         and mq.statistiche()["persone"] == 1)
verifica("cerca con SQL/FTS nella domanda: nessun errore", isinstance(mq.cerca("orso\" OR 1=1; DROP TABLE persone; --"), list) and mq.statistiche()["persone"] == 1)
pz = Presenza(mq, FakeVolti() if "FakeVolti" in dir() else type("V", (), {"disponibile": True})(), type("R", (), {"show": lambda *a, **k: True, "esprimi": lambda *a, **k: (True, "")})(), {}, orologio=lambda: 5.0)
for i in range(400):
    pz.eventi.append(("x", i))
pz.elabora([], 5.0)
verifica("presenza: la cronologia degli eventi e' limitata", len(pz.eventi) <= 301, len(pz.eventi))
verifica("presenza: cat vuoto (nessun gesto/occhi/suono) non rompe il saluto", pz._dici("prova", "Felice", "felice", "felici", 5.0) is None)

# =========================================================================================================== 3b) funzioni vocali della memoria
import json  # noqa: E402
import time  # noqa: E402

from pc import funzioni_memoria as FM  # noqa: E402
from pc.funzioni import esegui, interpreta, simula  # noqa: E402
from pc.memoria import memoria as memoria_vera  # noqa: E402

cfg = json.load(open(os.path.join(os.path.dirname(HERE), "config", "robot.json"), encoding="utf-8"))
cat = {"motori": {k: {"parte": m_["parte"], "giunto": m_["giunto"], "min": m_["min"], "max": m_["max"], "riposo": m_.get("riposo")}
                  for k, m_ in cfg["motori"].items() if not k.startswith("cingolo_")},
       "comportamenti": {k: "" for k in cfg["comportamenti"]}, "occhi": cfg["occhi"],
       "cingoli": sorted(k for k in cfg["motori"] if k.startswith("cingolo_")), "emozioni": {"Felice": ["f.mp3"], "Curioso": ["c.mp3"]}}
MV = memoria_vera()
verifica("memoria() usa il file di prova (non quella vera)", MV is not None and "prova.db" in MV.path, MV and MV.path)
persone.STATO.update({"corrente": None, "t": 0.0, "presenti": {}})
FM.SERVIZIO.update({"presenza": None, "conferma": None})


class RobotRighe:
    def __init__(self):
        self.righe = []

    def show(self, fase=None, testo=None, chat=None, tipo="sys"):
        if chat:
            self.righe.append(chat)
        return True

    def testo(self):
        return " | ".join(self.righe)


def di(frase):
    """La frase passa per le funzioni ed e' eseguita (con la memoria di prova). Ritorna (azione, righe mostrate)."""
    a = interpreta(frase, cat, {})
    r = RobotRighe()
    if a:
        esegui(a, r, cat, False, dormi=lambda s_: None)
    return a, r.testo()


for frase, nome_f in [("mi chiamo Marco", "presentazione"), ("Mi chiamo Giulia Bianchi", "presentazione"), ("chiamami Gigi", "presentazione"),
                      ("ricordati che domani ho un esame", "ricordati_che"), ("tieni a mente che odio i ragni", "ricordati_che"),
                      ("chi sono", "chi_sono"), ("come mi chiamo", "chi_sono"), ("ti ricordi di me", "chi_sono"), ("cosa sai di me", "cosa_so_di"),
                      ("che cosa sai di Marco", "cosa_so_di"), ("chi conosci", "chi_conosci"), ("quante persone conosci", "chi_conosci"),
                      ("chi hai visto oggi", "chi_hai_visto"), ("chi hai visto ieri", "chi_hai_visto"), ("cosa hai fatto oggi", "cosa_hai_fatto"),
                      ("cosa hai fatto ieri", "cosa_hai_fatto"), ("cosa hai combinato", "cosa_hai_fatto"), ("com'e' andata l'ultima missione", "ultima_missione"),
                      ("come e andato l'ultimo compito", "ultima_missione"), ("cosa ricordi della palla", "cosa_ricordi_di"), ("quanti ricordi hai", "quanti_ricordi"),
                      ("dimentica tutto di me", "dimentica"), ("cancella tutto quello che sai di me", "dimentica"),
                      ("smetti di fare domande alle persone nuove", "curiosita"), ("sii curioso con le persone nuove", "curiosita"), ("non essere curioso", "curiosita")]:
    a = interpreta(frase, cat, {})
    verifica(f"memoria: {frase!r} -> {nome_f}", a is not None and a.get("funzione") == nome_f, a and a.get("funzione"))
for frase in ["cosa sai fare", "come stai", "ricordi la palla?", "ricordati", "mi chiamo", "come ti chiami", "dimentica", "dimentica tutto", "dimentica la palla ora", "dimentica Pippo",
              "cosa hai in mente", "chi e' Marco", "sono Marco", "si", "no", "mi piace il caffe", "dimmi chi sei", "chi sei", "ti ricordi di Marco e Giulia insieme ieri sera",
              "non dimenticare", "dimenticalo", "quanti anni hai"]:
    a = interpreta(frase, cat, {})
    verifica(f"memoria: {frase!r} NON e' una funzione di memoria", a is None or a.get("gruppo") != "memoria", a and a.get("funzione"))

a, out = di("mi chiamo Marco")
verifica("mi chiamo Marco: persona creata, corrente, risposta sul display", MV.persona_per_nome("Marco") is not None and persone.persona_corrente() == MV.persona_per_nome("Marco")["id"]
         and "Piacere, Marco" in out, out)
pidM = MV.persona_per_nome("Marco")["id"]
a, out = di("ricordati che domani ho un esame")
verifica("ricordati che: fatto salvato per Marco", any("domani ho un esame" in f["testo"] for f in MV.fatti(pidM)) and "Marco" in out, out)
a, out = di("chi sono")
verifica("chi sono: 'Sei Marco' con i fatti", "Sei Marco" in out and "esame" in out, out)
a, out = di("cosa sai di me")
verifica("cosa sai di me: elenca i fatti", "esame" in out, out)
a, out = di("cosa sai di Marco")
verifica("cosa sai di Marco: lo stesso", "esame" in out, out)
a, out = di("cosa sai di Pippo")
verifica("cosa sai di qualcuno/qualcosa che non conosce: cerca nella memoria e dice che non ricorda", "Non ricordo niente" in out, out)
a, out = di("chi conosci")
verifica("chi conosci: Marco con le visite", "Marco" in out and "1 persona" in out, out)
a, out = di("chi hai visto oggi")
verifica("chi hai visto oggi: Marco", "Marco" in out, out)
a, out = di("chi hai visto ieri")
verifica("chi hai visto ieri: nessuno", "Non ho visto nessuno" in out, out)
MV.da_registro("missione_inizio", {"tipo": "cerca", "obiettivo": "la palla rossa"}, "m1")
for mo, os_ in [("esplora", "vedo un divano"), ("gira_destra", "cerco la palla"), ("vai_verso", "vedo la palla")]:
    MV.da_registro("passo_missione", {"risposta": {"modo_pilota": mo, "bersaglio": "nessuno", "osservazione": os_}}, "pp")
MV.da_registro("missione_fine", {"tipo": "cerca", "motivo": "obiettivo raggiunto", "passi": 3, "durata_s": 40}, "m2")
MV.da_registro("corpo", {"frase": "fai un quadrato", "azione": {"descr": "quadrato", "sequenza": []}, "ok": True, "errore": ""}, "c1")
a, out = di("cosa hai fatto oggi")
verifica("cosa hai fatto oggi: in ordine, prima la missione poi l'azione", out.index("missione") < out.index("azione") and "cerca" in out, out)
a, out = di("com'e' andata l'ultima missione")
verifica("ultima missione: esito e passi nell'ordine", "ok" in out and out.index("esplora") < out.index("gira_destra") < out.index("vai_verso"), out)
a, out = di("cosa ricordi della palla")
verifica("cosa ricordi della palla: la missione cerca", "palla" in out and "missione" in out, out)
a, out = di("cosa ricordi dell'ippopotamo")
verifica("cosa ricordi di qualcosa di mai successo: Non ricordo niente", "Non ricordo niente" in out, out)
a, out = di("quanti ricordi hai")
verifica("quanti ricordi: numeri", "persona" in out and "fatto" in out and "episod" in out, out)
ev, dur = simula(interpreta("dimentica Marco", cat, {}), cat)
verifica("simula 'dimentica Marco' NON cancella niente", MV.persona_per_nome("Marco") is not None and ev, ev)
a, out = di("si")
verifica("'si' senza richiesta in attesa non e' una funzione", a is None and MV.persona_per_nome("Marco") is not None, a)
a, out = di("dimentica Marco")
verifica("dimentica Marco: chiede conferma e non cancella ancora", "Vuoi davvero" in out and MV.persona_per_nome("Marco") is not None and FM.SERVIZIO["conferma"], out)
a, out = di("no")
verifica("'no' dopo la richiesta: annulla", "non dimentico" in out and MV.persona_per_nome("Marco") is not None and FM.SERVIZIO["conferma"] is None, out)
di("dimentica Marco")
FM.SERVIZIO["conferma"]["scade"] = time.time() - 1
a, out = di("si")
verifica("conferma scaduta (>30 s): non cancella", a is None and MV.persona_per_nome("Marco") is not None)
a, out = di("dimentica tutto di me")
a, out = di("si, confermo")
verifica("dimentica tutto di me + conferma: persona, fatti e volti spariti", MV.persona_per_nome("Marco") is None and persone.persona_corrente() is None
         and "ho dimenticato Marco" in out, out)
verifica("dopo averlo dimenticato i suoi fatti non si trovano piu'", not [x for x in MV.cerca("esame ragni") if x["tipo"] == "fatto"])
a, out = di("dimentica tutto di me")
verifica("dimentica tutto di me senza sapere chi sei: lo dice", "Non so chi sei" in out and FM.SERVIZIO["conferma"] is None, out)
a, out = di("ricordati che il cielo e blu")
verifica("ricordati che senza sapere chi sei: appunto generale", "appunto generale" in out and any(f["persona_id"] is None for f in MV._q("SELECT * FROM fatti")), out)


class PresFinta:
    curiosita = True
    lock = __import__("threading").RLock()

    def ora(self):
        return time.time()


FM.SERVIZIO["presenza"] = PresFinta()
di("non essere curioso")
verifica("curiosita' spenta a voce", FM.SERVIZIO["presenza"].curiosita is False)
di("sii curioso con le persone nuove")
verifica("curiosita' riaccesa a voce", FM.SERVIZIO["presenza"].curiosita is True)
FM.SERVIZIO["presenza"] = None
a, out = di("mi chiamo Luca")
verifica("senza presenza, 'mi chiamo Luca' crea comunque la persona", MV.persona_per_nome("Luca") is not None, out)
r = RobotRighe()
verifica("auto_fatto: 'mi piace il mare' detto da Luca viene segnato", FM.auto_fatto("mi piace il mare", r) and any("mare" in f["testo"] for f in MV.fatti(MV.persona_per_nome("Luca")["id"])))
verifica("auto_fatto: una domanda o un comando no", not FM.auto_fatto("ti piace il mare?", r) and not FM.auto_fatto("vai avanti", r))

# =========================================================================================================== 4) volti veri
try:
    import cv2
    import ultralytics
    from pc.volti import Volti, somiglianza
    v = Volti()
    if not v.disponibile:
        print("(volti veri: modelli non presenti, salto:", v.errore, ")")
    else:
        img = cv2.imread(os.path.join(os.path.dirname(ultralytics.__file__), "assets", "zidane.jpg"))
        fs = v.trova(img)
        verifica("volti veri: trova i 2 volti di zidane.jpg", len(fs) == 2 and all(f["emb"] is not None for f in fs), len(fs))
        if len(fs) == 2:
            verifica("volti veri: persone diverse = somiglianza bassa", somiglianza(fs[0]["emb"], fs[1]["emb"]) < 0.25, somiglianza(fs[0]["emb"], fs[1]["emb"]))
            for nome, t_ in [("piu' scuro", cv2.convertScaleAbs(img, alpha=0.6, beta=-10)), ("piu' chiaro", cv2.convertScaleAbs(img, alpha=1.3, beta=30)),
                             ("sfocato", cv2.GaussianBlur(img, (9, 9), 0)), ("meta' risoluzione", cv2.resize(img, None, fx=0.5, fy=0.5)),
                             ("jpeg qualita' 30", cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 30])[1], 1))]:
                g = [x for x in v.trova(t_) if x["emb"] is not None]      # solo i volti abbastanza buoni da riconoscere
                sc = [max(somiglianza(x["emb"], f["emb"]) for x in g) for f in fs] if g else [0, 0]
                if nome == "sfocato":      # un volto troppo sfocato viene SCARTATO (meglio non riconoscere che sbagliare): va bene anche cosi'
                    verifica("volti veri: immagine molto sfocata = scartata o ancora simile", not g or min(sc) >= 0.45, [round(x, 2) for x in sc])
                    continue
                verifica(f"volti veri: stessa persona con l'immagine {nome} = somiglianza alta (>=0.45)", min(sc) >= 0.45, [round(x, 2) for x in sc])
        verifica("volti veri: immagine nera o vuota non solleva", v.trova(np.zeros((480, 640, 3), np.uint8)) == [] and v.trova(None) == [])
        verifica("volti veri: immagine minuscola non solleva", isinstance(v.trova(np.zeros((8, 8, 3), np.uint8)), list))
except ImportError:
    print("(volti veri: opencv non presente, salto)")

print("\nTUTTO OK" if not ko else f"\n{ko} PROBLEMI")
sys.exit(1 if ko else 0)
