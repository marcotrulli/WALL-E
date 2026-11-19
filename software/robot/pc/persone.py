"""PERSONE: cosa si dice di se' ("mi chiamo Marco", "mi piace il caffe'") e chi e' l'interlocutore adesso. Solo testo, niente modelli.

  estrai_nome(frase, atteso)   il nome in "mi chiamo Marco" / "sono Marco" / "Marco" (se il robot ha appena chiesto il nome)
  estrai_fatto(frase)          la parte personale di una frase ("mi piace il caffe'", "ho un cane che si chiama Briciola", "lavoro come
                               medico"), o None se la frase non dice niente di personale
  estrai_ricorda(frase)        "ricordati che domani ho un esame" -> "domani ho un esame"
  STATO                        persona_corrente(): chi sta parlando (l'ultima persona riconosciuta/presentata), per attribuirgli i fatti
Condiviso da pc/presenza.py (volti), pc/funzioni_memoria.py (comandi a voce) e dai due programmi (assistente e app).
"""
import re
import threading
import time
import unicodedata

NON_NOMI = set("""si no boh ciao salve buongiorno buonasera ok okay va bene male benissimo cosi cosi niente nessuno nulla io tu lui lei noi voi wall walle
 robot grazie prego scusa certo forse magari ancora basta stop fermo vai avanti indietro destra sinistra gira stanco stanca contento contenta
 felice triste qui li la quindi allora dai su giu non lo so cosa chi come dove quando perche che il un una lo gli le
 sono piacere nome""".split())
STATO = {"corrente": None, "t": 0.0, "presenti": {}}          # presenti: persona_id -> ultima volta vista (monotonic... time.time)
_LOCK = threading.Lock()


def _norm(t):
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _valido(nome):
    nome = re.sub(r"[^A-Za-zÀ-ÿ' \-]", "", nome or "").strip(" '-")
    if not (2 <= len(nome) <= 24):
        return None
    if any(_norm(p) in NON_NOMI for p in nome.split()):
        return None
    return " ".join(p[:1].upper() + p[1:].lower() if not p.isupper() or len(p) > 3 else p for p in nome.split())


CAP = r"[A-ZÀ-Ý][A-Za-zÀ-ÿ']{1,20}"
_ESPLICITO = re.compile(r"(?:\bmi chiamo|\bil mio nome (?:e|è)|\bmi chiamano|\bchiamami|\bpuoi chiamarmi|\bpotete chiamarmi|\bio sono)\s+"
                        r"([A-Za-zÀ-ÿ']{2,20}(?:\s+[A-Z][A-Za-zÀ-ÿ']{1,20})?)", re.I)
_SONO = re.compile(r"\b(?i:sono)\s+(" + CAP + r"(?:\s+" + CAP + r")?)")


def estrai_nome(frase, atteso=False):
    """Il nome detto, o None. Con atteso=True (il robot ha appena chiesto "come ti chiami?") basta anche la sola parola: "Marco", "marco rossi",
    "sono Marco". Fuori da quel momento serve la formula esplicita ("mi chiamo Marco", "chiamami Marco"): "sono stanco" non e' un nome."""
    f = " ".join((frase or "").replace(",", " ").replace(".", " ").replace("!", " ").replace("?", " ").split())
    if not f:
        return None
    m = _ESPLICITO.search(f)
    if m:
        nome = m.group(1)
        # "mi chiamo Marco e ho 30 anni": il nome si ferma alla prima parola minuscola dopo il primo nome
        parti = nome.split()
        if len(parti) > 1 and not parti[1][:1].isupper():
            nome = parti[0]
        return _valido(nome)
    if atteso:
        m = _SONO.search(f)                                     # "Sono Luca" (anche "Sono Marco e ho 30 anni")
        if m:
            return _valido(m.group(1))
        m = re.fullmatch(r"(?:sono|io sono|mi chiamo)\s+([A-Za-zÀ-ÿ']{2,20})", f, re.I)       # "sono luca" minuscolo
        if m:
            return _valido(m.group(1))
        primo = re.split(r"[,;]", (frase or "").strip(), maxsplit=1)[0]                       # "Marco, piacere" -> "Marco"
        primo = " ".join(primo.replace(".", " ").replace("!", " ").replace("?", " ").split())
        parole = primo.split()
        if 1 <= len(parole) <= 2 and all(re.fullmatch(r"[A-Za-zÀ-ÿ']{2,20}", p) for p in parole):
            return _valido(primo)
    return None


_TEMI = r"(?:cane|cani|gatto|gatti|figli|figlio|figlia|fratello|fratelli|sorella|sorelle|moglie|marito|fidanzato|fidanzata|nipote|nipoti|anni|macchina|moto|bici|bicicletta|casa|lavoro|esame|esami|passione|hobby|pesce|pesci|tartaruga|criceto|uccellino|pappagallo)"
FATTI = [re.compile(p, re.I) for p in (
    r"\b(?:domani|stasera|dopodomani|questo weekend) ho\b.{2,80}",
    r"\b(?:non )?mi (?:piace|piacciono)\b.{2,120}",
    r"\b(?:adoro|amo|odio|detesto|preferisco|adoriamo)\b.{2,120}",
    r"\bho (?:un|una|uno|due|tre|quattro|cinque|\d+) " + _TEMI + r".{0,100}",
    r"\bho \d{1,3} anni\b.{0,40}",
    r"\b(?:il mio|la mia|i miei|le mie) (?:\w+ )?(?:si chiama|si chiamano|e|è|sono|preferito|preferita|preferiti|preferite)\b.{2,100}",
    r"\bil mio compleanno\b.{2,60}",
    r"\bsono nato\b.{2,60}",
    r"\b(?:vivo|abito|sto) (?:a|in|vicino a)\b.{2,60}",
    r"\blavoro (?:come|a|in|per|presso|da)\b.{2,60}",
    r"\bfaccio (?:il|la|l'|lo) \w+.{0,50}",
    r"\bstudio\b.{2,60}",
    r"\bsono (?:un|una|uno) (?:medico|dottore|dottoressa|ingegnere|insegnante|professore|professoressa|studente|studentessa|avvocato|cuoco|cuoca|"
    r"infermiere|infermiera|operaio|operaia|impiegato|impiegata|artista|musicista|programmatore|programmatrice|pensionato|pensionata)\b.{0,40}",
)]
DOMANDA = re.compile(r"\?|^\s*(?:che|chi|come|quando|dove|perche|perché|cosa|quale|quanto|sai|puoi|vuoi)\b", re.I)


def estrai_fatto(frase):
    """La parte personale della frase, pulita, o None. Le domande ("ti piace il caffe'?") non sono fatti."""
    f = " ".join((frase or "").split())
    if not f or len(f) > 220 or DOMANDA.search(f):
        return None
    for rx in FATTI:
        m = rx.search(f)
        if m:
            return m.group(0).strip(" .,;!")
    return None


_RICORDA = re.compile(r"\b(?:ricordati|ricorda|tieni a mente|non dimenticare|non dimenticarti|segnati|annota|prendi nota|memorizza)\b"
                      r"(?: che| di| questo:?)?\s+(.{3,200})", re.I)


def estrai_ricorda(frase):
    m = _RICORDA.search(" ".join((frase or "").split()))
    return m.group(1).strip(" .,;!") if m else None


# ---------------------------------------------------------------------------------------------------------------- chi parla adesso
def imposta_corrente(pid):
    with _LOCK:
        STATO["corrente"], STATO["t"] = pid, time.time()


def vista(pid, t=None):
    with _LOCK:
        STATO["presenti"][pid] = t or time.time()


def persona_corrente(max_eta=600):
    """persona_id di chi sta parlando (riconosciuto o presentato negli ultimi `max_eta` secondi), altrimenti None."""
    with _LOCK:
        if STATO["corrente"] is not None and time.time() - STATO["t"] <= max_eta:
            return STATO["corrente"]
    return None


def presenti(max_eta=90):
    """persona_id viste negli ultimi `max_eta` secondi (la piu' recente per prima)."""
    with _LOCK:
        adesso = time.time()
        return [p for p, t in sorted(STATO["presenti"].items(), key=lambda x: -x[1]) if adesso - t <= max_eta]


def dimentica_stato(pid):
    with _LOCK:
        if STATO["corrente"] == pid:
            STATO["corrente"] = None
        STATO["presenti"].pop(pid, None)
