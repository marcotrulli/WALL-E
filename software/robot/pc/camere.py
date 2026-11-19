"""CAMERE sul PC: quali camere ha il robot, dove sono (porta del flusso MJPEG) e chi le sta guardando.

Il catalogo del Pi ha "camere": {"testa": {"porta": 8080, "attiva": true, "sorgente": "csi", ...}, "busto": {"porta": 8081, ...}}. Questo modulo lo trasforma in
indirizzi e tiene un lettore MJPEG (pc.percezione.MjpegReader) per ogni camera che serve davvero. Con una sola camera (oggi) funziona come sempre:
la camera principale e' "testa" a http://<pi>:8080/stream.

    cam = Camere(host="192.168.1.188", cat=catalogo)
    cam.nomi()              ['testa', 'busto']
    cam.url('busto')        'http://192.168.1.188:8081/stream'
    cam.url('busto', 'snapshot.jpg')
    cam.attiva('busto')     True/False secondo il catalogo (o l'ultimo evento CAMERA del Pi)
    cam.evento(e)           aggiorna lo stato da un evento {"evt": "CAMERA", "nome": "busto", "attiva": true, "porta": 8081}
"""
PRINCIPALE = "testa"


class Camere:
    def __init__(self, host, cat=None, porta_predefinita=8080):
        self.host = host
        cat = cat or {}
        info = cat.get("camere")
        if not isinstance(info, dict) or not info:                  # Pi con la versione vecchia (una camera sola)
            info = {PRINCIPALE: {"porta": cat.get("camera_porta", porta_predefinita), "attiva": True, "sorgente": "csi"}}
        self.info = {n: dict(c) for n, c in info.items() if isinstance(c, dict)}
        self.lettori = {}

    def nomi(self):
        return list(self.info)

    def principale(self):
        return PRINCIPALE if PRINCIPALE in self.info else next(iter(self.info))

    def porta(self, nome):
        return int(self.info.get(nome, self.info[self.principale()]).get("porta", 8080))

    def url(self, nome=None, risorsa="stream"):
        return f"http://{self.host}:{self.porta(nome or self.principale())}/{risorsa}"

    def attiva(self, nome):
        return bool(self.info.get(nome, {}).get("attiva"))

    def altre(self):
        """Le camere che NON sono la principale."""
        return [n for n in self.info if n != self.principale()]

    def evento(self, e):
        """Evento CAMERA del Pi: aggiorna attiva/porta. Ritorna il nome della camera cambiata (o None)."""
        nome = e.get("nome") or self.principale()               # un Pi vecchio non manda il nome: e' la principale
        if nome not in self.info:
            self.info[nome] = {}
        self.info[nome]["attiva"] = bool(e.get("attiva"))
        if e.get("porta"):
            self.info[nome]["porta"] = int(e["porta"])
        return nome

    def lettore(self, nome, crea):
        """Il lettore di quella camera (lo crea con crea(url) la prima volta)."""
        if nome not in self.lettori:
            self.lettori[nome] = crea(self.url(nome))
        return self.lettori[nome]

    def ferma(self, nome=None):
        for n in ([nome] if nome else list(self.lettori)):
            r = self.lettori.pop(n, None)
            if r is not None:
                try:
                    r.stop()
                except Exception:
                    pass
