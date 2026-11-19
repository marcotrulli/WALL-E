"""Cose in comune a tutti i programmi: configurazione, log, percorsi."""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.environ.get("WALLE_CONFIG", os.path.join(ROOT, "config", "robot.json"))


def _su_raspberry():
    """True solo sul Raspberry del robot. Prima bastava "e' Linux", ma su un PC Linux (es. Fedora) il programma del PC credeva di essere
    il Pi (cartella audio sbagliata, camere vere cercate sul PC). WALLE_RUOLO=pi / pc forza la scelta."""
    ruolo = os.environ.get("WALLE_RUOLO", "").strip().lower()
    if ruolo in ("pi", "pc"):
        return ruolo == "pi"
    if not sys.platform.startswith("linux"):
        return False
    try:
        with open("/proc/device-tree/model", "rb") as f:
            return b"raspberry" in f.read().lower()
    except OSError:
        return False


ON_PI = _su_raspberry()


def cartella_dati(*parti):
    """Dove vanno i dati pesanti (modelli, registro, memoria, rapporti, monitor). WALLE_DATI_BASE la sceglie; altrimenti D:/WALL-E su
    Windows se esiste (C: e' quasi pieno), se no ~/WALL-E-dati (Linux e altri PC). Non crea la cartella."""
    base = os.environ.get("WALLE_DATI_BASE")
    if not base:
        base = r"D:\WALL-E" if os.name == "nt" and os.path.isdir(r"D:\WALL-E") else os.path.join(os.path.expanduser("~"), "WALL-E-dati")
    return os.path.join(os.path.abspath(os.path.expanduser(base)), *parti)


def accesso_pi():
    """Indirizzo, utente e password SSH del Raspberry. Ordine: valori predefiniti < config/pi_accesso.json (solo su questo PC, NON va su
    GitHub) < variabili WALLE_PI_IP / WALLE_PI_USER / WALLE_PI_PASS. Password vuota = si usano le chiavi SSH (consigliato)."""
    d = {"ip": "192.168.1.188", "utente": "pi", "password": ""}
    try:
        with open(os.path.join(ROOT, "config", "pi_accesso.json"), encoding="utf-8") as f:
            d.update({k: v for k, v in json.load(f).items() if k in d and isinstance(v, str)})
    except (OSError, ValueError):
        pass
    for k, env in (("ip", "WALLE_PI_IP"), ("utente", "WALLE_PI_USER"), ("password", "WALLE_PI_PASS")):
        if os.environ.get(env):
            d[k] = os.environ[env]
    return d


PI_IP = accesso_pi()["ip"]

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass


def _merge(base, extra):
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v


def load_config(path=CONFIG_PATH):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    # config/locale.json (facoltativo): impostazioni di QUESTA macchina, es. l'indirizzo del PC coi simulatori.
    # La scrive deploy_robot.py sul Pi; non va modificato robot.json.
    local = os.path.join(os.path.dirname(path), "locale.json")
    if os.path.exists(local):
        with open(local, encoding="utf-8") as f:
            _merge(cfg, json.load(f))
    # chiavi che iniziano con "_" sono commenti
    cfg["riflessi"] = {k: v for k, v in cfg.get("riflessi", {}).items() if not k.startswith("_")}
    try:                                   # le espressioni degli occhi disegnate nell'editor (config/occhi.json) sono occhi come gli altri
        import occhi as _occhi
        _occhi.aggiungi_al_catalogo(cfg.setdefault("occhi", {}), _occhi.carica(os.path.join(os.path.dirname(path), "occhi.json")))
    except Exception:
        pass
    return cfg


def camere(cfg):
    """Le camere del robot, in ordine: {nome: impostazioni complete}. Config "camere" (vedi pi/camera.py); se manca c'e' solo "testa" con le impostazioni di
    "camera", come sempre. Ogni camera eredita le impostazioni generali di "camera" (risoluzione, fps, qualita'...) e le sue le sovrascrivono."""
    base = dict(cfg.get("camera", {}))
    base.setdefault("larghezza", 640)
    base.setdefault("altezza", 480)
    base.setdefault("fps", 15)
    base.setdefault("qualita", 70)
    base.setdefault("porta", 8080)
    elenco = {k: v for k, v in (cfg.get("camere") or {}).items() if not str(k).startswith("_") and isinstance(v, dict)}
    if not elenco:
        elenco = {"testa": {}}
    out, porte = {}, set()
    for i, (nome, c) in enumerate(elenco.items()):
        m = dict(base)
        m.update(c)
        m["nome"] = nome
        m.setdefault("sorgente", "csi")
        if "porta" not in c:
            m["porta"] = base["porta"] + i                     # la prima tiene la porta di sempre (8080), le altre a seguire
        if "attiva" not in c and i > 0:
            m["attiva"] = False                                # una camera in piu' non si accende da sola finche' non lo dici tu
        if m["sorgente"] not in ("csi", "usb", "finta"):
            m["sorgente"] = "csi"
        if m["porta"] in porte:
            m["porta"] = max(porte) + 1
        porte.add(m["porta"])
        out[nome] = m
    return out


def motors_of(cfg, gruppo=None, tipo=None):
    return {mid: m for mid, m in cfg["motori"].items()
            if (gruppo is None or m["gruppo"] == gruppo) and (tipo is None or m["tipo"] == tipo)}


def audio_dir(cfg):
    env = os.environ.get("WALLE_AUDIO_DIR")
    if env:
        return os.path.abspath(os.path.expanduser(env))
    a = cfg.get("audio", {})
    if ON_PI:
        return os.path.abspath(os.path.expanduser(a.get("cartella_pi", "~/walle/audio")))
    # la cartella dei suoni sul PC: quella della config, poi le posizioni note (cartella WALL-E sul desktop, pacchetto GitHub "audio")
    for c in (a.get("cartella_pc", "../../Audio MP3"), "../../Audio MP3", "../../audio", "../audio"):
        p = os.path.abspath(os.path.join(ROOT, os.path.expanduser(c)))
        if os.path.isdir(p):
            return p
    return os.path.abspath(os.path.join(ROOT, a.get("cartella_pc", "../../Audio MP3")))


def sound_catalog(cfg):
    """Suoni che il Pi possiede davvero: ID = percorso relativo del file mp3 (es. 'creati/stupore.mp3').
    Le emozioni vengono dal progetto di Audio Studio (walle_studio.json, copiato insieme agli mp3)."""
    base = audio_dir(cfg)
    ids = []
    for root, _, files in os.walk(base):
        for f in files:
            if f.lower().endswith(".mp3"):
                ids.append(os.path.relpath(os.path.join(root, f), base).replace(os.sep, "/"))
    ids.sort()
    have = set(ids)
    emozioni = {}
    try:
        with open(os.path.join(base, "walle_studio.json"), encoding="utf-8") as f:
            studio = json.load(f)
        for name, e in studio.get("emotions", {}).items():
            clips = [c for c in e.get("clips", []) if c in have]
            if clips and name.lower() not in ("generale", "generali"):
                emozioni[name] = clips
    except (OSError, ValueError):
        pass
    return {"cartella": base, "suoni": ids, "emozioni": emozioni}


def make_log(name, color=""):
    """log('testo') -> '12:03:04.512 [rx] testo'."""
    reset = "\033[0m" if color else ""

    def log(*parts):
        t = time.strftime("%H:%M:%S") + ".%03d" % (int(time.time() * 1000) % 1000)
        print(f"{t} {color}[{name}]{reset} " + " ".join(str(p) for p in parts), flush=True)
    return log


if os.name == "nt":                      # colori ANSI nella console di Windows
    os.system("")
