"""Lato PC: CARICO COSTANTE sulla GPU.

La percezione lavora a raffiche (un fotogramma ogni ~80 ms: GPU a bursts, poi ferma): il carico dell'alimentatore
oscilla a ~12 Hz e, sul PC dell'utente, l'alimentatore (Corsair RM850e) "clicca" proprio con quel tipo di carico
(con OCCT a carico costante non clicca mai). Questo riempie i vuoti: un lavoro di riempimento continuo (prodotti
tra matrici) tiene la GPU sempre occupata; l'analisi (YOLO, profondita') gira su un flusso a priorita' piu' alta,
quindi passa davanti al riempimento e la potenza totale resta quasi una retta.

    fill = CaricoCostante(torch, "cuda:0", livello=0.5); fill.start() ... fill.stop()
    with fill.priorita():       # il lavoro vero (YOLO ecc.) dentro questo blocco ha la precedenza
        ...
livello 0..1 = grandezza delle matrici, 128..2048 (0 = leggero, 1 = pesante): piu' alto = piu' potenza. Gia' a 0.5 la GPU
tocca il limite di potenza (180 W): per un carico costante MA moderato servono livelli bassi (0.0-0.3).
"""
import contextlib
import threading
import time


class CaricoCostante:
    def __init__(self, torch, device="cuda:0", livello=0.5):
        self.torch, self.device = torch, device
        self.livello = max(0.0, min(1.0, livello))
        self.n = int(128 * (16 ** self.livello)) // 32 * 32        # 128 .. 2048 (scala geometrica)
        self.alive = False
        self.thread = None
        self.hp = torch.cuda.Stream(device=device, priority=-1)    # priorita' alta: per il lavoro vero
        self.ops = 0

    def start(self):
        if self.alive:
            return
        self.alive = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        self.alive = False
        if self.thread:
            self.thread.join(timeout=2)

    def _run(self):
        torch = self.torch
        s = torch.cuda.Stream(device=self.device, priority=0)      # priorita' normale (la piu' bassa)
        a = torch.randn(self.n, self.n, device=self.device, dtype=torch.float16)
        b = torch.randn(self.n, self.n, device=self.device, dtype=torch.float16)
        with torch.cuda.stream(s):
            while self.alive:
                for _ in range(6):                                 # alcune operazioni in coda: la GPU non resta mai vuota
                    c = a @ b
                    a = (c / (c.abs().max() + 1e-3)).clamp_(-1, 1)  # evita overflow, resta un calcolo vero
                s.synchronize()
                self.ops += 6
                time.sleep(0)

    @contextlib.contextmanager
    def priorita(self):
        """Il lavoro dentro il blocco usa il flusso a priorita' alta."""
        with self.torch.cuda.stream(self.hp):
            yield
        self.hp.synchronize()
