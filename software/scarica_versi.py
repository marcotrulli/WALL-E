#!/usr/bin/env python3
"""Scarica i versi di WALL-E da 101soundboards (uno alla volta, con pausa).
Uso: python scarica_versi.py [--list] [--board 44186] [--out ..\\wall-e_versi]
"""
import argparse
import os
import re
import time
import urllib.request

UA = {"User-Agent": "Mozilla/5.0"}
HERE = os.path.dirname(os.path.abspath(__file__))


def get(url, binary=False):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        d = r.read()
    return d if binary else d.decode("utf-8", "ignore")


def clips(board):
    """Legge il JSON incorporato nella pagina del board (100 clip per pagina)."""
    import json
    found, seen = [], set()
    base = urllib.request.urlopen(urllib.request.Request(
        f"https://www.101soundboards.com/boards/{board}", headers=UA), timeout=30).geturl()
    for page in range(1, 12):
        t = get(base + (f"?page={page}" if page > 1 else ""))
        i = t.find('"sounds":[{"id"')
        if i < 0:
            break
        arr, _ = json.JSONDecoder().raw_decode(t[i + 9:])
        new = 0
        for s in arr:
            if s["id"] not in seen:
                seen.add(s["id"])
                slug = re.sub(r"[^a-z0-9]+", "-", s["sound_transcript"].lower()).strip("-") or s["id"]
                found.append((s["id"], slug, s["download_url"], int(s.get("sound_duration") or 0)))
                new += 1
        if not new or '"has_more":false' in t[:i]:
            break
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", default="44186")
    ap.add_argument("--out", default=os.path.join(HERE, "..", "wall-e_versi"))
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--pause", type=float, default=1.0)
    a = ap.parse_args()
    cl = clips(a.board)
    print(f"{len(cl)} clip nel board {a.board}")
    if a.list:
        for sid, slug, _, ms in cl:
            print(f"  {slug}  ({ms / 1000:.1f}s)")
        return
    os.makedirs(a.out, exist_ok=True)
    tot = 0
    for i, (sid, slug, url, ms) in enumerate(cl, 1):
        path = os.path.join(a.out, f"{slug[:60]}_{sid}.mp3")
        if os.path.exists(path):
            continue
        try:
            d = get(url, True)
        except Exception as ex:
            print(f"[{i}/{len(cl)}] ERRORE {slug}: {ex}")
            continue
        open(path, "wb").write(d)
        tot += len(d)
        print(f"[{i}/{len(cl)}] {slug}  {len(d) // 1024} KB")
        time.sleep(a.pause)
    print(f"Fatto: {tot / 1e6:.1f} MB in {os.path.abspath(a.out)}")


if __name__ == "__main__":
    main()
