/*
  WALL-E - firmware della scheda stampante 3D (Geeetech GT2560 Rev A/A+) - SOSTITUISCE Marlin.
  Scheda Arduino IDE: Arduino Mega or Mega 2560 (ATmega2560). Seriale USB a 115200 baud.

  Pilota 4 NEMA 17 con driver A4988: 2 cingoli (RUN/TURN) e 2 assi dei bracci (HOME/MOVE).
  Protocollo: comunicazioni software\readme_comunicazioni.txt, sezione 7. Pi e scheda parlano lo stesso formato.

  Come e' organizzato (ogni file fa UNA cosa):
    config.h        pin, ID dei motori, limiti, calibrazioni: l'UNICO file da toccare per adattare il robot
    protocollo.*    leggere e scrivere le righe (checksum, coppie CHIAVE:VALORE)
    stepper.*       hardware: pin dei driver e interrupt che genera gli impulsi (nessuna logica)
    movimento.*     rampe, bracci, azzeramento, cingoli, curve, STOP
    comandi.*       da CMD:... alla funzione giusta; ACK/ERR; Q ripetuti
    scheda.ino      questo file: avvio sicuro, ciclo, battito, watchdog del Pi

  Sicurezza:
    - all'accensione e a ogni reset: driver SPENTI (EN alto), riscaldatori e ventola BASSI, nessun movimento;
    - il Pi tace per WATCHDOG_PI_MS: STOP (EN alto) + EVT:WATCHDOG;
    - watchdog hardware 1 s: se il loop si blocca la scheda si riavvia.
*/
#include <avr/wdt.h>
#include "config.h"
#include "comandi.h"
#include "movimento.h"
#include "protocollo.h"
#include "stepper.h"

// Lo sketch di prova (GT2560_Velocita_Motore) usa lo stesso trucco: dopo un reset da watchdog va spento subito,
// altrimenti il watchdog riparte in loop con la configurazione vecchia.
void spegniWatchdogAlReset() __attribute__((naked, section(".init3")));
void spegniWatchdogAlReset() {
  MCUSR = 0;
  wdt_disable();
}

static Proto::Ricevitore ricevitore;
static uint32_t ultimaRigaDalPi = 0;
static bool     collegamentoVivo = false;      // diventa vero alla prima riga valida; cade col watchdog
static uint32_t ultimoBattito = 0;
static int32_t  numeroBattito = 0;

static void uscita(uint8_t pin, uint8_t livello) {
  digitalWrite(pin, livello);
  pinMode(pin, OUTPUT);
}

static void statoSicuro() {
  for (uint8_t pin : PIN_ENABLE_TUTTI)     uscita(pin, HIGH);
  for (uint8_t pin : PIN_USCITE_SPENTE)    uscita(pin, LOW);
  for (uint8_t pin : PIN_STEP_DIR_INUTILI) uscita(pin, LOW);
}

void setup() {
  statoSicuro();                             // PRIMA di tutto: niente corrente ai motori, niente riscaldatori
  Serial.begin(BAUD);
  Stepper::inizia();
  Movimento::inizia();
  Proto::Riga r;
  r.c("EVT", "AVVIO").c("FW", FW_NOME).c("VER", FW_VERSIONE);
  r.invia();
  wdt_enable(WDTO_1S);
}

static void leggiSeriale(uint32_t adesso) {
  Proto::Messaggio m;
  uint8_t letti = 0;
  while (Serial.available() && letti++ < 64) {                 // limite per giro: il resto al prossimo, il loop non si blocca
    switch (ricevitore.byte((char)Serial.read(), m)) {
      case Proto::Ricevitore::MESSAGGIO:
        ultimaRigaDalPi = adesso;
        collegamentoVivo = true;
        if (!strcmp(m.tipo(), "CMD")) Comandi::esegui(m, adesso);   // gli HB del Pi servono solo al watchdog
        break;
      default:
        break;                                                    // righe rovinate: scartate, nessuna risposta
    }
  }
}

static void sicurezzaEBattito(uint32_t adesso) {
  if (collegamentoVivo && adesso - ultimaRigaDalPi > WATCHDOG_PI_MS) {
    collegamentoVivo = false;                                     // un solo STOP per ogni silenzio
    Movimento::stop("WATCHDOG");
    Proto::Riga r;
    r.c("EVT", "WATCHDOG");
    r.invia();
  }
  if (adesso - ultimoBattito >= HB_INTERVALLO_MS) {
    ultimoBattito = adesso;
    Proto::Riga r;
    r.c("HB", ++numeroBattito);
    r.invia();
  }
}

void loop() {
  wdt_reset();
  const uint32_t adesso = millis();
  leggiSeriale(adesso);
  Movimento::ciclo(adesso);
  sicurezzaEBattito(adesso);
}
