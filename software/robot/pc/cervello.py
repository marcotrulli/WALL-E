"""Lato PC: il CERVELLO di WALL-E. L'LLM (BIONIC, API compatibile OpenAI) sceglie la PERSONALITA' del momento
e la risposta e' costretta da uno schema JSON STRICT: puo' usare SOLO i nomi che il robot ha mandato nel
catalogo (stati, comportamenti, occhi, emozioni dei suoni). Niente gradi, niente ID motore, niente comandi
inventati: quelli li conosce solo il Raspberry.

    {"stato": "curiosando", "comportamento": "curioso", "occhi_sx": "curiosi", "occhi_dx": "curiosi",
     "emozione": "Curioso", "ferma": false, "parla": ""}

Il PC poi sceglie il file mp3 di quell'emozione tra quelli che il robot ha (ID = percorso del file) e manda
al Pi un solo comando "esprimi". Prima di ogni decisione l'LLM riceve lo stato del robot e gli eventi
recenti (limiti tagliati, mano stretta, motori caldi...).
"""
import json
import random
import re
import time
import urllib.error
import urllib.request


MISSIONI = ("nessuna", "avanti", "esplora", "cerca", "segui", "piano", "fine_missione")


def http_json(url, payload=None, timeout=120):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def pick_model(api, wanted=None):
    """Il modello GIA' CARICATO in BIONIC (API di LM Studio /api/v0/models con "state"); se non si sa, il primo della lista.
    Cosi' non si fa partire per sbaglio un altro modello dalla lista dei scaricati."""
    try:
        base = api.rsplit("/v1", 1)[0]
        info = http_json(base + "/api/v0/models", timeout=5).get("data", [])
        loaded = [m["id"] for m in info if m.get("state") == "loaded" and m.get("type") in ("vlm", "llm")]
        if wanted:
            loaded = [m for m in loaded if wanted.lower() in m.lower()] or loaded
        if loaded:
            return loaded[0]
    except Exception:
        pass
    models = [m["id"] for m in http_json(api + "/models", timeout=5).get("data", [])]
    if not models:
        raise RuntimeError("nessun modello caricato nel server LLM")
    if wanted:
        for m in models:
            if wanted.lower() in m.lower():
                return m
    return models[0]


class Cervello:
    def __init__(self, api, model, catalogo, parla=True):
        self.api, self.model, self.cat = api, model, catalogo
        self.parla = parla
        self.history = []

    # ---------------------------------------------------------------- vocabolario dal catalogo del robot
    def stati(self):
        return list(self.cat["stati"])

    def comportamenti(self):
        return list(self.cat["comportamenti"])

    def occhi(self):
        return list(self.cat["occhi"])

    def emozioni(self):
        return list(self.cat["emozioni"]) + ["nessuna"]

    def animazioni(self):
        """[(nome, descrizione, frasi)] delle animazioni a fasi create dall'utente (config/animazioni.json): l'IA le puo' lanciare."""
        try:
            from pc import animazioni as A
            return A.per_ia()
        except Exception:
            return []

    def schema(self):
        nomi = [n for n, _, _ in self.animazioni()]
        return {"type": "object", "additionalProperties": False,
                "required": ["stato", "comportamento", "occhi_sx", "occhi_dx", "emozione", "ferma", "missione", "obiettivo", "parla", "animazione"],
                "properties": {
                    "stato": {"type": "string", "enum": self.stati()},
                    "comportamento": {"type": "string", "enum": self.comportamenti()},
                    "occhi_sx": {"type": "string", "enum": self.occhi()},
                    "occhi_dx": {"type": "string", "enum": self.occhi()},
                    "emozione": {"type": "string", "enum": self.emozioni()},
                    "ferma": {"type": "boolean"},
                    "missione": {"type": "string", "enum": list(MISSIONI)},
                    "obiettivo": {"type": "string", "maxLength": 80},
                    "animazione": {"type": "string", "enum": ["nessuna"] + nomi},
                    "parla": {"type": "string", "maxLength": 160}}}

    def system_prompt(self):
        c = self.cat
        lst = lambda d: "\n".join(f"- {k}: {v}" for k, v in d.items())   # noqa: E731
        t = time.localtime()
        giorni = ["lunedi", "martedi", "mercoledi", "giovedi", "venerdi", "sabato", "domenica"]
        return (
            "Sei il cervello di WALL-E, un piccolo robot dolce, curioso e un po' timido. Ha un corpo vero: "
            "testa con due occhi a schermo (sinistro e destro, indipendenti), collo, due braccia con pinza, cingoli. "
            "Non parla come un umano: si esprime con movimenti, occhi e versi. L'utente gli parla in italiano.\n"
            "Ogni volta decidi la PERSONALITA' del momento: stato, cosa fa col corpo, come sono gli occhi e che verso fa. "
            "Rispondi SOLO con un oggetto JSON con questi campi, usando SOLO i valori elencati.\n\n"
            f"STATI (campo \"stato\"):\n{lst(c['stati'])}\n\n"
            f"COMPORTAMENTI (campo \"comportamento\", movimento del corpo):\n{lst(c['comportamenti'])}\n\n"
            f"OCCHI (campi \"occhi_sx\" e \"occhi_dx\", possono essere diversi, es. ammicca solo uno):\n{lst(c['occhi'])}\n\n"
            f"EMOZIONI dei versi (campo \"emozione\"): {', '.join(self.emozioni())}\n\n"
            "Regole:\n"
            "- Scegli quello che WALL-E farebbe davvero: un complimento lo rende felice, una cattiveria triste, "
            "una minaccia spaventato, una cosa nuova curioso.\n"
            "- Ordini di gesto (guarda, saluta, prendi...) -> il comportamento corrispondente; ordini di cammino (vai avanti, vai verso il tavolo...) -> missione, SALVO che una ANIMAZIONE dell'elenco sotto corrisponda al compito (allora usa quella).\n"
            "- \"ferma\": true SOLO se l'utente gli dice di fermarsi/stare fermo: allora comportamento \"nessuno\".\n"
            "- \"missione\": per i COMPITI che durano nel tempo e richiedono di muoversi guardando: avanti (\"vai avanti\", "
            "\"avanza\", \"cammina\", \"vai verso/davanti a...\" se NESSUNA animazione corrisponde: missione avanti, mai il "
            "comportamento avanza; in obiettivo il punto d'arrivo se c'e', es. \"arrivare davanti alla porta\", altrimenti "
            "\"andare avanti\"), esplora (\"vai ad "
            "esplorare\", \"fai un giro per casa\"), cerca (\"trova/cerca la palla\": in obiettivo cosa cercare), segui "
            "(\"seguimi\", \"vieni con me\"), fine_missione (\"basta cosi'\", \"missione finita\", \"torna tranquillo\"). "
            "\"piano\" per un compito che chiede di RAGGIUNGERE o CERCARE qualcosa di specifico (un oggetto, una persona o una sua PARTE: "
            "\"vai verso le gambe di una persona\", \"avvicinati alla bottiglia\") o una sequenza di passi con attese, quando nessuna "
            "ANIMAZIONE corrisponde: in obiettivo scrivi la richiesta in breve (il piano a fasi lo costruisce poi un pianificatore). "
            "Per tutto il resto \"nessuna\". Con una missione il comportamento e' \"nessuno\" (guida il pilota automatico) "
            "e \"obiettivo\" descrive il compito in breve; senza missione \"obiettivo\" e' \"\".\n"
            + self._testo_animazioni() +
            "- Usa le informazioni [robot] sullo stato e sugli eventi: se un motore e' caldo o non risponde evita di "
            "muovere molto (comportamento \"nessuno\" o \"riposo\") e mostrati stanco o preoccupato; se un limite e' "
            "stato tagliato sai che il movimento e' stato piu' piccolo di quello chiesto.\n"
            "- Nel [robot] puo' esserci 'ricordi: ...': sono cose che ricordi DAVVERO (persone che conosci e cosa sai di loro, missioni passate "
            "e com'e' andata). Usale per essere coerente (saluta per nome chi conosci, non ripetere un errore gia' fatto) e NON inventare "
            "ricordi che non ci sono.\n"
            "- Un messaggio che inizia con [evento dal robot] non viene dall'utente: e' qualcosa che e' successo al "
            "tuo corpo (es. qualcuno ti stringe la mano): reagisci.\n"
            + ("- \"parla\": frase brevissima SOLO se l'utente fa una domanda precisa, altrimenti \"\".\n"
               if self.parla else "- \"parla\": sempre \"\".\n")
            + f"Adesso e' {giorni[t.tm_wday]} {time.strftime('%d/%m/%Y, ore %H:%M', t)}."
        )

    def crea_animazione(self, richiesta, cat):
        """L'IA CREA la funzione: dal compito detto a voce ("vai verso le gambe di una persona") scrive un piano a fasi (azioni + condizioni di
        fine, in righe di testo) usando solo le azioni e le condizioni che il robot ha, in sintonia con la visione (YOLO). Il piano viene
        controllato; se ci sono errori l'IA li corregge (un tentativo in piu'). Ritorna (gruppo, errori, piano_grezzo)."""
        from pc import animazioni as A
        schema = {"type": "object", "additionalProperties": False, "required": ["nome", "descrizione", "fasi"],
                  "properties": {"nome": {"type": "string", "maxLength": 40}, "descrizione": {"type": "string", "maxLength": 200},
                                 "fasi": {"type": "array", "minItems": 1, "maxItems": 7, "items": {
                                     "type": "object", "additionalProperties": False,
                                     "required": ["nome", "azioni", "condizioni", "modo", "timeout_s", "al_timeout"],
                                     "properties": {"nome": {"type": "string", "maxLength": 40},
                                                    "azioni": {"type": "array", "minItems": 1, "maxItems": 5, "items": {"type": "string", "maxLength": 140}},
                                                    "condizioni": {"type": "array", "minItems": 1, "maxItems": 4, "items": {"type": "string", "maxLength": 120}},
                                                    "modo": {"type": "string", "enum": ["una", "tutte"]},
                                                    "timeout_s": {"type": "number"},
                                                    "al_timeout": {"type": "string", "enum": list(A.AL_TIMEOUT)}}}}}}
        motori = ", ".join(sorted(cat.get("motori", {}))) or "smart_servo_1..7, servo_1..6"
        sys_p = (
            "Sei il pianificatore di WALL-E, un piccolo robot su cingoli con camera, testa mobile (smart_servo_1 gira la testa: positivo = sinistra, "
            "smart_servo_2/3 la inclinano), due braccia e due occhi. L'utente ti da' un COMPITO in italiano: scrivi un PIANO A FASI che il robot "
            "eseguira' da solo, usando SOLO le azioni e le condizioni elencate. Ogni fase fa piu' azioni insieme e passa alla fase dopo quando una "
            "(modo 'una') o tutte ('tutte') le sue condizioni sono vere; timeout_s (0 = nessun limite) e al_timeout dicono cosa fare se scade.\n\n"
            + A.vocabolario(cat) + f"\nMOTORI: {motori}.\n\n"
            "Ogni azione e ogni condizione e' UNA riga: il tipo e poi campo=valore (testo tra virgolette). Esempi: "
            "scansiona classe=person parte=gambe modo=entrambi  |  raggiungi classe=person parte=gambe distanza_m=0.5 velocita=35  |  "
            "occhi sx=felici dx=felici  |  messaggio testo=\"Sono arrivato\"  |  bersaglio_visto classe=person parte=gambe  |  tempo secondi=5.\n"
            "REGOLE:\n"
            "- Se il robot non sa dove e' il bersaglio, la PRIMA fase e' 'scansiona' (cerca muovendo testa e corpo) con condizione bersaglio_visto, "
            "timeout_s 60 (un giro completo di scansione dura ~50 s) e al_timeout fermati. Poi una fase 'raggiungi' (si avvicina da solo guardando il bersaglio) con condizione "
            "bersaglio_raggiunto + (modo una) tempo come sicurezza, timeout_s 45. Infine una fase di conferma (occhi felici, messaggio).\n"
            "- 'scansiona' e 'raggiungi' vanno SOLI nella loro fase (con al massimo occhi, suono, messaggio). 'gira' va solo (con occhi/suono/messaggio).\n"
            "- Per la persona: classe=person; parte: gambe, busto, testa, tutto. Per gli altri oggetti usa il nome inglese della lista (bottle, cup, chair...). "
            "La porta NON e' una classe: per una porta/parete usa 'cingolo' + condizione ostacolo_davanti.\n"
            "- Distanze sensate: 0.4-0.8 m per toccare/avvicinarsi, 1-1.5 m per guardare da vicino. Velocita' cingoli 25-45.\n"
            "- Usa condizioni vocali (voce_frase) se l'utente dice 'aspetta che io dica...'. Non inventare azioni o campi che non esistono.\n"
            "- Poche fasi (2-5), nomi brevi. 'nome' del piano: 2-4 parole in minuscolo senza accenti.")
        shots = [
            {"role": "user", "content": "vai verso le gambe di una persona"},
            {"role": "assistant", "content": json.dumps({
                "nome": "raggiungi gambe persona", "descrizione": "Cerca una persona guardandosi intorno e si avvicina alle sue gambe.",
                "fasi": [
                    {"nome": "Cerco la persona", "azioni": ["scansiona classe=person parte=gambe modo=entrambi", "occhi sx=curiosi dx=curiosi"],
                     "condizioni": ["bersaglio_visto classe=person parte=gambe"], "modo": "una", "timeout_s": 60, "al_timeout": "fermati"},
                    {"nome": "Mi avvicino", "azioni": ["raggiungi classe=person parte=gambe distanza_m=0.5 velocita=35"],
                     "condizioni": ["bersaglio_raggiunto classe=person parte=gambe distanza_m=0.5", "bersaglio_perso classe=person parte=gambe per_s=6"],
                     "modo": "una", "timeout_s": 45, "al_timeout": "continua"},
                    {"nome": "Arrivato", "azioni": ["occhi sx=felici dx=felici", "suono emozione=Felice file=\"\"", "messaggio testo=\"Sono arrivato\""],
                     "condizioni": ["fine_azioni"], "modo": "una", "timeout_s": 0, "al_timeout": "continua"}]}, ensure_ascii=False)},
            {"role": "user", "content": "cerca una bottiglia, guardala da vicino e poi aspetta che io dica ok"},
            {"role": "assistant", "content": json.dumps({
                "nome": "guarda bottiglia", "descrizione": "Cerca una bottiglia, si avvicina e aspetta il via.",
                "fasi": [
                    {"nome": "Cerco la bottiglia", "azioni": ["scansiona classe=bottle parte=tutto modo=entrambi"],
                     "condizioni": ["bersaglio_visto classe=bottle"], "modo": "una", "timeout_s": 60, "al_timeout": "fermati"},
                    {"nome": "Mi avvicino", "azioni": ["raggiungi classe=bottle parte=tutto distanza_m=0.8 velocita=30"],
                     "condizioni": ["bersaglio_raggiunto classe=bottle distanza_m=0.8", "tempo secondi=40"], "modo": "una", "timeout_s": 0, "al_timeout": "continua"},
                    {"nome": "Aspetto il via", "azioni": ["occhi sx=curiosi dx=curiosi", "messaggio testo=\"Dimmi ok quando vuoi\""],
                     "condizioni": ["voce_frase parole=\"ok, va bene\""], "modo": "una", "timeout_s": 60, "al_timeout": "fermati"}]}, ensure_ascii=False)}]
        msgs = [{"role": "system", "content": sys_p}] + shots + [{"role": "user", "content": richiesta}]
        piano, g, errs = None, None, ["nessuna risposta"]
        for tentativo in range(2):
            payload = {"model": self.model, "max_tokens": 1400, "temperature": 0.2, "reasoning_effort": "none", "messages": msgs,
                       "response_format": {"type": "json_schema", "json_schema": {"name": "piano", "strict": True, "schema": schema}}}
            try:
                res = http_json(self.api + "/chat/completions", payload, timeout=180)
                raw = res["choices"][0]["message"]["content"]
                piano = json.loads(raw)
            except Exception as ex:
                return None, [f"l'IA non ha risposto: {ex}"], None
            g, errs = A.gruppo_da_piano(piano, cat)
            if not errs:
                break
            msgs += [{"role": "assistant", "content": raw},
                     {"role": "user", "content": "Il piano ha questi errori, correggilo e riscrivilo intero: " + "; ".join(errs[:5])}]
        return g, errs, piano

    def scegli_animazione(self, frase):
        """Piccolo selettore dedicato (risposta di poche parole, ~1 s): la frase dell'utente chiede una delle ANIMAZIONI create
        dall'utente (anche con parole diverse)? Ritorna il nome oppure 'nessuna'. Piu' preciso del cervello grande, che tende a
        preferire missioni e gesti."""
        an = self.animazioni()
        if not an:
            return "nessuna"
        nomi = [n for n, _, _ in an]
        elenco = "\n".join(f"- {n}: {d}" + (f" (si chiama anche: {'; '.join(f)})" if f else "") for n, d, f in an)
        sys_p = ("Sei il selettore di animazioni di un piccolo robot. L'utente gli dice una frase in italiano. Decidi se la frase CHIEDE di "
                 "eseguire una di queste animazioni (stesso compito, anche con parole diverse):\n" + elenco +
                 "\nRispondi con il nome esatto dell'animazione, oppure \"nessuna\" se la frase e' un'altra cosa (una domanda, un saluto, "
                 "un ordine di movimento semplice come 'vai avanti' o 'gira a destra', un'esplorazione generica, una ricerca di un oggetto).")
        shots = []
        for n, d, f in an[:6]:
            shots += [{"role": "user", "content": (f[0] if f else n)}, {"role": "assistant", "content": json.dumps({"scelta": n}, ensure_ascii=False)}]
        shots += [{"role": "user", "content": "ciao come stai"}, {"role": "assistant", "content": json.dumps({"scelta": "nessuna"})},
                  {"role": "user", "content": "vai avanti"}, {"role": "assistant", "content": json.dumps({"scelta": "nessuna"})}]
        payload = {"model": self.model, "max_tokens": 40, "temperature": 0.0, "reasoning_effort": "none",
                   "messages": [{"role": "system", "content": sys_p}] + shots + [{"role": "user", "content": frase}],
                   "response_format": {"type": "json_schema", "json_schema": {"name": "scelta", "strict": True, "schema": {
                       "type": "object", "additionalProperties": False, "required": ["scelta"],
                       "properties": {"scelta": {"type": "string", "enum": ["nessuna"] + nomi}}}}}}
        try:
            res = http_json(self.api + "/chat/completions", payload, timeout=20)
            v = json.loads(res["choices"][0]["message"]["content"]).get("scelta", "nessuna")
        except Exception:
            return "nessuna"
        return v if v in nomi else "nessuna"

    def _testo_animazioni(self):
        an = self.animazioni()
        if not an:
            return "- \"animazione\": sempre \"nessuna\".\n"
        elenco = "\n".join(f"  * {n}: {d}" + (f"  [frasi: {'; '.join(f)}]" if f else "") for n, d, f in an)
        return ("- \"animazione\": WALL-E sa fare queste ANIMAZIONI a fasi, create dall'utente (muovono motori e cingoli, guardano con la "
                "camera, aspettano condizioni). Se la richiesta corrisponde a una di queste (anche con parole diverse da quelle "
                "delle frasi), scrivi il suo nome, con missione \"nessuna\" e comportamento \"nessuno\"; altrimenti \"nessuna\".\n"
                f"{elenco}\n")

    def examples(self):
        ok_s, ok_c, ok_o, ok_e = set(self.stati()), set(self.comportamenti()), set(self.occhi()), set(self.emozioni())
        ex = []

        def add(frase, stato, comp, osx, odx, emo, ferma=False, parla="", missione="nessuna", obiettivo="", animazione="nessuna"):
            if stato in ok_s and comp in ok_c and osx in ok_o and odx in ok_o and emo in ok_e:
                ex.append((frase, {"stato": stato, "comportamento": comp, "occhi_sx": osx, "occhi_dx": odx,
                                   "emozione": emo, "ferma": ferma, "missione": missione, "obiettivo": obiettivo,
                                   "parla": parla if self.parla else "", "animazione": animazione}))
        # un esempio per ogni animazione dell'utente (con una sua frase, e una frase "con parole diverse" costruita dal nome):
        # cosi' l'IA impara che esistono e a sceglierle invece di inventare una missione
        for nome, desc, frasi in self.animazioni()[:8]:
            for fr in (frasi[:1] or [nome]) + [f"puoi fare {nome} per favore"]:
                add(f"[robot] stato attuale: fermo\n{fr}", "fermo", "nessuno", "aperti", "aperti", "nessuna", animazione=nome)
        add("[robot] stato attuale: fermo\nciao wall-e!", "fermo", "saluto", "felici", "felici", "Saluto")
        add("[robot] stato attuale: fermo\nio ti odio", "fermo", "triste", "tristi", "tristi", "Triste")
        add("[robot] stato attuale: fermo\nvai avanti", "movimento", "nessuno", "aperti", "aperti", "nessuna",
            missione="avanti", obiettivo="andare avanti")
        add("[robot] stato attuale: fermo\nvai davanti al tavolo", "movimento", "nessuno", "curiosi", "curiosi", "nessuna",
            missione="avanti", obiettivo="arrivare davanti al tavolo")
        add("[robot] stato attuale: fermo\nvai verso le gambe di una persona", "curiosando", "nessuno", "curiosi", "curiosi", "Curioso",
            missione="piano", obiettivo="raggiungere le gambe di una persona")
        add("[robot] stato attuale: movimento\nfermati!", "fermo", "nessuno", "aperti", "aperti", "nessuna", True)
        add("[robot] stato attuale: fermo\nguarda a sinistra, cosa c'e'?", "curiosando", "guarda_sinistra",
            "guarda_sinistra", "guarda_sinistra", "Curioso")
        add("[robot] stato attuale: fermo\nche ore sono?", "pensando", "pensieroso", "pensierosi", "pensierosi",
            "Pensieroso", parla=f"Sono le {time.strftime('%H:%M')}.")
        add("[robot] stato attuale: fermo\nsei bellissimo", "giocando", "innamorato", "innamorati", "ammicca", "Innamorato")
        add("[robot] stato attuale: fermo\nprendi quella pallina", "curiosando", "prendi_oggetto", "curiosi", "curiosi", "Curioso")
        add("[robot] stato attuale: fermo | eventi recenti: FORZA {\"id_motore\": \"smart_servo_5\", \"val\": 22.5} (1s fa)\n"
            "[evento dal robot] qualcuno ti stringe il braccio destro", "giocando", "felice", "sorpresi", "felici", "Felice")
        add("[robot] stato attuale: fermo\nvai ed esplora la casa", "esplorando", "nessuno", "curiosi", "curiosi", "Curioso",
            missione="esplora", obiettivo="esplorare la casa")
        add("[robot] stato attuale: fermo\ncerca la mia tazza", "curiosando", "nessuno", "curiosi", "curiosi", "Curioso",
            missione="cerca", obiettivo="trovare la tazza")
        add("[robot] stato attuale: fermo\nvieni con me", "movimento", "nessuno", "felici", "felici", "Felice",
            missione="segui", obiettivo="seguire la persona")
        add("[robot] stato attuale: esplorando\nok basta cosi', missione finita", "fermo", "riposo", "felici", "felici",
            "Felice", missione="fine_missione")
        add("[robot] stato attuale: fermo | problemi motori: smart_servo_2=TEMP_ALTA\nballa!", "fermo", "nessuno",
            "assonnati", "assonnati", "Triste")
        return ex

    # ---------------------------------------------------------------- decisione
    def decide(self, text, robot_context="", image_b64=None):
        """image_b64: fotogramma della camera del Pi (JPEG base64) se l'utente chiede di guardare."""
        user = (f"[robot] {robot_context}\n" if robot_context else "") + text
        content = user if not image_b64 else [
            {"type": "text", "text": user + "\n(in allegato quello che vedi adesso con la tua camera)"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + image_b64}}]
        shots = []
        for frase, piano in self.examples():
            shots += [{"role": "user", "content": frase}, {"role": "assistant", "content": json.dumps(piano, ensure_ascii=False)}]
        msgs = [{"role": "system", "content": self.system_prompt()}] + shots + self.history + [{"role": "user", "content": content}]
        payload = {"model": self.model, "messages": msgs, "max_tokens": 200, "temperature": 0.3,
                   # niente "ragionamento" (Gemma 4, Qwen3...): al robot serve la risposta subito (0,3 s invece di 3,5 s)
                   "reasoning_effort": "none",
                   "response_format": {"type": "json_schema",
                                       "json_schema": {"name": "personalita", "strict": True, "schema": self.schema()}}}
        t0 = time.monotonic()
        try:
            res = http_json(self.api + "/chat/completions", payload, timeout=45)
        except urllib.error.HTTPError:
            payload.pop("response_format")          # server senza schema: il JSON lo chiedo a parole e lo controllo io
            res = http_json(self.api + "/chat/completions", payload, timeout=45)
        raw = res["choices"][0]["message"]["content"]
        plan, fixed = self.validate(raw)
        plan["_secondi"] = round(time.monotonic() - t0, 1)
        plan["_corretto"] = fixed
        self.history += [{"role": "user", "content": user},
                         {"role": "assistant", "content": json.dumps({k: v for k, v in plan.items() if not k.startswith("_")},
                                                                     ensure_ascii=False)}]
        del self.history[:-8]
        return plan

    def validate(self, raw):
        """Doppio controllo anche se il server rispetta lo schema: qualsiasi valore fuori lista viene corretto."""
        m = re.search(r"\{.*\}", raw or "", re.S)
        try:
            d = json.loads(m.group(0)) if m else {}
        except json.JSONDecodeError:
            d = {}
        fixed = []

        def pick(key, allowed, default):
            v = d.get(key)
            if v in allowed:
                return v
            low = {a.lower(): a for a in allowed}
            if isinstance(v, str) and v.lower() in low:
                return low[v.lower()]
            fixed.append(f"{key}={v!r}->{default}")
            return default
        plan = {
            "stato": pick("stato", self.stati(), "fermo"),
            "comportamento": pick("comportamento", self.comportamenti(), "nessuno"),
            "occhi_sx": pick("occhi_sx", self.occhi(), "aperti"),
            "occhi_dx": pick("occhi_dx", self.occhi(), "aperti"),
            "emozione": pick("emozione", self.emozioni(), "nessuna"),
            "ferma": bool(d.get("ferma")),
            "missione": pick("missione", list(MISSIONI), "nessuna"),
            "obiettivo": str(d.get("obiettivo") or "").strip()[:80],
            "animazione": pick("animazione", ["nessuna"] + [n for n, _, _ in self.animazioni()], "nessuna"),
            "parla": str(d.get("parla") or "").strip()[:160] if self.parla else "",
        }
        if plan["animazione"] != "nessuna":                  # l'animazione decide: niente missione ne' gesto in piu'
            plan["missione"], plan["comportamento"], plan["obiettivo"] = "nessuna", "nessuno", ""
        return plan, fixed

    def to_command(self, plan):
        """Piano dell'LLM -> campi del comando 'esprimi' (con l'ID del file mp3 scelto tra quelli del robot)."""
        clips = self.cat["emozioni"].get(plan["emozione"], [])
        return {"stato": plan["stato"], "comportamento": plan["comportamento"],
                "occhi_sx": plan["occhi_sx"], "occhi_dx": plan["occhi_dx"],
                "suono": random.choice(clips) if clips else None,
                "emozione": plan["emozione"] if clips else None}
