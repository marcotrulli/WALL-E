#include "protocollo.h"
#include <stdlib.h>
#include <string.h>

namespace Proto {

uint8_t checksum(const char* corpo, uint8_t lunghezza) {
  uint8_t s = 0;
  for (uint8_t i = 0; i < lunghezza; ++i) s += (uint8_t)corpo[i];
  return s;
}

static bool carattereAmmesso(char ch) {
  return (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9') ||
         ch == '_' || ch == '.' || ch == ':' || ch == ',' || ch == '-';
}

static int cifraEsa(char ch) {                      // solo MAIUSCOLE, come walle_proto.decode
  if (ch >= '0' && ch <= '9') return ch - '0';
  if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
  return -1;
}

static bool tipoNoto(const char* k) {
  static const char* const noti[] = { "CMD", "ACK", "ERR", "EVT", "HB", "ID" };
  for (const char* t : noti) if (!strcmp(k, t)) return true;
  return false;
}

// ---------------------------------------------------------------- Messaggio
const char* Messaggio::get(const char* chiave) const {
  for (uint8_t i = 0; i < n; ++i) if (!strcmp(c[i].k, chiave)) return c[i].v;
  return nullptr;
}

bool Messaggio::intero(const char* chiave, int32_t& out) const {
  const char* v = get(chiave);
  if (!v || !*v) return false;
  const char* p = v;
  if (*p == '-') ++p;
  if (!*p) return false;
  for (const char* q = p; *q; ++q) if (*q < '0' || *q > '9') return false;
  out = atol(v);
  return true;
}

bool Messaggio::decimale(const char* chiave, float& out) const {
  const char* v = get(chiave);
  if (!v || !*v) return false;
  const char* p = v;
  if (*p == '-') ++p;
  bool cifre = false, punto = false;
  for (; *p; ++p) {
    if (*p >= '0' && *p <= '9') cifre = true;
    else if (*p == '.' && !punto) punto = true;
    else return false;
  }
  if (!cifre) return false;
  out = atof(v);
  return true;
}

// ---------------------------------------------------------------- Ricevitore
Ricevitore::Risultato Ricevitore::byte(char ch, Messaggio& out) {
  if (ch == '\n' || ch == '\r') {
    const bool eraTroppoLunga = troppoLunga_;
    const uint8_t len = len_;
    len_ = 0;
    troppoLunga_ = false;
    if (eraTroppoLunga) { ++scartate_; return SCARTATA; }
    if (len == 0) return NIENTE;                    // riga vuota (\r\n): niente
    buf_[len] = '\0';
    len_ = len;
    const bool ok = analizza(out);
    len_ = 0;
    if (!ok) { ++scartate_; return SCARTATA; }
    return MESSAGGIO;
  }
  if (len_ < MAX_RIGA - 1) buf_[len_++] = ch;
  else troppoLunga_ = true;
  return NIENTE;
}

bool Ricevitore::analizza(Messaggio& out) {
  // 1. checksum: ultimo '*', due cifre esadecimali maiuscole, somma del corpo
  char* stella = nullptr;
  for (char* p = buf_ + len_; p-- > buf_;) if (*p == '*') { stella = p; break; }
  if (!stella || (buf_ + len_) - stella != 3) return false;
  const int h = cifraEsa(stella[1]), l = cifraEsa(stella[2]);
  if (h < 0 || l < 0) return false;
  const uint8_t lenCorpo = (uint8_t)(stella - buf_);
  if (lenCorpo == 0) return false;
  for (uint8_t i = 0; i < lenCorpo; ++i) if (!carattereAmmesso(buf_[i])) return false;
  if (checksum(buf_, lenCorpo) != (uint8_t)(h * 16 + l)) return false;
  *stella = '\0';

  // 2. coppie CHIAVE[:VALORE] separate da ',' (si spezza il buffer sul posto)
  out.n = 0;
  char* p = buf_;
  for (;;) {
    char* fine = strchr(p, ',');
    if (fine) *fine = '\0';
    if (!*p) return false;                          // coppia vuota
    if (out.n >= MAX_COPPIE) return false;
    char* due = strchr(p, ':');
    Coppia& c = out.c[out.n];
    if (due) {
      *due = '\0';
      if (!*p || strchr(due + 1, ':')) return false;
      c.k = p; c.v = due + 1;
    } else {
      if (out.n == 0) return false;                 // la prima coppia deve avere un valore
      c.k = p; c.v = nullptr;
    }
    ++out.n;
    if (!fine) break;
    p = fine + 1;
  }
  return tipoNoto(out.c[0].k);
}

// ---------------------------------------------------------------- Riga
void Riga::aggiungi(const char* s) {
  while (*s && len_ < MAX_RIGA - 5) buf_[len_++] = *s++;   // 5 = '*', 2 cifre, '\n', '\0'
}

Riga& Riga::c(const char* k, const char* v) {
  if (len_) aggiungi(",");
  aggiungi(k); aggiungi(":"); aggiungi(v);
  return *this;
}

Riga& Riga::c(const char* k, int32_t v) {
  char num[12];
  ltoa(v, num, 10);
  return c(k, (const char*)num);
}

Riga& Riga::chiave(const char* k) {
  if (len_) aggiungi(",");
  aggiungi(k);
  return *this;
}

void Riga::chiudi() {
  if (chiusa_) return;
  const uint8_t cs = checksum(buf_, len_);
  static const char esa[] = "0123456789ABCDEF";
  buf_[len_++] = '*';
  buf_[len_++] = esa[cs >> 4];
  buf_[len_++] = esa[cs & 15];
  buf_[len_] = '\0';
  chiusa_ = true;
}

const char* Riga::testo() { chiudi(); return buf_; }

void Riga::invia() {
  chiudi();
  buf_[len_] = '\n';
  Serial.write((const uint8_t*)buf_, len_ + 1);
  buf_[len_] = '\0';
}

}  // namespace Proto
