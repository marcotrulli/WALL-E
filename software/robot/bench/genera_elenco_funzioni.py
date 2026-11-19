"""Scrive 'elenco_funzioni_vocali.txt' (nella cartella 'software test'): tutte le funzioni vocali con descrizione, frasi d'esempio e SIMULAZIONE di
cosa farebbe il robot. Stesse informazioni della scheda "Funzioni" dell'app.   python bench\\genera_elenco_funzioni.py"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("WALLE_MEMORIA", os.path.join(tempfile.mkdtemp(), "elenco.db"))       # niente tocca la memoria vera
sys.path.insert(0, os.path.dirname(HERE))
from pc import funzioni as F  # noqa: E402
from pc.funzioni_ui import NOMI_GRUPPO, ORDINE, _catalogo_locale  # noqa: E402

cat = _catalogo_locale()
voci = F.catalogo()
righe = ["ELENCO DELLE FUNZIONI VOCALI DI WALL-E", "======================================",
         "Generato automaticamente da pc/funzioni.py, pc/funzioni_extra.py e pc/funzioni_memoria.py (lo stesso elenco e' nella scheda 'Funzioni' dell'app).",
         f"{len(voci)} funzioni. Il robot le capisce a parole SENZA passare dall'IA; una frase che nessuna riconosce va all'IA (missioni, conversazione).",
         "I tempi sono stime (secondi dall'inizio): i cingoli sono comandati per tempi brevi (max 4 s a comando); STOP ferma anche le sequenze.", ""]
gruppi = {}
for v in voci:
    gruppi.setdefault(v["gruppo"], []).append(v)
for g in [x for x in ORDINE if x in gruppi] + [x for x in gruppi if x not in ORDINE]:
    righe += [f"=== {NOMI_GRUPPO.get(g, g).upper()} ({len(gruppi[g])}) ===", ""]
    for v in gruppi[g]:
        righe.append(f"* {v['nome']}   [priorita' {v['priorita']}]")
        if v["descrizione"]:
            righe.append("    " + v["descrizione"])
        if v["nome"] == "animazione_vocale":
            righe.append("")
            continue
        for e in v["esempi"][:6]:
            a = F.interpreta(e.replace("'", " "), cat, {})
            righe.append(f"    \"{e}\"")
            if a:
                ev, d = F.simula(a, cat)
                for t, txt in ev[:12]:
                    righe.append(f"        {t:5.1f} s  {txt}")
                if len(ev) > 12:
                    righe.append(f"        ... altri {len(ev) - 12} passi")
                righe.append(f"        (durata circa {d:.1f} s)")
        righe.append("")
out = os.path.join(os.path.dirname(os.path.dirname(HERE)), "elenco_funzioni_vocali.txt")
open(out, "w", encoding="utf-8").write("\n".join(righe))
print(out, len(righe), "righe")
