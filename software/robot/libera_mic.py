#!/usr/bin/env python3
"""Chiude le copie dimenticate di WALL-E che tengono occupato il microfono Kinect
(assistente.py, walle_display.py, assistente_robot.py, test_microfono.py). Non tocca l'app di controllo.
Funziona su Windows (PowerShell + taskkill) e su Linux (/proc + SIGTERM)."""
import os
import signal
import subprocess

NOMI = ("assistente.py", "walle_display.py", "assistente_robot.py", "test_microfono.py", "prova_robot.py")


def _processi():
    """[(pid, riga di comando)] dei processi python."""
    if os.name == "nt":
        ps = ("Get-CimInstance Win32_Process -Filter \"name like 'python%'\" | "
              "ForEach-Object { \"$($_.ProcessId)|$($_.CommandLine)\" }")
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                             text=True, encoding="utf-8", errors="replace").stdout
        res = []
        for r in out.splitlines():
            pid, _, cmd = r.partition("|")
            if pid.strip().isdigit():
                res.append((int(pid), cmd))
        return res
    res = []
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/cmdline", "rb") as f:
                    cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace")
            except OSError:
                continue
            if "python" in cmd:
                res.append((int(d), cmd))
    return res


def libera(log=print):
    me = os.getpid()
    chiusi = []
    for pid, cmd in _processi():
        if pid != me and any(n in cmd for n in NOMI):
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
            else:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    continue
            chiusi.append(f"{pid} ({cmd.strip()[:60]})")
    if chiusi:
        log("Microfono liberato, chiuse copie vecchie: " + "; ".join(chiusi))
    return len(chiusi)


if __name__ == "__main__":
    libera()
