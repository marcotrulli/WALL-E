// stepper.h - SOLO hardware: pin dei driver A4988 e generatore di impulsi (interrupt). Nessuna logica di movimento.
// Il livello sopra (movimento.cpp) decide frequenza e direzione; qui si eseguono e si contano i passi.
#pragma once
#include <Arduino.h>
#include "config.h"

namespace Stepper {

void inizia();                                   // pin in stato sicuro (driver SPENTI), poi parte il timer

// Alimentazione del driver (pin EN attivo basso)
void abilita(uint8_t m, bool acceso);
bool abilitato(uint8_t m);
void spegniTutti();                              // frequenza 0 e EN alto su tutti i driver, subito

// Movimento
void imposta(uint8_t m, uint16_t hz);            // passi/s (0 = fermo). Atomico.
uint16_t frequenza(uint8_t m);                   // quella che l'interrupt sta usando davvero (0 anche se si e' fermato da solo)
void direzione(uint8_t m, bool avanti);          // cambiarla SOLO da fermo
void passiAlLimite(uint8_t m, int32_t passi);    // si ferma da solo dopo N passi; -1 = nessun limite
void fermaSubito(uint8_t m);

// Posizione contata (passi, + = avanti)
int32_t posizione(uint8_t m);
void impostaPosizione(uint8_t m, int32_t passi);
int32_t bersaglioMenoPosizione(uint8_t m, int32_t bersaglio);   // lettura atomica di (bersaglio - posizione)
void limiteVersoBersaglio(uint8_t m, int32_t bersaglio);        // passi al limite = |bersaglio - posizione|, atomico

bool finecorsaPremuto(uint8_t m);

}  // namespace Stepper
