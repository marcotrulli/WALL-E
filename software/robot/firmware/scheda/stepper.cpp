#include "stepper.h"
#include <avr/interrupt.h>
#include <util/atomic.h>

namespace {

struct Canale {
  volatile uint8_t* portaStep;  uint8_t maskStep;
  volatile uint8_t* portaDir;   uint8_t maskDir;
  volatile uint8_t* portaEn;    uint8_t maskEn;
  volatile uint16_t hz;         // 0 = fermo
  volatile uint16_t fase;       // accumulatore: +hz a ogni tick, a TICK_HZ un passo
  volatile int32_t  pos;        // passi contati
  volatile int32_t  limite;     // passi ancora da fare; <0 = nessun limite; 0 = fermati
  volatile int8_t   verso;      // +1 avanti, -1 indietro
  bool              acceso;
};

Canale ch[N_MOTORI];
volatile uint8_t impulsiAlti = 0;       // bit per motore: pin STEP alto, da abbassare al tick dopo

inline void scrivi(volatile uint8_t* porta, uint8_t mask, bool alto) {
  if (alto) *porta |= mask; else *porta &= (uint8_t)~mask;
}

}  // namespace

// Ogni TICK_HZ: 1) chiude gli impulsi del tick precedente  2) per ogni motore somma la fase e, se serve, fa un passo.
ISR(TIMER1_COMPA_vect) {
  uint8_t alti = impulsiAlti;
  for (uint8_t i = 0; i < N_MOTORI; ++i)
    if (alti & (1 << i)) *ch[i].portaStep &= (uint8_t)~ch[i].maskStep;
  alti = 0;
  for (uint8_t i = 0; i < N_MOTORI; ++i) {
    Canale& c = ch[i];
    const uint16_t hz = c.hz;
    if (!hz) continue;
    if (c.limite == 0) { c.hz = 0; continue; }          // limite raggiunto (o mai impostato): non si parte
    uint16_t f = c.fase + hz;
    if (f >= TICK_HZ) {
      f -= TICK_HZ;
      *c.portaStep |= c.maskStep;
      alti |= (1 << i);
      c.pos += c.verso;
      if (c.limite > 0 && --c.limite == 0) c.hz = 0;     // ultimo passo: fermo
    }
    c.fase = f;
  }
  impulsiAlti = alti;
}

namespace Stepper {

void inizia() {
  for (uint8_t i = 0; i < N_MOTORI; ++i) {
    const DefMotore& d = MOTORI[i];
    Canale& c = ch[i];
    c.portaStep = portOutputRegister(digitalPinToPort(d.pinStep)); c.maskStep = digitalPinToBitMask(d.pinStep);
    c.portaDir  = portOutputRegister(digitalPinToPort(d.pinDir));  c.maskDir  = digitalPinToBitMask(d.pinDir);
    c.portaEn   = portOutputRegister(digitalPinToPort(d.pinEn));   c.maskEn   = digitalPinToBitMask(d.pinEn);
    c.hz = 0; c.fase = 0; c.pos = 0; c.limite = 0; c.verso = 1; c.acceso = false;
    digitalWrite(d.pinEn, HIGH);   pinMode(d.pinEn, OUTPUT);       // prima il livello, poi uscita: driver spento
    digitalWrite(d.pinStep, LOW);  pinMode(d.pinStep, OUTPUT);
    digitalWrite(d.pinDir, LOW);   pinMode(d.pinDir, OUTPUT);
    if (d.pinFinecorsa >= 0) pinMode(d.pinFinecorsa, INPUT_PULLUP);
    direzione(i, true);
  }
  // Timer1 in CTC, prescaler 8: un interrupt ogni 1/TICK_HZ secondi
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
    TCCR1A = 0;
    TCNT1 = 0;
    OCR1A = (uint16_t)(F_CPU / 8UL / TICK_HZ - 1);
    TIFR1 = _BV(OCF1A);
    TIMSK1 = _BV(OCIE1A);
    TCCR1B = _BV(WGM12) | _BV(CS11);
  }
}

void abilita(uint8_t m, bool acceso) {
  Canale& c = ch[m];
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {                // lo stesso registro di porta contiene anche pin STEP toccati dall'interrupt:
    scrivi(c.portaEn, c.maskEn, !acceso);            // lettura-modifica-scrittura senza interrupt, o si perde un fronte di STEP
    c.acceso = acceso;
  }
}

bool abilitato(uint8_t m) { return ch[m].acceso; }

void spegniTutti() {
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
    for (uint8_t i = 0; i < N_MOTORI; ++i) {
      ch[i].hz = 0;
      ch[i].limite = 0;
      scrivi(ch[i].portaStep, ch[i].maskStep, false);
      scrivi(ch[i].portaEn, ch[i].maskEn, true);
      ch[i].acceso = false;
    }
    impulsiAlti = 0;
  }
}

void imposta(uint8_t m, uint16_t hz) {
  if (hz > STEP_HZ_MAX) hz = STEP_HZ_MAX;
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { ch[m].hz = hz; }
}

uint16_t frequenza(uint8_t m) {
  uint16_t v;
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { v = ch[m].hz; }
  return v;
}

void direzione(uint8_t m, bool avanti) {
  Canale& c = ch[m];
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
    c.verso = avanti ? 1 : -1;
    scrivi(c.portaDir, c.maskDir, avanti != MOTORI[m].invertiDir);
  }
}

void passiAlLimite(uint8_t m, int32_t passi) {
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { ch[m].limite = passi; }
}

void fermaSubito(uint8_t m) {
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { ch[m].hz = 0; ch[m].limite = 0; }   // limite 0: non riparte finche' non e' impostato un nuovo limite
}

int32_t posizione(uint8_t m) {
  int32_t v;
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { v = ch[m].pos; }
  return v;
}

void impostaPosizione(uint8_t m, int32_t passi) {
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { ch[m].pos = passi; }
}

int32_t bersaglioMenoPosizione(uint8_t m, int32_t bersaglio) {
  return bersaglio - posizione(m);
}

void limiteVersoBersaglio(uint8_t m, int32_t bersaglio) {
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
    const int32_t d = bersaglio - ch[m].pos;
    ch[m].limite = d < 0 ? -d : d;
  }
}

bool finecorsaPremuto(uint8_t m) {
  const int8_t pin = MOTORI[m].pinFinecorsa;
  if (pin < 0) return false;
  return (digitalRead(pin) == LOW) == FINECORSA_ATTIVO_BASSO;
}

}  // namespace Stepper
