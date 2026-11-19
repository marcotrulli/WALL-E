// movimento.h - la logica: rampe, posizione dei bracci, azzeramento, cingoli, curve, STOP.
// Ogni funzione di comando ritorna nullptr se accettata, altrimenti il MOTIVO dell'ERR.
// Gli eventi e gli stati (ID:..., EVT:...) li manda questo modulo da solo, quando succedono.
#pragma once
#include <Arduino.h>
#include "config.h"

namespace Movimento {

void inizia();
void ciclo(uint32_t adesso);                     // da chiamare a ogni giro del loop

int8_t trova(const char* id, Tipo tipo);         // indice del motore con quell'ID e quel tipo, -1 se non c'e'

const char* home(uint8_t m, int32_t q, uint32_t adesso);
const char* muovi(uint8_t m, int32_t q, float posMm, int32_t velPercento);
const char* corri(uint8_t m, bool avanti, int32_t velPercento, uint32_t adesso);          // RUN
const char* gira(bool destra, float gradi, int32_t velPercento, int32_t q, uint32_t adesso); // TURN
void stop(const char* motivo);                   // STOP: tutto fermo, driver spenti

bool inMovimento();                              // almeno un motore sta girando

}  // namespace Movimento
