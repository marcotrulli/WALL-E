// protocollo.h - righe di testo "CHIAVE:VALORE,...*CS" (vedi comunicazioni software\readme_comunicazioni.txt e walle_proto.py)
//   checksum = somma dei byte ASCII del corpo (prima di '*') modulo 256, 2 cifre esadecimali MAIUSCOLE
//   caratteri ammessi nel corpo: lettere, cifre, _ . - : ,
// Questo modulo non conosce motori ne' comandi: solo come si legge e si scrive una riga.
#pragma once
#include <Arduino.h>

namespace Proto {

const uint8_t MAX_RIGA   = 96;
const uint8_t MAX_COPPIE = 8;

struct Coppia {
  const char* k;
  const char* v;     // nullptr = chiave senza valore (il motivo di un ERR)
};

struct Messaggio {
  Coppia  c[MAX_COPPIE];
  uint8_t n = 0;
  const char* tipo()  const { return c[0].k; }     // CMD, HB, ...
  const char* testa() const { return c[0].v; }     // valore della prima chiave (il comando per CMD)
  const char* get(const char* chiave) const;       // nullptr se manca
  bool intero(const char* chiave, int32_t& out) const;
  bool decimale(const char* chiave, float& out) const;
};

// Riceve un byte alla volta. Una riga non valida viene scartata (non eseguita, non confermata).
class Ricevitore {
 public:
  enum Risultato : uint8_t { NIENTE, MESSAGGIO, SCARTATA };
  Risultato byte(char ch, Messaggio& out);
  uint16_t scartate() const { return scartate_; }
 private:
  bool analizza(Messaggio& out);
  char     buf_[MAX_RIGA];
  uint8_t  len_ = 0;
  bool     troppoLunga_ = false;
  uint16_t scartate_ = 0;
};

// Costruisce e manda una riga: Riga r; r.c("EVT","FINITO").c("Q",72L); r.invia();
class Riga {
 public:
  Riga& c(const char* chiave, const char* valore);
  Riga& c(const char* chiave, int32_t valore);
  Riga& chiave(const char* soloChiave);            // chiave senza valore
  void invia();                                    // aggiunge *CS e a capo
  const char* testo();                             // la riga completa (con *CS), senza a capo: per rimandarla identica
 private:
  void aggiungi(const char* s);
  void chiudi();
  char    buf_[MAX_RIGA];
  uint8_t len_ = 0;
  bool    chiusa_ = false;
};

uint8_t checksum(const char* corpo, uint8_t lunghezza);

}  // namespace Proto
