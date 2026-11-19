// =============================================================================
//  WALL-E - firmware scheda stampante 3D (Geeetech GT2560 Rev A/A+, ATmega2560)
//  config.h: TUTTO quello che si puo' voler cambiare sta qui. Il resto del codice non ha numeri "magici".
//
//  Legenda delle note:
//    [VERIFICATO]  provato sull'hardware (sketch GT2560_Velocita_Motore, 27/10/2026) o preso da Marlin pins_GT2560_REV_A.h
//    [DA VERIFICARE] pin/valori coerenti con Marlin ma non ancora provati sul robot
//    [DA CALIBRARE]  valore provvisorio: dipende dalla meccanica (passi/mm, velocita') e va misurato sul robot vero
// =============================================================================
#pragma once
#include <Arduino.h>

#define FW_NOME     "WALLE-SCHEDA"
#define FW_VERSIONE "0.1.0"

// ---------------------------------------------------------------- seriale (USB -> Raspberry)
const uint32_t BAUD = 115200;                    // lo stesso di config/robot.json (url_vero della scheda)

// ---------------------------------------------------------------- generatore di impulsi
// Un solo timer (Timer1) a TICK_HZ fa un "tick"; ogni motore ha un accumulatore di fase: a ogni tick somma la sua
// frequenza e quando supera TICK_HZ emette UN passo. Cosi' i 4 motori girano insieme con un solo interrupt.
const uint16_t TICK_HZ          = 10000;
const uint16_t STEP_HZ_MAX      = TICK_HZ / 2;   // oltre non si va: l'impulso dura un tick, poi serve almeno un tick basso
const uint16_t STEP_HZ_PARTENZA = 100;           // sotto questa frequenza non si parte (come lo sketch di prova)

// ---------------------------------------------------------------- motori
// Ordine = indice negli array. Gli ID devono coincidere con config/robot.json (e con il simulatore sim/scheda_sim.py).
enum Motore : uint8_t { CINGOLO_SX, CINGOLO_DX, BRACCIO_SX, BRACCIO_DX, N_MOTORI };
enum Tipo   : uint8_t { T_CINGOLO, T_ASSE };

struct DefMotore {
  const char* id;          // nome nel protocollo
  Tipo        tipo;
  uint8_t     pinStep, pinDir, pinEn;   // pinEn: attivo BASSO (A4988)
  int8_t      pinFinecorsa;             // solo assi dei bracci; -1 = nessuno (allora HOME risponde ERR:NO_FINECORSA)
  bool        invertiDir;               // true se "avanti" fa girare il motore al contrario (dipende dal cablaggio)
};

// Driver della GT2560 Rev A [VERIFICATO: pin da Marlin; il solo E1 e' stato provato col motore]
//   X : STEP 25  DIR 23  EN 27   finecorsa X_MIN 22
//   Y : STEP 31  DIR 33  EN 29   finecorsa Y_MIN 26
//   Z : STEP 37  DIR 39  EN 35   finecorsa Z_MIN 30
//   E0: STEP 43  DIR 45  EN 41
//   E1: STEP 49  DIR 47  EN 48   <- la "porta A" dello sketch di prova
//
// ASSEGNAZIONE motore -> driver. Provata il 19/11 con prova_motori: E1, E0, Y e Z girano; X NON gira ed e' inutilizzata.
// [DA VERIFICARE] quale lato e' quale (sinistro/destro) e il verso di rotazione: va visto sul robot montato (invertiDir).
const DefMotore MOTORI[N_MOTORI] = {
  // id                         tipo        step dir  en  finecorsa  invertiDir
  { "cingolo_sinistro",         T_CINGOLO,   49,  47,  48,   -1,     false },   // porta E1 (A)   [motore provato]
  { "cingolo_destro",           T_CINGOLO,   43,  45,  41,   -1,     false },   // porta E0       [motore provato]
  { "braccio_stepper_sinistro", T_ASSE,      31,  33,  29,   26,     false },   // porta Y [motore provato]; finecorsa Y_MIN (pin 26) [da collegare/verificare]
  { "braccio_stepper_destro",   T_ASSE,      37,  39,  35,   30,     false },   // porta Z [motore provato]; finecorsa Z_MIN (pin 30) [da collegare/verificare]
};

// Altre uscite della scheda da tenere SEMPRE basse [VERIFICATO: stesse liste dello sketch di prova]
const uint8_t PIN_USCITE_SPENTE[]   = { 2, 3, 4, 7 };                 // riscaldatori 0/1/letto e ventola
const uint8_t PIN_ENABLE_TUTTI[]    = { 27, 29, 35, 41, 48 };         // enable di tutti i driver (alto = spento)
const uint8_t PIN_STEP_DIR_INUTILI[] = { 25, 23 };                    // driver X non usato (nessun motore): step/dir fermi bassi

const bool FINECORSA_ATTIVO_BASSO = true;        // contatto NC/NO verso GND con pull-up interno [DA VERIFICARE]

// ---------------------------------------------------------------- cingoli
const uint16_t CINGOLO_HZ_MAX           = 2000;  // passi/s a VEL:100 [DA CALIBRARE: dipende da microstep, carico, alimentazione]
const uint16_t CINGOLO_ACCEL_HZ_S       = 4000;  // rampa: passi/s guadagnati ogni secondo
const float    GRADI_AL_SECONDO_A_VEL_100 = 90;  // curva sul posto a VEL:100 [DA CALIBRARE; = cingoli.gradi_al_secondo_a_vel_100 in robot.json]
const uint16_t RUN_SCADENZA_MS          = 500;   // un RUN non rinnovato si ferma da solo (con rampa)

// ---------------------------------------------------------------- assi dei bracci
const float PASSI_PER_MM        = 80.0f;         // [DA CALIBRARE: dipende da cinghia/vite e microstep]
const float ASSE_CORSA_MIN_MM   = 0;             // = motori.*.min in robot.json
const float ASSE_CORSA_MAX_MM   = 120;           // = motori.*.max
const float ASSE_VEL_MAX_MM_S   = 40;            // = motori.*.vel_max; VEL:100 del comando MOVE
const float ASSE_ACCEL_MM_S2    = 200;           // [DA CALIBRARE]

// Azzeramento (HOME): va verso il finecorsa, si ferma, si stacca di HOME_DISTACCO_MM e li' mette lo ZERO.
// Il Pi aspetta 6 s in tutto (pi/loco.py): HOME_CORSA_MAX_MM / HOME_VEL_MM_S deve restare sotto.
const float HOME_VEL_MM_S       = 30;
const float HOME_DISTACCO_MM    = 2;
const float HOME_CORSA_MAX_MM   = 140;           // oltre questa distanza senza finecorsa: HOME fallito

// ---------------------------------------------------------------- sicurezza e temporizzazioni
const uint16_t WATCHDOG_PI_MS   = 1500;          // il Pi tace da tanto: STOP (stesso valore dei simulatori)
const uint16_t HB_INTERVALLO_MS = 500;           // il Pi riapre il collegamento dopo 8 s senza dati
const uint8_t  CICLO_MOTORI_MS  = 5;             // ogni quanto si aggiornano rampe e pianificazione
// Dopo STOP o watchdog i driver restano SPENTI (EN alto) finche' non arriva un nuovo comando di movimento.
