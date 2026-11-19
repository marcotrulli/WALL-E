#include "movimento.h"
#include <math.h>
#include <string.h>
#include "protocollo.h"
#include "stepper.h"

namespace Movimento {
namespace {

enum Modo : uint8_t { FERMO, CONTINUO, POSIZIONE, HOME_CERCA, HOME_DISTACCO };

struct Stato {
  Modo     modo = FERMO;
  bool     avantiAtt = true;     // direzione ora impostata sul driver
  bool     avantiMeta = true;    // direzione voluta
  float    hzAtt = 0;            // frequenza attuale (rampa)
  float    hzMeta = 0;           // frequenza voluta
  float    accel = 0;            // passi/s per secondo
  uint32_t scade = 0;            // cingoli: istante in cui un RUN non rinnovato smette
  uint8_t  riferito = 0;         // cingoli: ultimo stato mandato al Pi (0 FERMO, 1 AVANTI, 2 INDIETRO)
  bool     azzerato = false;     // assi: HOME fatto
  int32_t  bersaglio = 0;        // assi: passi
  float    hzCrociera = 0;       // assi: velocita' massima del movimento in corso
  int32_t  q = 0;                // assi: comando da confermare con EVT:ARRIVATO
};

Stato st[N_MOTORI];
uint32_t ultimoCiclo = 0;

struct Curva {
  bool     attiva = false;
  bool     frenata = false;      // il tempo e' finito, si aspetta che i cingoli si fermino
  int32_t  q = 0;
  uint32_t fine = 0;
} curva;

// ------------------------------------------------------------------ utilita'
int32_t mmInPassi(float mm) { return (int32_t)lroundf(mm * PASSI_PER_MM); }
float passiInMm(int32_t p) { return (float)p / PASSI_PER_MM; }
int32_t percento(int32_t v, int32_t lo) { return v < lo ? lo : (v > 100 ? 100 : v); }

void statoCingolo(uint8_t m, uint8_t nuovo) {
  if (st[m].riferito == nuovo) return;
  st[m].riferito = nuovo;
  Proto::Riga r;
  r.c("ID", MOTORI[m].id).c("STATUS", nuovo == 0 ? "FERMO" : (nuovo == 1 ? "AVANTI" : "INDIETRO"));
  r.invia();
}

void statoAsse(uint8_t m, const char* stato) {
  Proto::Riga r;
  r.c("ID", MOTORI[m].id).c("POS", (int32_t)lroundf(passiInMm(Stepper::posizione(m)))).c("STATUS", stato);
  r.invia();
}

void eventoArrivato(uint8_t m) {
  Proto::Riga r;
  r.c("EVT", "ARRIVATO").c("Q", st[m].q).c("ID", MOTORI[m].id);
  r.invia();
}

void ferma(uint8_t m) {                      // a motore gia' fermo
  st[m].modo = FERMO;
  st[m].hzAtt = st[m].hzMeta = 0;
}

// ------------------------------------------------------------------ rampa (un motore)
void rampa(uint8_t m, float dt) {
  Stato& s = st[m];
  // direzione: si inverte solo da fermi; se e' voluta quella opposta si frena prima
  if (s.avantiMeta != s.avantiAtt && s.hzAtt == 0 && Stepper::frequenza(m) == 0) {
    Stepper::direzione(m, s.avantiMeta);
    s.avantiAtt = s.avantiMeta;
    if (MOTORI[m].tipo == T_ASSE) Stepper::passiAlLimite(m, 0);   // niente passi col limite vecchio finche' il pianificatore non ne imposta uno nuovo
  }
  float meta = (s.avantiMeta != s.avantiAtt) ? 0 : s.hzMeta;
  if (meta > 0 && meta < STEP_HZ_PARTENZA) meta = STEP_HZ_PARTENZA;
  if (meta > STEP_HZ_MAX) meta = STEP_HZ_MAX;
  const float passo = s.accel * dt;
  if (s.hzAtt < meta) {
    s.hzAtt += passo;
    if (s.hzAtt < STEP_HZ_PARTENZA) s.hzAtt = STEP_HZ_PARTENZA;
    if (s.hzAtt > meta) s.hzAtt = meta;
  } else if (s.hzAtt > meta) {
    s.hzAtt -= passo;
    if (s.hzAtt < meta) s.hzAtt = meta;
    if (meta == 0 && s.hzAtt < STEP_HZ_PARTENZA) s.hzAtt = 0;
  }
  if (s.hzAtt > 0 && !Stepper::abilitato(m)) Stepper::abilita(m, true);
  Stepper::imposta(m, (uint16_t)s.hzAtt);
}

// ------------------------------------------------------------------ pianificazione (cosa vogliono i modi)
void pianificaCingolo(uint8_t m, uint32_t adesso) {
  Stato& s = st[m];
  if (s.modo != CONTINUO) return;
  if (!curva.attiva && (int32_t)(adesso - s.scade) >= 0) s.hzMeta = 0;   // RUN non rinnovato (la curva ha il suo tempo)
  if (s.hzMeta == 0 && s.hzAtt == 0) { ferma(m); statoCingolo(m, 0); }
}

void pianificaAsse(uint8_t m, uint32_t adesso) {
  Stato& s = st[m];
  (void)adesso;
  if (s.modo == FERMO || s.modo == CONTINUO) return;

  if (s.modo == HOME_CERCA) {
    if (Stepper::finecorsaPremuto(m)) {                  // toccato: qui c'e' il finecorsa
      Stepper::fermaSubito(m);
      s.hzAtt = 0;
      Stepper::impostaPosizione(m, 0);
      s.bersaglio = mmInPassi(HOME_DISTACCO_MM);
      s.hzCrociera = HOME_VEL_MM_S * PASSI_PER_MM;
      s.avantiMeta = true;
      s.modo = HOME_DISTACCO;
      return;
    }
    if (Stepper::frequenza(m) == 0 && s.hzAtt > 0) {     // corsa massima finita senza trovarlo
      s.hzAtt = 0; ferma(m); s.azzerato = false;
      Proto::Riga r; r.c("EVT", "HOME_FALLITO").c("Q", s.q).c("ID", MOTORI[m].id); r.invia();
      statoAsse(m, "NON_AZZERATO");
    }
    return;
  }

  // POSIZIONE e HOME_DISTACCO: trapezio verso s.bersaglio
  if (s.hzAtt > 0 && Stepper::frequenza(m) == 0) s.hzAtt = 0;      // l'interrupt si e' fermato da solo sull'ultimo passo
  const int32_t delta = Stepper::bersaglioMenoPosizione(m, s.bersaglio);
  if (delta == 0 && Stepper::frequenza(m) == 0) {
    const bool eraDistacco = (s.modo == HOME_DISTACCO);
    s.hzAtt = 0; s.hzMeta = 0;
    s.modo = FERMO;
    if (eraDistacco) {
      // fine del distacco dopo HOME: QUI c'e' lo zero
      Stepper::impostaPosizione(m, 0);
      s.bersaglio = 0;
      s.azzerato = true;
      statoAsse(m, "AZZERATO");
    } else {
      statoAsse(m, "ARRIVATO");
    }
    eventoArrivato(m);
    return;
  }
  const bool avanti = delta > 0;
  const int32_t resto = delta < 0 ? -delta : delta;
  if (s.hzAtt > 0 && avanti != s.avantiAtt) {            // il bersaglio e' dietro: frena e poi inverte
    s.hzMeta = 0;
    Stepper::passiAlLimite(m, -1);                       // il limite vecchio (verso il bersaglio di prima) fermerebbe l'interrupt SENZA rampa
    return;
  }
  s.avantiMeta = avanti;
  float freno = sqrtf(2.0f * s.accel * (float)resto);    // massima velocita' da cui si riesce ancora a fermarsi in 'resto' passi
  float meta = freno < s.hzCrociera ? freno : s.hzCrociera;
  s.hzMeta = meta < STEP_HZ_PARTENZA ? STEP_HZ_PARTENZA : meta;
  if (avanti == s.avantiAtt) Stepper::limiteVersoBersaglio(m, s.bersaglio);   // l'interrupt si ferma esattamente sul bersaglio
}

void controllaCurva(uint32_t adesso) {
  if (!curva.attiva) return;
  if (!curva.frenata) {
    if ((int32_t)(adesso - curva.fine) < 0) return;
    for (uint8_t m = 0; m < N_MOTORI; ++m) if (MOTORI[m].tipo == T_CINGOLO) st[m].hzMeta = 0;
    curva.frenata = true;
    return;
  }
  for (uint8_t m = 0; m < N_MOTORI; ++m)
    if (MOTORI[m].tipo == T_CINGOLO && (st[m].hzAtt > 0 || Stepper::frequenza(m) > 0)) return;
  curva.attiva = false;
  Proto::Riga r; r.c("EVT", "FINITO").c("Q", curva.q); r.invia();
}

void annullaCurva(uint32_t adesso) {                    // un RUN o un STOP interrompe la curva (senza FINITO)
  if (!curva.attiva) return;
  curva.attiva = false;
  for (uint8_t m = 0; m < N_MOTORI; ++m)
    if (MOTORI[m].tipo == T_CINGOLO) st[m].scade = adesso;       // l'altro cingolo si ferma con la rampa
}

}  // namespace

// ------------------------------------------------------------------ API
void inizia() {
  for (uint8_t m = 0; m < N_MOTORI; ++m) {
    st[m] = Stato();
    st[m].accel = (MOTORI[m].tipo == T_CINGOLO) ? (float)CINGOLO_ACCEL_HZ_S : ASSE_ACCEL_MM_S2 * PASSI_PER_MM;
  }
  ultimoCiclo = millis();
}

int8_t trova(const char* id, Tipo tipo) {
  if (!id) return -1;
  for (uint8_t m = 0; m < N_MOTORI; ++m)
    if (MOTORI[m].tipo == tipo && !strcmp(MOTORI[m].id, id)) return (int8_t)m;
  return -1;
}

void ciclo(uint32_t adesso) {
  if (adesso - ultimoCiclo < CICLO_MOTORI_MS) return;
  const float dt = (adesso - ultimoCiclo) / 1000.0f;
  ultimoCiclo = adesso;
  for (uint8_t m = 0; m < N_MOTORI; ++m) {
    if (MOTORI[m].tipo == T_CINGOLO) pianificaCingolo(m, adesso);
    else pianificaAsse(m, adesso);
    rampa(m, dt);
  }
  controllaCurva(adesso);
}

bool inMovimento() {
  for (uint8_t m = 0; m < N_MOTORI; ++m) if (st[m].hzAtt > 0 || Stepper::frequenza(m) > 0) return true;
  return false;
}

const char* home(uint8_t m, int32_t q, uint32_t adesso) {
  (void)adesso;
  if (MOTORI[m].pinFinecorsa < 0) return "NO_FINECORSA";
  Stato& s = st[m];
  s.q = q;
  s.azzerato = false;
  s.modo = HOME_CERCA;
  s.avantiMeta = false;                                  // verso il finecorsa (posizione 0)
  s.hzCrociera = HOME_VEL_MM_S * PASSI_PER_MM;
  s.hzMeta = s.hzCrociera;
  Stepper::passiAlLimite(m, mmInPassi(HOME_CORSA_MAX_MM));
  statoAsse(m, "AZZERAMENTO");
  return nullptr;
}

const char* muovi(uint8_t m, int32_t q, float posMm, int32_t velPercento) {
  Stato& s = st[m];
  if (!s.azzerato) return "NON_AZZERATO";
  float tgt = posMm;
  if (tgt < ASSE_CORSA_MIN_MM) tgt = ASSE_CORSA_MIN_MM;
  if (tgt > ASSE_CORSA_MAX_MM) tgt = ASSE_CORSA_MAX_MM;
  if (tgt != posMm) {
    Proto::Riga r;
    r.c("EVT", "LIMITE").c("ID", MOTORI[m].id).c("RICH", (int32_t)lroundf(posMm)).c("APPL", (int32_t)lroundf(tgt));
    r.invia();
  }
  s.q = q;
  s.bersaglio = mmInPassi(tgt);
  s.hzCrociera = percento(velPercento, 1) / 100.0f * ASSE_VEL_MAX_MM_S * PASSI_PER_MM;
  s.modo = POSIZIONE;
  statoAsse(m, "MOVIMENTO");
  return nullptr;
}

const char* corri(uint8_t m, bool avanti, int32_t velPercento, uint32_t adesso) {
  annullaCurva(adesso);
  Stato& s = st[m];
  Stepper::passiAlLimite(m, -1);
  s.modo = CONTINUO;
  s.avantiMeta = avanti;
  s.hzMeta = percento(velPercento, 0) / 100.0f * CINGOLO_HZ_MAX;
  s.scade = adesso + RUN_SCADENZA_MS;
  if (s.hzMeta > 0) statoCingolo(m, avanti ? 1 : 2);
  return nullptr;
}

const char* gira(bool destra, float gradi, int32_t velPercento, int32_t q, uint32_t adesso) {
  const int32_t vel = percento(velPercento, 1);
  if (gradi > 720.0f) gradi = 720.0f;                    // come il Pi (max 720): un valore enorme darebbe un tempo fuori range (comportamento indefinito)
  float durataS = gradi / (GRADI_AL_SECONDO_A_VEL_100 * vel / 100.0f);
  if (durataS > 600.0f) durataS = 600.0f;
  curva.attiva = true; curva.frenata = false; curva.q = q;
  curva.fine = adesso + (uint32_t)(durataS * 1000.0f);
  for (uint8_t m = 0; m < N_MOTORI; ++m) {
    if (MOTORI[m].tipo != T_CINGOLO) continue;
    const bool sinistro = (m == CINGOLO_SX);
    const bool avanti = destra ? sinistro : !sinistro;   // DX: sinistro avanti e destro indietro
    Stato& s = st[m];
    Stepper::passiAlLimite(m, -1);
    s.modo = CONTINUO;
    s.avantiMeta = avanti;
    s.hzMeta = vel / 100.0f * CINGOLO_HZ_MAX;
    s.scade = curva.fine;
    statoCingolo(m, avanti ? 1 : 2);
  }
  return nullptr;
}

void stop(const char* motivo) {
  (void)motivo;
  Stepper::spegniTutti();                                // EN alto: niente corrente ai motori (come da protocollo)
  curva.attiva = false;
  for (uint8_t m = 0; m < N_MOTORI; ++m) {
    const bool giravaAsse = (MOTORI[m].tipo == T_ASSE) && st[m].modo != FERMO;
    const Modo prima = st[m].modo;
    ferma(m);
    if (MOTORI[m].tipo == T_CINGOLO) {
      statoCingolo(m, 0);
    } else if (giravaAsse) {
      if (prima == HOME_CERCA || prima == HOME_DISTACCO) st[m].azzerato = false;
      statoAsse(m, st[m].azzerato ? "FERMO" : "NON_AZZERATO");
    }
  }
}

}  // namespace Movimento
