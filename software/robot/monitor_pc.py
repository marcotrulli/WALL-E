#!/usr/bin/env python3
"""MONITOR DEL PC - tiene d'occhio GPU, CPU, RAM, dischi ed eventi di Windows mentre usi WALL-E, per scoprire cosa
fa quel "clic" (sospetto: alimentatore che soffre i picchi di corrente della scheda video).

    python monitor_pc.py                 # monitor continuo (Ctrl+C per fermare e vedere il rapporto)
    python monitor_pc.py --una-volta     # fotografia dello stato e basta
    python monitor_pc.py --minuti 10     # si ferma da solo

PREMI  C  (o Invio) OGNI VOLTA CHE SENTI IL CLIC: il programma segna l'istante e guarda cosa faceva la scheda video
nei 2 secondi prima. Se i clic coincidono con salti di potenza della GPU (decine di watt in un attimo) la causa e'
quasi certamente l'alimentatore / i picchi della scheda. Dati: D:\\WALL-E\\dati\\monitor\\monitor-*.csv e clic-*.txt

Controlla (e avvisa): salti di potenza GPU, potenza vicina al limite, temperatura, throttling (limiti hardware di
potenza/temperatura), RAM, spazio e occupazione dei dischi, CPU al massimo, errori hardware di Windows (WHEA,
Kernel-Power, disco, driver video).
"""
import argparse
import collections
import csv
import datetime
import json
import os
import subprocess
import sys
import threading
import time

import psutil

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import cartella_dati  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

GPU_Q = "power.draw,utilization.gpu,clocks.sm,temperature.gpu,memory.used,fan.speed,clocks_event_reasons.active,pstate"
SALTO_W = 35.0            # salto di potenza in 0,1 s considerato "transitorio" (picco di corrente)
THR = {0x04: "limite di potenza (software)", 0x08: "FRENO HARDWARE (slowdown)", 0x20: "limite termico (software)",
       0x40: "LIMITE TERMICO HARDWARE", 0x80: "FRENO DI POTENZA HARDWARE (alimentazione!)"}
GRAVI = (0x08, 0x40, 0x80)
EVENTI = ("Microsoft-Windows-WHEA-Logger", "Microsoft-Windows-Kernel-Power", "disk", "Disk", "nvlddmkm", "Display",
          "volmgr", "stornvme", "Ntfs", "storahci", "Microsoft-Windows-Kernel-Processor-Power")


def cartella():
    base = cartella_dati("dati", "monitor")
    os.makedirs(base, exist_ok=True)
    return base


class Monitor:
    def __init__(self, soglia_salto=SALTO_W):
        self.salto = soglia_salto
        self.t0 = time.time()
        self.gpu = collections.deque(maxlen=600)            # ultimi 60 s a 10 Hz: (t, W, util, mhz, temp, ...)
        self.last = {}
        self.avvisi = collections.Counter()
        self.avvisi_t = {}
        self.clic = []
        self.salti = []
        self.eventi_visti = set()
        self.stop = threading.Event()
        self.tag = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.dir = cartella()
        self.csv = open(os.path.join(self.dir, f"monitor-{self.tag}.csv"), "w", newline="", encoding="utf-8")
        self.w = csv.writer(self.csv)
        self.w.writerow(["ora", "gpu_W", "gpu_util", "gpu_MHz", "gpu_C", "vram_MB", "fan_%", "throttle", "cpu_%", "ram_%"])
        self.cpu, self.ram = 0.0, 0.0
        self.limite_w = 0.0

    # ------------------------------------------------------------------ avvisi
    def avviso(self, chiave, testo, ogni=30):
        self.avvisi[chiave] += 1
        now = time.time()
        if now - self.avvisi_t.get(chiave, 0) >= ogni:
            self.avvisi_t[chiave] = now
            print(f"\n  !! {time.strftime('%H:%M:%S')}  {testo}")

    # ------------------------------------------------------------------ GPU a 10 Hz
    def gpu_loop(self):
        try:
            lim = subprocess.run(["nvidia-smi", "--query-gpu=power.limit", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True).stdout.strip()
            self.limite_w = float(lim)
        except Exception:
            self.limite_w = 0.0
        try:
            p = subprocess.Popen(["nvidia-smi", f"--query-gpu={GPU_Q}", "--format=csv,noheader,nounits", "-lms", "100"],
                                 stdout=subprocess.PIPE, text=True)
        except Exception as ex:
            print("nvidia-smi non disponibile:", ex)
            return
        prev = None
        for line in p.stdout:
            if self.stop.is_set():
                break
            f = [x.strip() for x in line.split(",")]
            try:
                w, util, mhz, temp, vram, fan = (float(f[i]) if f[i] not in ("[N/A]", "") else 0.0 for i in range(6))
                thr = int(f[6], 16) if f[6].startswith("0x") else 0
            except (ValueError, IndexError):
                continue
            t = time.time()
            self.gpu.append((t, w, util, mhz, temp))
            self.last.update(w=w, util=util, mhz=mhz, temp=temp, vram=vram, thr=thr, pstate=f[7] if len(f) > 7 else "")
            self.w.writerow([datetime.datetime.fromtimestamp(t).strftime("%H:%M:%S.%f")[:-3], w, util, mhz, temp, vram,
                             fan, f"0x{thr:x}", self.cpu, self.ram])
            if prev is not None and abs(w - prev) >= self.salto:
                self.salti.append((t, prev, w))
                self.avviso("salto", f"SALTO DI POTENZA GPU: {prev:.0f} -> {w:.0f} W in 0,1 s (picco di corrente)", 15)
            prev = w
            if self.limite_w and w >= self.limite_w * 0.97:
                self.avviso("limite", f"GPU al limite di potenza: {w:.0f} W su {self.limite_w:.0f} W", 20)
            if temp >= 82:
                self.avviso("caldo", f"GPU CALDA: {temp:.0f} C", 30)
            for bit in GRAVI:
                if thr & bit:
                    self.avviso(f"thr{bit}", f"THROTTLING: {THR[bit]}", 30)

    # ------------------------------------------------------------------ CPU / RAM / dischi (1 Hz)
    def sistema_loop(self):
        io0, t_io = psutil.disk_io_counters(perdisk=True), time.time()
        cpu_alto = 0
        while not self.stop.wait(1.0):
            self.cpu = psutil.cpu_percent()
            self.ram = psutil.virtual_memory().percent
            cpu_alto = cpu_alto + 1 if self.cpu >= 95 else 0
            if cpu_alto >= 10:
                self.avviso("cpu", f"CPU al {self.cpu:.0f}% da {cpu_alto} s", 60)
            if self.ram >= 90:
                self.avviso("ram", f"RAM al {self.ram:.0f}%", 60)
            for d in ("C:\\", "D:\\", "E:\\"):
                try:
                    u = psutil.disk_usage(d)
                except OSError:
                    continue
                self.last["disco_" + d[0]] = round(u.free / 2 ** 30)
                if u.percent >= 95:
                    self.avviso("disco" + d[0], f"Disco {d[0]}: quasi pieno ({u.percent:.0f}%, liberi {u.free / 2 ** 30:.0f} GB)", 300)
            io1, t1 = psutil.disk_io_counters(perdisk=True), time.time()
            tot = 0.0
            for k, v in io1.items():
                if k in io0:
                    tot += (v.read_bytes + v.write_bytes - io0[k].read_bytes - io0[k].write_bytes) / max(0.1, t1 - t_io)
            io0, t_io = io1, t1
            self.last["disk_MBs"] = round(tot / 2 ** 20, 1)
            # il disco E: e' un HDD meccanico (HGST 5400 giri): ogni attivita' li' puo' fare rumore. Lo guardo da solo.
            hdd = "PhysicalDrive0"
            if hdd in io1 and hdd in io0:
                b = (io1[hdd].read_bytes + io1[hdd].write_bytes - io0[hdd].read_bytes - io0[hdd].write_bytes)
                n = (io1[hdd].read_count + io1[hdd].write_count - io0[hdd].read_count - io0[hdd].write_count)
                self.last["hdd_ops"] = n
                if n >= 3:
                    self.avviso("hdd", f"L'HDD E: (meccanico) sta lavorando: {n} operazioni/s, {b / 1024:.0f} KB/s "
                                f"-> possibile rumore. Chi lo usa? (Gestione attivita' > Disco)", 20)

    # ------------------------------------------------------------------ eventi di Windows (30 s)
    def eventi_loop(self):
        ps = ("$s=(Get-Date).AddMinutes(-3); Get-WinEvent -FilterHashtable @{LogName='System';Level=1,2,3;StartTime=$s} "
              "-EA SilentlyContinue | ? { @('" + "','".join(EVENTI) + "') -contains $_.ProviderName } | "
              "% { \"$($_.RecordId)|$($_.TimeCreated.ToString('HH:mm:ss'))|$($_.ProviderName)|$($_.Id)|\" + "
              "($_.Message -split \"`n\")[0] }")
        primo = True
        while not self.stop.is_set():
            try:
                out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                                     encoding="utf-8", errors="replace", timeout=40).stdout
                for r in out.splitlines():
                    rid = r.split("|")[0]
                    if rid in self.eventi_visti:
                        continue
                    self.eventi_visti.add(rid)
                    if not primo:
                        self.avviso("evento" + rid, "EVENTO WINDOWS  " + r.split("|", 1)[1][:160], 0)
                        self.avvisi["eventi_windows"] += 1
            except Exception:
                pass
            primo = False
            self.stop.wait(30)

    # ------------------------------------------------------------------ "ho sentito il clic"
    def segna_clic(self):
        t = time.time()
        prima = [g for g in self.gpu if t - 2.5 <= g[0] <= t]
        if prima:
            ws = [g[1] for g in prima]
            salto = max(abs(ws[i + 1] - ws[i]) for i in range(len(ws) - 1)) if len(ws) > 1 else 0
            r = dict(t=t, w_min=min(ws), w_max=max(ws), salto=round(salto, 1), util_max=max(g[2] for g in prima))
        else:
            r = dict(t=t, w_min=0, w_max=0, salto=0, util_max=0)
        r["cpu"] = self.cpu
        self.clic.append(r)
        print(f"\n  >> CLIC #{len(self.clic)} alle {time.strftime('%H:%M:%S')}: GPU nei 2,5 s prima: "
              f"{r['w_min']:.0f}-{r['w_max']:.0f} W, salto max {r['salto']:.0f} W, utilizzo max {r['util_max']:.0f}%, CPU {self.cpu:.0f}%")

    def tasti(self):
        try:
            import msvcrt
            while not self.stop.is_set():
                if msvcrt.kbhit():
                    ch = msvcrt.getwch()
                    if ch.lower() in ("c", "\r", " "):
                        self.segna_clic()
                    elif ch == "\x03":
                        self.stop.set()
                time.sleep(0.05)
        except ImportError:
            for _ in sys.stdin:
                self.segna_clic()

    # ------------------------------------------------------------------ stato e rapporto
    def riga(self):
        L = self.last
        thr = ",".join(THR[b].split(" (")[0] for b in THR if L.get("thr", 0) & b) or "-"
        return (f"\r{time.strftime('%H:%M:%S')} GPU {L.get('w', 0):5.1f} W {L.get('util', 0):3.0f}% {L.get('mhz', 0):4.0f} MHz "
                f"{L.get('temp', 0):2.0f}C VRAM {L.get('vram', 0) / 1024:4.1f} GB | CPU {self.cpu:3.0f}% RAM {self.ram:3.0f}% "
                f"disco {L.get('disk_MBs', 0):5.1f} MB/s HDD {L.get('hdd_ops', 0)} op/s | salti {len(self.salti)} clic {len(self.clic)} thr {thr}   ")

    def rapporto(self):
        dur = time.time() - self.t0
        ws = [g[1] for g in self.gpu]
        out = [f"\n\n===== RAPPORTO ({dur / 60:.1f} min) =====",
               f"GPU: potenza max {max(ws, default=0):.0f} W su limite {self.limite_w:.0f} W | salti >= {self.salto:.0f} W in 0,1 s: "
               f"{len(self.salti)} ({len(self.salti) / max(1, dur / 60):.1f}/min)"]
        for k, v in self.avvisi.items():
            if not k.startswith("evento"):
                out.append(f"  avvisi '{k}': {v}")
        if self.clic:
            con = sum(1 for c in self.clic if c["salto"] >= self.salto)
            out.append(f"CLIC segnati: {len(self.clic)}; con un salto di potenza GPU subito prima: {con}")
            for i, c in enumerate(self.clic, 1):
                out.append(f"  #{i} {time.strftime('%H:%M:%S', time.localtime(c['t']))}: GPU {c['w_min']:.0f}-{c['w_max']:.0f} W, "
                           f"salto {c['salto']:.0f} W, util {c['util_max']:.0f}%")
            if con >= max(2, len(self.clic) * 0.6):
                out.append("=> I CLIC COINCIDONO CON I PICCHI DELLA GPU: il rumore e' quasi certamente l'alimentatore (o la "
                           "scheda) che soffre i transitori. Rimedi: limite di potenza GPU piu' basso (MSI Afterburner, es. 70-80%), "
                           "Gemma con meno carico, o un alimentatore migliore / con piu' margine.")
            elif con == 0:
                out.append("=> I clic NON coincidono con salti della GPU: guarda dischi (rumore meccanico?), ventole, o lamenti di bobine.")
        elif self.salti:
            out.append("Premi C quando senti il clic per confrontarlo con questi salti.")
        if self.avvisi.get("eventi_windows"):
            out.append(f"Eventi hardware di Windows durante la prova: {self.avvisi['eventi_windows']} (vedi sopra)")
        txt = "\n".join(out)
        print(txt)
        with open(os.path.join(self.dir, f"clic-{self.tag}.txt"), "w", encoding="utf-8") as f:
            f.write(txt + "\n")
            f.write(json.dumps({"clic": self.clic, "salti": self.salti[-200:]}, default=float, ensure_ascii=False))
        self.csv.close()
        print(f"\nDati in {self.dir}")


def una_volta():
    print("== Stato del PC ==")
    print(subprocess.run(["nvidia-smi", "--query-gpu=name,power.draw,power.limit,temperature.gpu,clocks.sm,utilization.gpu,memory.used,"
                          "memory.total,clocks_event_reasons.active,pstate", "--format=csv"], capture_output=True, text=True).stdout)
    print(f"CPU {psutil.cpu_percent(interval=1):.0f}%  RAM {psutil.virtual_memory().percent:.0f}% "
          f"({psutil.virtual_memory().available / 2 ** 30:.1f} GB liberi)")
    for d in ("C:\\", "D:\\", "E:\\"):
        try:
            u = psutil.disk_usage(d)
            print(f"Disco {d[0]}: {u.percent:.0f}% pieno, liberi {u.free / 2 ** 30:.0f} GB")
        except OSError:
            pass
    ps = ("Get-PhysicalDisk | select FriendlyName,MediaType,HealthStatus,OperationalStatus | ft -auto; "
          "Get-WinEvent -FilterHashtable @{LogName='System';Level=1,2;StartTime=(Get-Date).AddDays(-7)} -EA SilentlyContinue | "
          "? { @('" + "','".join(EVENTI) + "') -contains $_.ProviderName } | select -first 8 TimeCreated,ProviderName,Id | ft -auto")
    print(subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, encoding="utf-8",
                         errors="replace").stdout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--una-volta", action="store_true")
    ap.add_argument("--minuti", type=float, default=0)
    ap.add_argument("--salto", type=float, default=SALTO_W, help="watt in 0,1 s da segnalare come picco")
    a = ap.parse_args()
    if a.una_volta:
        return una_volta()
    m = Monitor(a.salto)
    print("Monitor WALL-E avviato. Usa il programma come sempre e premi  C  (o Invio) ogni volta che senti il CLIC. Ctrl+C per il rapporto.")
    for fn in (m.gpu_loop, m.sistema_loop, m.eventi_loop, m.tasti):
        threading.Thread(target=fn, daemon=True).start()
    try:
        while not m.stop.is_set():
            time.sleep(1.0)
            sys.stdout.write(m.riga())
            sys.stdout.flush()
            if a.minuti and time.time() - m.t0 > a.minuti * 60:
                break
    except KeyboardInterrupt:
        pass
    m.stop.set()
    m.rapporto()


if __name__ == "__main__":
    main()
