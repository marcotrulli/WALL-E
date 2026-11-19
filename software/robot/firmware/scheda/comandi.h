// comandi.h - dal messaggio ricevuto alla chiamata giusta in Movimento, con ACK/ERR e ripetizioni.
//   CMD:HOME,Q:n,ID:braccio_stepper_sinistro
//   CMD:MOVE,Q:n,ID:braccio_stepper_sinistro,POS:40,VEL:50
//   CMD:RUN,Q:n,ID:cingolo_sinistro,DIR:AVANTI,VEL:50          (vale RUN_SCADENZA_MS: va rinnovato)
//   CMD:TURN,Q:n,DIR:DX,DEG:20,VEL:50                          (poi EVT:FINITO,Q:n)
//   CMD:STOP,Q:n
// Un Q gia' visto (il Pi ritrasmette se manca l'ACK) viene RICONFERMATO con la stessa risposta, senza rieseguire.
#pragma once
#include <Arduino.h>
#include "protocollo.h"

namespace Comandi {
void esegui(const Proto::Messaggio& m, uint32_t adesso);
}
