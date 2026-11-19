"""Prova (senza robot) del riconoscimento dei comandi al corpo: python bench\\prova_corpo.py"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from pc.funzioni import interpreta  # noqa: E402

c = json.load(open(os.path.join(os.path.dirname(HERE), "config", "robot.json"), encoding="utf-8"))
cat = {"motori": {k: {"parte": m["parte"], "giunto": m["giunto"], "min": m["min"], "max": m["max"], "riposo": m.get("riposo")}
                  for k, m in c["motori"].items() if not k.startswith("cingolo_")},
       "comportamenti": {k: "" for k in c["comportamenti"]},
       "cingoli": sorted(k for k in c["motori"] if k.startswith("cingolo_")),
       "emozioni": {"Felice": ["f.mp3"], "Triste": ["t.mp3"], "Curioso": ["c.mp3"], "Spaventato": ["s.mp3"], "Arrabbiato": ["a.mp3"]}}
tel = {"dati": {"smart_servo_1": {"pos": 30}, "smart_servo_4": {"pos": 40}}}

# (frase, cosa mi aspetto: id motore / nome comportamento / None)
CASI = [
    # testa e braccia a parole
    ("muovi la testa", "muovi_testa"), ("Wall-E, gira la testa a destra", "smart_servo_1"),
    ("guarda a sinistra", "smart_servo_1"), ("guarda su", "smart_servo_2"), ("guarda giù", "smart_servo_2"),
    ("inclina la testa a sinistra", "smart_servo_3"), ("fai no con la testa", "scuoti_testa"),
    ("fai sì con la testa", "annuisci"), ("alza il braccio sinistro", "smart_servo_6"),
    ("abbassa il braccio destro", "smart_servo_4"), ("alza le braccia", "alza_braccia"),
    ("piega il gomito destro", "smart_servo_5"), ("apri la pinza sinistra", "servo_6"), ("chiudi la pinza destra", "servo_3"),
    ("saluta con la sinistra", "saluta_sinistra"), ("saluta", "saluto"), ("ruota il polso destro", "ruota_polso_destro"),
    ("gira la testa a sinistra di 20 gradi ancora", "smart_servo_1"), ("alza un po' il braccio destro", "smart_servo_4"),
    ("alza il braccio dx di 30 gradi", "smart_servo_4"), ("stendi il braccio sinistro", "stendi_braccio_sinistro"),
    ("testa dritta", "guarda_avanti"), ("alza il braccio", "smart_servo_4"),
    # smart servo (nome invariato)
    ("muovi lo smart servo 3 a 20 gradi", "smart_servo_3"), ("smart servo 7 a 50 gradi", "smart_servo_7"),
    ("smart servo tre a venti gradi", "smart_servo_3"), ("smart_servo_5 a 40", "smart_servo_5"),
    ("motore 4 a riposo", "smart_servo_4"), ("motore quattro a riposo", "smart_servo_4"),
    ("porta smart servo cinque di dieci gradi in più", "smart_servo_5"),
    # servo normali: servo_N
    ("muovi servo 2 a 45", "servo_2"), ("servo_1 a 45", "servo_1"), ("servo uno a quarantacinque", "servo_1"),
    ("servo trattino basso due al massimo", "servo_2"), ("porta servo sei a sessanta", "servo_6"),
    ("servo numero tre di dieci gradi in più", "servo_3"), ("servo 5 al minimo", "servo_5"),
    ("porta servo tre a cento venti", "servo_3"),
    # stepper dei bracci: braccio_stepper_destro / sinistro
    ("porta braccio_stepper_destro a 30", "braccio_stepper_destro"), ("braccio stepper destro a trenta", "braccio_stepper_destro"),
    ("muovi braccio stepper sinistro a ottanta", "braccio_stepper_sinistro"), ("stepper destro a cento", "braccio_stepper_destro"),
    ("braccio stepper sx al massimo", "braccio_stepper_sinistro"),
    ("porta braccio trattino basso stepper trattino basso destro a 50", "braccio_stepper_destro"),
    ("muovi stepper sinistro a riposo", "braccio_stepper_sinistro"), ("asse destro a 80", "braccio_stepper_destro"),
    ("braccio stepper destro a 50 mm", "braccio_stepper_destro"),
    # giunti con valore
    ("gomito destro a 40 gradi", "smart_servo_5"), ("spalla sinistra a 90", "smart_servo_6"),
    ("polso flessione dx a 100", "servo_2"), ("polso sx a 45", "servo_4"), ("pinza destra a 70", "servo_3"),
    ("collo base a 20", "smart_servo_1"), ("inclinazione testa a 15", "smart_servo_3"),
    # cingoli
    ("muovi cingolo_destro", "cingolo_destro"), ("cingolo destro avanti", "cingolo_destro"),
    ("muovi cingolo trattino basso destro", "cingolo_destro"), ("cingolo sinistro indietro", "cingolo_sinistro"),
    ("cingolo dx avanti a trenta", "cingolo_destro"), ("cingolo sinistro indietro per due secondi", "cingolo_sinistro"),
    ("cingoli avanti", "entrambi"), ("porta cingolo_sinistro a 50 per tre secondi", "cingolo_sinistro"),
    ("muovi il cingolo destro", "cingolo_destro"),
    # curve sul posto
    ("gira a destra", "gira_DX_90"), ("gira a sinistra", "gira_SX_90"), ("gira di 180 gradi a destra", "gira_DX_180"),
    ("girati a sinistra di 90 gradi", "gira_SX_90"), ("gira di centottanta gradi verso destra", "gira_DX_180"),
    ("mezzo giro a destra", "gira_DX_180"), ("mezzo giro a sinistra", "gira_SX_180"), ("fai dietrofront", "gira_DX_180"),
    ("fai un giro su te stesso", "gira_DX_360"), ("un quarto di giro a sinistra", "gira_SX_90"),
    ("ruota a destra di 45 gradi", "gira_DX_45"), ("voltati a sinistra", "gira_SX_90"), ("fai un giro completo a sinistra", "gira_SX_360"),
    ("gira a destra di trecentosessanta gradi", "gira_DX_360"), ("gira di 30 gradi a sinistra", "gira_SX_30"),
    # avanti / indietro a tempo
    ("vai avanti per 3 secondi", "entrambi"), ("indietreggia", "entrambi"), ("vai indietro per due secondi", "entrambi"),
    ("fai un passo avanti", "entrambi"), ("fai un passo indietro", "entrambi"), ("torna indietro", "entrambi"),
    # posizioni, gesti, emozioni, versi, informazioni
    ("mettiti a riposo", "riposo"), ("rilassati", "riposo"), ("balla", "balla"), ("abbracciami", "abbraccio"),
    ("prendi l'oggetto", "prendi_oggetto"), ("lascia l'oggetto", "lascia_oggetto"),
    ("sii felice", "felice"), ("fai il triste", "triste"), ("mostrati arrabbiato", "arrabbiato"), ("fai il curioso", "curioso"),
    ("fai un verso", "verso"), ("fai un suono triste", "verso"), ("fai un verso felice", "verso"),
    ("stato dei motori", "info"), ("temperatura dei motori", "info"), ("cosa sai fare", "info"), ("quali comandi conosci", "info"),
    # NON sono comandi al corpo (ci pensa l'LLM / le missioni)
    ("vai a sinistra", "SEQ_SX_90"), ("vai a destra", "SEQ_DX_90"), ("vai a destra per 3 secondi", "SEQ_DX_90"),
    ("spostati a sinistra", "SEQ_SX_90"), ("vai verso sinistra di 45 gradi", "SEQ_SX_45"), ("Wall-E vai a sx", "SEQ_SX_90"),
    ("vai a sinistra del divano", None), ("vai a destra verso la porta", None), ("alza il braccio a destra", "smart_servo_4"),
    ("vai avanti", None), ("guarda che bella giornata", None), ("ciao come stai", None),
    ("ora sei bravo", None), ("sei triste?", None), ("come stai", None), ("fai finta di niente", None), ("vai a destra del tavolo", None),
    ("gira intorno al tavolo", None), ("balli bene", None), ("un po' di gioia", None), ("vai davanti alla porta", None), ("seguimi", None),
]
ko = 0
for f, atteso in CASI:
    r = interpreta(f, cat, tel)
    if r is None:
        got = None
    elif "comportamento" in r:
        got = r["comportamento"]
    elif "cingolo" in r:
        got = r["cingolo"]["id"]
    elif "sequenza" in r:
        g = r["sequenza"][0]["gira"]
        got = f"SEQ_{g['dir']}_{g['gradi']}"
    elif "gira" in r:
        got = f"gira_{r['gira']['dir']}_{r['gira']['gradi']}"
    elif "info" in r:
        got = "info"
    elif "verso" in r:
        got = "verso"
    else:
        got = sorted(r["pose"])[0]
    ok = got == atteso
    ko += not ok
    print(("OK  " if ok else "ERR ") + f"{f!r:60} -> {r['descr'] if r else None}" + ("" if ok else f"   (atteso {atteso})"))
print(f"\n{len(CASI) - ko}/{len(CASI)} giusti")
sys.exit(1 if ko else 0)
