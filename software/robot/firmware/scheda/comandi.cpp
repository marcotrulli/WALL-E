#include "comandi.h"
#include <string.h>
#include "movimento.h"

namespace Comandi {
namespace {

// ---- ultime risposte: un Q ripetuto non si riesegue, si rimanda la stessa risposta
struct Risposta { int32_t q = -1; char riga[40]; };
const uint8_t N_RISPOSTE = 8;
Risposta recenti[N_RISPOSTE];
uint8_t  prossima = 0;

const Risposta* cerca(int32_t q) {
  for (const Risposta& r : recenti) if (r.q == q) return &r;
  return nullptr;
}

void ricorda(int32_t q, const char* riga) {
  Risposta& r = recenti[prossima];
  prossima = (prossima + 1) % N_RISPOSTE;
  r.q = q;
  strncpy(r.riga, riga, sizeof(r.riga) - 1);
  r.riga[sizeof(r.riga) - 1] = '\0';
}

void rispondi(int32_t q, const char* errore) {
  Proto::Riga r;
  if (errore) r.c("ERR", q).chiave(errore);
  else r.c("ACK", q);
  ricorda(q, r.testo());
  r.invia();
}

// VEL assente = si tiene il valore di default; presente ma non numerica = ERR (prima veniva ignorata e il comando confermato lo stesso)
bool leggiVel(const Proto::Messaggio& m, int32_t& vel) {
  return m.get("VEL") == nullptr || m.intero("VEL", vel);
}

// ---- un comando alla volta: ritornano nullptr (ACK) o il motivo dell'ERR
const char* cmdHome(const Proto::Messaggio& m, int32_t q, uint32_t adesso) {
  const int8_t i = Movimento::trova(m.get("ID"), T_ASSE);
  if (i < 0) return "ID_SCONOSCIUTO";
  return Movimento::home(i, q, adesso);
}

const char* cmdMove(const Proto::Messaggio& m, int32_t q) {
  const int8_t i = Movimento::trova(m.get("ID"), T_ASSE);
  if (i < 0) return "ID_SCONOSCIUTO";
  float pos;
  if (!m.decimale("POS", pos)) return "MANCA_POS";
  int32_t vel = 50;
  if (!leggiVel(m, vel)) return "VEL_NON_VALIDA";
  return Movimento::muovi(i, q, pos, vel);
}

const char* cmdRun(const Proto::Messaggio& m, uint32_t adesso) {
  const int8_t i = Movimento::trova(m.get("ID"), T_CINGOLO);
  if (i < 0) return "ID_SCONOSCIUTO";
  const char* dir = m.get("DIR");
  if (!dir || (strcmp(dir, "AVANTI") && strcmp(dir, "INDIETRO"))) return "DIR_NON_VALIDA";
  int32_t vel = 0;
  if (!leggiVel(m, vel)) return "VEL_NON_VALIDA";
  return Movimento::corri(i, !strcmp(dir, "AVANTI"), vel, adesso);
}

const char* cmdTurn(const Proto::Messaggio& m, int32_t q, uint32_t adesso) {
  const char* dir = m.get("DIR");
  float gradi;
  if (!dir || (strcmp(dir, "DX") && strcmp(dir, "SX")) || !m.decimale("DEG", gradi) || gradi <= 0) return "TURN_MALFORMATO";
  int32_t vel = 50;
  if (!leggiVel(m, vel)) return "VEL_NON_VALIDA";
  return Movimento::gira(!strcmp(dir, "DX"), gradi, vel, q, adesso);
}

}  // namespace

void esegui(const Proto::Messaggio& m, uint32_t adesso) {
  int32_t q;
  if (!m.intero("Q", q) || q < 0) return;              // senza Q valido non si risponde (la riga e' come scartata)
  if (const Risposta* vecchia = cerca(q)) {            // ripetizione: stessa risposta, niente di nuovo
    Serial.write((const uint8_t*)vecchia->riga, strlen(vecchia->riga));
    Serial.write('\n');
    return;
  }
  const char* c = m.testa();
  const char* errore;
  if      (!strcmp(c, "HOME")) errore = cmdHome(m, q, adesso);
  else if (!strcmp(c, "MOVE")) errore = cmdMove(m, q);
  else if (!strcmp(c, "RUN"))  errore = cmdRun(m, adesso);
  else if (!strcmp(c, "TURN")) errore = cmdTurn(m, q, adesso);
  else if (!strcmp(c, "STOP")) { Movimento::stop("STOP"); errore = nullptr; }
  else                         errore = "CMD_SCONOSCIUTO";
  rispondi(q, errore);
}

}  // namespace Comandi
