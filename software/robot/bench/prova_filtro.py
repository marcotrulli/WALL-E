"""Prova del filtro anti-sfarfallio di pc/percezione.py (senza GPU): python bench/prova_filtro.py"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pc.percezione import Percezione  # noqa: E402

ko = 0


def verifica(nome, cond):
    global ko
    ko += not cond
    print(("OK  " if cond else "ERR ") + nome)


def nuovo():
    p = object.__new__(Percezione)
    p._hist = []
    return p


def ob(c, conf, x=0.4):
    return {"classe": c, "conf": conf, "box": [x, 0.4, x + 0.2, 0.7]}


p = nuovo()
verifica("falso riquadro debole di un fotogramma: scartato", p._stabilizza([ob("cup", 0.4)]) == [])
verifica("persona 0.6 al primo fotogramma: tenuta subito", len(p._stabilizza([ob("person", 0.6)])) == 1)
verifica("persona 0.4 al primo fotogramma: scartata", p._stabilizza([ob("person", 0.4)]) == [])
p = nuovo()
verifica("oggetto sicuro (0.8): tenuto subito", len(p._stabilizza([ob("bottle", 0.8)])) == 1)
p = nuovo()
r = [len(p._stabilizza([ob("cup", 0.4)])) for _ in range(4)]
verifica(f"cup 0.4 costante: tenuta dal 3o fotogramma {r}", r == [0, 0, 1, 1])
p = nuovo()
p._stabilizza([ob("cup", 0.4)])
verifica("stessa classe in un altro posto non conta", p._stabilizza([ob("cup", 0.4, x=0.0)]) == [])
p = nuovo()
for _ in range(3):
    p._stabilizza([ob("cup", 0.4)])
verifica("classe diversa nello stesso posto non conta", p._stabilizza([ob("vase", 0.4)]) == [])
p = nuovo()
for i in range(10):
    p._stabilizza([ob("cup", 0.4) if i % 3 == 0 else ob("bottle", 0.9)])
verifica("storia limitata a 4 fotogrammi", len(p._hist) == 4)
print("TUTTO OK" if not ko else f"{ko} ERRORI")
sys.exit(1 if ko else 0)
