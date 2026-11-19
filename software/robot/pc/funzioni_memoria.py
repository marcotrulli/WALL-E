"""FUNZIONI VOCALI DELLA MEMORIA: presentarsi, far ricordare cose, chiedere cosa ricorda, dimenticare. Stesso registro di pc/funzioni.py.

    "mi chiamo Marco" / "chiamami Gigi"          WALL-E ti ricorda col nome (e col volto, se ti sta guardando)
    "ricordati che domani ho un esame"            un FATTO personale per chi sta parlando
    "chi sono" / "cosa sai di me" / "cosa sai di Marco" / "chi conosci" / "chi hai visto oggi"
    "cosa hai fatto oggi" / "com'e' andata l'ultima missione" / "cosa ricordi della palla" / "quanti ricordi hai"
    "dimentica tutto di me" (chiede conferma: 30 s per dire "si") / "dimentica Marco"
    "smetti di fare domande alle persone nuove" / "sii curioso con le persone nuove"
Le risposte sono righe sul display dell'app e del robot. Le azioni hanno la chiave "memoria": {"op": ...}, eseguita da esegui_memoria().
Non usano il vocabolario chiuso delle funzioni extra (un nome puo' essere qualunque parola), ma ognuna ha una frase di apertura precisa.
"""
import re
import time

from pc import persone
from pc.funzioni import funzione
from pc.memoria import memoria, quando

SERVIZIO = {"presenza": None, "conferma": None}          # presenza: il Presenza in funzione (se la visione e' accesa); conferma: dimenticare in attesa


def _t(c):
    """Il testo normalizzato senza 'wall e' e i riempitivi iniziali/finali."""
    t = re.sub(r"^(wall e |walle |ehi |senti |scusa |dimmi |per favore )+", "", c.t)
    return re.sub(r"( per favore| per piacere| adesso| ora)+$", "", t).strip()


def _az(op, descr, **kw):
    return {"memoria": dict(op=op, **kw), "descr": descr, "non_ricordare": True}


# =====================================================================================================================
#  PRESENTARSI E FAR RICORDARE
# =====================================================================================================================
@funzione("memoria", "presentazione", ["mi chiamo Marco", "chiamami Gigi", "il mio nome e Giulia", "mi chiamano Pippo"], 27)
def presentazione(c):
    """Ti presenti: WALL-E ti ricorda col nome e, se ti sta guardando, col volto. Funziona solo con la formula esplicita ('mi chiamo ...')."""
    if not re.match(r"^(wall e |walle )?(mi chiamo|chiamami|il mio nome e|mi chiamano|puoi chiamarmi) ", c.t):
        return None
    nome = persone.estrai_nome(c.text, atteso=False)
    return _az("intro", f"piacere, {nome}", nome=nome) if nome else None


@funzione("memoria", "ricordati_che", ["ricordati che domani ho un esame", "ricorda che il mio cane si chiama Briciola", "tieni a mente che odio i ragni",
                                        "non dimenticare che mi piace il caffe"], 27)
def ricordati_che(c):
    """Fa ricordare un fatto: lo salva per la persona che sta parlando (o come appunto generale se non sa chi sei) e lo ritrova poi nelle domande."""
    if not re.match(r"^(wall e |walle )?(ricordati|ricorda|tieni a mente|non dimenticare|non dimenticarti|segnati|prendi nota|memorizza)\b", c.t):
        return None
    testo = persone.estrai_ricorda(c.text)
    return _az("ricorda", f"mi ricordo che {testo}", testo=testo) if testo else None


# =====================================================================================================================
#  DOMANDE SULLA MEMORIA
# =====================================================================================================================
@funzione("memoria", "chi_sono", ["chi sono", "chi sono io", "come mi chiamo", "ti ricordi di me", "mi riconosci"], 28)
def chi_sono(c):
    """Dice chi pensa che tu sia (la persona che sta parlando, riconosciuta dal volto o presentata) e cosa sa di te."""
    if _t(c) not in ("chi sono", "chi sono io", "sai chi sono", "sai chi sono io", "come mi chiamo", "sai come mi chiamo", "ti ricordi come mi chiamo",
                     "ti ricordi di me", "ricordi chi sono", "mi riconosci", "ti ricordi chi sono", "ricordi come mi chiamo", "ricordi di me"):
        return None
    return _az("chi_sono", "dico chi sei")


@funzione("memoria", "cosa_so_di", ["cosa sai di me", "che cosa sai di Marco", "cosa ricordi di me"], 28)
def cosa_so_di(c):
    """Elenca i fatti che ricorda su di te ('di me') o su una persona che conosce ('di Marco')."""
    m = re.fullmatch(r"(?:cosa|che cosa|che) (?:sai|ricordi) (?:di|su|sul conto di|su di) ([a-z' ]{2,24})", _t(c))
    if not m:
        return None
    chi = m.group(1).strip()
    if chi in ("me", "di me", "me stesso", "me stessa"):
        return _az("fatti_di", "dico cosa so di te", chi="me")
    if len(chi.split()) > 2 or chi.split()[0] in ("lui", "lei", "te", "noi", "loro", "voi"):
        return None
    return _az("fatti_di", f"dico cosa so di {chi}", chi=chi)


@funzione("memoria", "chi_conosci", ["chi conosci", "quali persone conosci", "quante persone conosci", "elenca le persone"], 28)
def chi_conosci(c):
    """Elenca le persone che conosce, con quante volte le ha viste e quando l'ultima volta."""
    if _t(c) not in ("chi conosci", "quali persone conosci", "quante persone conosci", "elenca le persone", "chi sono le persone che conosci",
                     "che persone conosci", "chi e che conosci", "elenca le persone che conosci", "quante persone ricordi", "chi ricordi"):
        return None
    return _az("persone", "elenco le persone che conosco")


@funzione("memoria", "chi_hai_visto", ["chi hai visto oggi", "chi hai visto ieri", "chi e passato di qui", "chi hai visto"], 28)
def chi_hai_visto(c):
    """Le persone che ha visto oggi (o ieri, o 'ultimamente' = ultima settimana)."""
    m = re.fullmatch(r"chi (?:hai visto|e passato|e venuto|hai incontrato)(?: di qui| qui)?(?: (oggi|ieri|ultimamente|di recente|questa settimana|stamattina|stasera))?", _t(c))
    if not m:
        return None
    return _az("visti", "dico chi ho visto", quando=m.group(1) or "oggi")


@funzione("memoria", "cosa_hai_fatto", ["cosa hai fatto oggi", "che cosa hai fatto ieri", "cosa hai fatto ultimamente", "cosa hai combinato"], 28)
def cosa_hai_fatto(c):
    """Racconta le ultime cose fatte (missioni, azioni, animazioni) in ordine di tempo, con come sono andate."""
    m = re.fullmatch(r"(?:cosa|che cosa|che) (?:hai fatto|hai combinato|e successo|e' successo|hai fatto di bello)(?: (oggi|ieri|ultimamente|di recente|prima|questa settimana|stamattina))?", _t(c))
    if not m:
        return None
    return _az("fatto", "racconto cosa ho fatto", quando=m.group(1) or "ultimamente")


@funzione("memoria", "ultima_missione", ["com'e' andata l'ultima missione", "come e andato l'ultimo compito", "com'e' andata l'ultima volta"], 28)
def ultima_missione(c):
    """Racconta l'ultima missione: compito, passi nell'ordine in cui li ha fatti, durata ed esito."""
    t = _t(c)
    if not re.fullmatch(r"(?:com e andata|come e andata|come e andato|com e andato|raccontami|racconta|dimmi) (?:l ultima|l ultimo|l ultima volta|la missione|il compito|l ultima missione|"
                        r"l ultimo compito|la tua ultima missione|il tuo ultimo compito|l ultima cosa)( volta| missione| compito)?", t):
        return None
    return _az("ultima", "racconto l'ultima missione")


@funzione("memoria", "cosa_ricordi_di", ["cosa ricordi della palla", "che cosa ricordi della porta", "cosa sai della missione fallita"], 29)
def cosa_ricordi_di(c):
    """Cerca nella memoria un argomento ('la palla', 'la porta', 'il caffe') e mostra i ricordi piu' pertinenti."""
    m = re.fullmatch(r"(?:cosa|che cosa|che) (?:ricordi|sai) (?:di|su|della|dello|del|dei|degli|delle|dell|sulla|sul|sulle|sui) ([a-z0-9' ]{3,40})", _t(c))
    if not m or m.group(1).split()[0] in ("me", "te", "lui", "lei"):
        return None
    return _az("cerca", f"cerco nella memoria: {m.group(1)}", domanda=m.group(1))


@funzione("memoria", "quanti_ricordi", ["quanti ricordi hai", "com'e' la tua memoria", "quante cose ricordi"], 29)
def quanti_ricordi(c):
    """Dice quante persone, fatti ed episodi ha in memoria."""
    if _t(c) not in ("quanti ricordi hai", "come e la tua memoria", "com e la tua memoria", "quante cose ricordi", "quanti ricordi ci sono", "quanto ricordi", "che memoria hai",
                     "quanto e grande la tua memoria", "dimmi quanti ricordi hai"):
        return None
    return _az("stato", "dico quanti ricordi ho")


# =====================================================================================================================
#  DIMENTICARE (con conferma) E CURIOSITA'
# =====================================================================================================================
@funzione("memoria", "dimentica", ["dimentica tutto di me", "dimentica Marco", "cancella tutto quello che sai di me", "dimentica tutto su Giulia"], 27)
def dimentica(c):
    """Dimentica una persona: nome, fatti e volto (gli episodi restano senza il suo nome). CHIEDE CONFERMA: poi hai 30 s per dire 'si'."""
    t = _t(c)
    m = re.fullmatch(r"(?:dimentica|dimenticati|cancella|elimina|scordati)(?: tutto)?(?: quello che sai)?(?: di| su| sul conto di| da)? ([a-z' ]{2,24})(?: dalla memoria)?", t)
    if not m:
        return None
    chi = m.group(1).strip()
    if chi in ("me", "me stesso", "me stessa", "di me"):
        return _az("dimentica", "chiedo conferma per dimenticarti", chi="me")
    if len(chi.split()) > 2 or chi in ("tutto", "tutti", "la memoria", "memoria", "te", "noi", "lui", "lei", "questo", "quello", "niente"):
        return None
    m = memoria()
    if m is None or m.persona_per_nome(chi) is None:               # 'dimentica la palla': non e' una persona che conosco, non e' per me
        return None
    return _az("dimentica", f"chiedo conferma per dimenticare {chi}", chi=chi)


@funzione("memoria", "conferma_dimentica", ["si dimentica", "si, confermo"], 26)
def conferma_dimentica(c):
    """Conferma (a voce) il 'dimentica' chiesto da meno di 30 secondi. Senza una richiesta in attesa non fa niente."""
    p = SERVIZIO.get("conferma")
    if not p or time.time() > p["scade"]:
        return None
    t = _t(c)
    if t in ("si", "si dimentica", "si confermo", "confermo", "certo", "si certo", "si sono sicuro", "sicuro", "si cancella", "si dimenticalo", "dimenticalo", "ok", "si ok"):
        return _az("conferma", "dimentico", **{"pid": p["pid"]})
    if t in ("no", "annulla", "lascia stare", "no grazie", "non dimenticare", "fermo", "no no"):
        return _az("annulla", "lascio stare", pid=p["pid"])
    return None


@funzione("memoria", "curiosita", ["smetti di fare domande alle persone nuove", "sii curioso con le persone nuove", "non essere curioso"], 29)
def curiosita(c):
    """Spegne o riaccende la curiosita': le domande alle persone nuove ('come ti chiami?')."""
    t = _t(c)
    spegni = re.fullmatch(r"(?:smetti di|non) (?:fare|fargli|chiedere)(?: delle| le)? (?:domande|il nome)(?: alle| a| ai)?(?: persone| tutte le persone)?(?: nuove| sconosciute)?|non essere curioso(?: con le persone)?(?: nuove)?|"
                          r"sii meno curioso|non essere (?:cosi |troppo )?curioso", t)
    accendi = re.fullmatch(r"(?:sii|torna|ritorna) (?:curioso|ad essere curioso)(?: con le persone| con le persone nuove| con chi non conosci)?|"
                           r"(?:fai|puoi fare) (?:delle |le )?domande (?:alle|ai)? ?(?:persone )?(?:nuove|sconosciute)?|chiedi (?:il nome|come si chiamano)(?: alle persone nuove)?", t)
    if spegni:
        return _az("curiosita", "spengo la curiosita'", attiva=False)
    if accendi:
        return _az("curiosita", "riaccendo la curiosita'", attiva=True)
    return None


# =====================================================================================================================
#  ESECUZIONE
# =====================================================================================================================
def _pl(n, uno, tanti):
    return f"{n} {uno if n == 1 else tanti}"


def _righe(robot, righe, tipo="sys"):
    for r in righe[:8]:
        robot.show(chat=r, tipo=tipo)


def _chi(m, chi):
    """persona_id per 'me' (chi sta parlando) o per nome; (pid, nome) oppure (None, None)."""
    if chi == "me":
        pid = persone.persona_corrente()
        p = m.persona(pid) if pid is not None else None
        return (p["id"], p["nome"]) if p else (None, None)
    p = m.persona_per_nome(chi)
    return (p["id"], p["nome"]) if p else (None, None)


def esegui_memoria(k, robot, simulato=False, cat=None):
    """Esegue un'azione {"memoria": {...}}. In simulazione scrive solo cosa farebbe. Ritorna (ok, errore)."""
    op = k["op"]
    if simulato:
        robot.show(chat=f"(simulazione) memoria: {op} {({a: v for a, v in k.items() if a != 'op'})}", tipo="sys")
        return True, ""
    m = memoria()
    if m is None:
        robot.show(chat="la memoria non e' disponibile (disco D: non raggiungibile?)", tipo="err")
        return False, "memoria non disponibile"
    adesso = time.time()
    if op == "intro":
        nome = k["nome"]
        pr = SERVIZIO.get("presenza")
        if pr is not None:
            with pr.lock:
                pr._presenta(nome, pr.ora())
        else:
            pid = m.persona_crea(nome)
            if pid is None:
                return False, "nome non valido"
            persone.imposta_corrente(pid)
            persone.vista(pid)
            robot.show(chat=f"WALL-E: Piacere, {nome}! Mi ricordero' di te.", tipo="say")
        return True, ""
    if op == "ricorda":
        pid = persone.persona_corrente()
        p = m.persona(pid) if pid is not None else None
        testo = k["testo"]
        if p:
            m.fatto_aggiungi(pid, f"{p['nome']} ha detto di ricordare: {testo}", fonte="ordine", importanza=0.75)
            robot.show(chat=f"WALL-E: Ok {p['nome']}, mi ricordo che {testo}.", tipo="say")
        else:
            m.fatto_aggiungi(None, f"Appunto: {testo}", fonte="ordine", importanza=0.7)
            robot.show(chat=f"WALL-E: Ok, mi ricordo che {testo}. (Non so chi sei: e' un appunto generale.)", tipo="say")
        return True, ""
    if op == "chi_sono":
        pid = persone.persona_corrente()
        p = m.persona(pid) if pid is not None else None
        if not p:
            robot.show(chat="WALL-E: Non so chi sei. Dimmi 'mi chiamo ...' e me lo ricordo!", tipo="say")
        else:
            f = m.fatti(pid)[:3]
            robot.show(chat=f"WALL-E: Sei {p['nome']}! Ti ho visto {_pl(p['n_visite'], 'volta', 'volte')}, l'ultima {quando(p['vista'])}."
                       + (" So che: " + "; ".join(x["testo"] for x in f) if f else ""), tipo="say")
        return True, ""
    if op == "fatti_di":
        pid, nome = _chi(m, k["chi"])
        if pid is None and k["chi"] != "me":                      # non e' una persona che conosco: e' un argomento ("cosa sai di fisica")
            return esegui_memoria({"op": "cerca", "domanda": k["chi"]}, robot, False, cat)
        if pid is None:
            robot.show(chat="WALL-E: Non so chi sei.", tipo="say")
            return True, ""
        f = m.fatti(pid)
        if not f:
            robot.show(chat=f"WALL-E: Di {nome} so solo il nome. Raccontami qualcosa!", tipo="say")
        else:
            _righe(robot, [f"Di {nome} ricordo:"] + [f"- {x['testo']}  ({quando(x['t'])})" for x in f[:6]])
        return True, ""
    if op == "persone":
        ps = m.persone()
        _righe(robot, [f"Conosco {_pl(len(ps), 'persona', 'persone')}:"] + [f"- {p['nome']}: visto {_pl(p['n_visite'], 'volta', 'volte')}, l'ultima {quando(p['vista'])}, "
                                                                       f"{_pl(p['n_fatti'], 'cosa', 'cose')} da ricordare" for p in ps[:6]] if ps else ["Non conosco ancora nessuno."])
        return True, ""
    if op == "visti":
        q = k.get("quando", "oggi")
        lt = time.localtime(adesso)
        mezzanotte = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
        da, a = {"ieri": (mezzanotte - 86400, mezzanotte), "ultimamente": (adesso - 7 * 86400, adesso + 1), "di recente": (adesso - 7 * 86400, adesso + 1),
                 "questa settimana": (adesso - 7 * 86400, adesso + 1)}.get(q, (mezzanotte, adesso + 1))
        vis = [p for p in m.persone() if p["vista"] and da <= p["vista"] < a]
        _righe(robot, ([f"Ho visto ({q}):"] + [f"- {p['nome']} ({quando(p['vista'])})" for p in vis]) if vis else [f"Non ho visto nessuno che conosco ({q})."])
        return True, ""
    if op == "fatto":
        q = k.get("quando", "ultimamente")
        lt = time.localtime(adesso)
        mezzanotte = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
        da = {"oggi": mezzanotte, "stamattina": mezzanotte, "ieri": mezzanotte - 86400}.get(q, adesso - 7 * 86400)
        eps = [e for e in m.recenti(30, tipi=("missione", "azione", "animazione", "piano", "incontro"), da=da)
               if q != "ieri" or e["t"] < mezzanotte]
        eps = eps[:6][::-1]                                    # dal piu' vecchio al piu' recente: e' la SEQUENZA di quello che ha fatto
        _righe(robot, ([f"Cosa ho fatto ({q}), in ordine:"] + [f"{i + 1}. " + m.descrivi(e, passi=False) for i, e in enumerate(eps)]) if eps else [f"Non ricordo di aver fatto niente ({q})."])
        return True, ""
    if op == "ultima":
        e = (m.recenti(1, tipi=("missione",)) or [None])[0]
        if not e:
            robot.show(chat="WALL-E: Non ho ancora fatto nessuna missione.", tipo="say")
            return True, ""
        righe = [m.descrivi(e, passi=False)] + [f"  passo {i + 1}: {p[:90]}" for i, p in enumerate(e["passi"][:5])]
        _righe(robot, righe)
        return True, ""
    if op == "cerca":
        r = m.cerca(k["domanda"], k=4)
        righe = []
        for x in r:
            riga = m._riga_ricordo(x)
            if riga:
                righe.append("- " + riga)
        _righe(robot, ([f"Ricordo, su «{k['domanda']}»:"] + righe) if righe else [f"Non ricordo niente su «{k['domanda']}»."])
        return True, ""
    if op == "stato":
        s = m.statistiche()
        robot.show(chat=f"WALL-E: Ricordo {_pl(s['episodi'], 'episodio', 'episodi')} di quello che ho fatto, {_pl(s['persone'], 'persona', 'persone')} "
                         f"e {_pl(s['fatti'], 'fatto', 'fatti')} su di loro.", tipo="say")
        return True, ""
    if op == "dimentica":
        pid, nome = _chi(m, k["chi"])
        if pid is None:
            robot.show(chat="WALL-E: " + ("Non so chi sei, quindi non ho niente da dimenticare." if k["chi"] == "me" else f"Non conosco nessuno che si chiama {k['chi']}."), tipo="say")
            return True, ""
        SERVIZIO["conferma"] = {"pid": pid, "scade": time.time() + 30}
        robot.show(chat=f"WALL-E: Vuoi davvero che dimentichi {nome}? Cancello nome, volto e tutto quello che so. Di' 'si' entro 30 secondi.", tipo="say")
        return True, ""
    if op == "conferma":
        p = SERVIZIO.get("conferma")
        SERVIZIO["conferma"] = None
        if not p or time.time() > p["scade"] or p["pid"] != k["pid"]:
            return True, ""
        nome = (m.persona(k["pid"]) or {}).get("nome", "")
        m.persona_elimina(k["pid"])
        persone.dimentica_stato(k["pid"])
        robot.show(chat=f"WALL-E: Fatto, ho dimenticato {nome}.", tipo="say")
        return True, ""
    if op == "annulla":
        SERVIZIO["conferma"] = None
        robot.show(chat="WALL-E: Va bene, non dimentico niente.", tipo="say")
        return True, ""
    if op == "curiosita":
        pr = SERVIZIO.get("presenza")
        if pr is None:
            robot.show(chat="WALL-E: La visione non e' accesa, non faccio domande comunque.", tipo="say")
            return True, ""
        pr.curiosita = bool(k["attiva"])
        robot.show(chat="WALL-E: " + ("Ok, faccio domande alle persone nuove." if k["attiva"] else "Ok, non faccio piu' domande alle persone nuove."), tipo="say")
        return True, ""
    return False, f"operazione di memoria sconosciuta: {op}"


def auto_fatto(testo, robot):
    """Senza la presenza (volti): se chi sta parlando e' stato presentato ('mi chiamo ...') e dice una cosa personale ('mi piace il caffe''), la segna.
    Ritorna True se ha salvato qualcosa. Non solleva mai."""
    try:
        fatto = persone.estrai_fatto(testo)
        pid = persone.persona_corrente()
        if not fatto or pid is None:
            return False
        m = memoria()
        p = m.persona(pid) if m else None
        if not p:
            return False
        m.fatto_aggiungi(pid, f"{p['nome']} ha detto: «{fatto}»", fonte="auto", importanza=0.55)
        robot.show(chat=f"(mi segno che {p['nome']}: {fatto})", tipo="sys")
        return True
    except Exception:
        return False
