/*
  WALL-E - PROVA DEI MOTORI sulla GT2560 Rev A/A+ (prima di collegare la scheda al resto del software).
  Muove UN driver per volta, piano: avanti N passi, pausa, indietro N passi, poi spegne il driver.
  Seriale 115200, terminazione "Nuova riga". All'accensione NON si muove niente e i driver sono spenti.

  Comandi:
    E1  E0  X  Y  Z   prova quel driver (E1 = la "porta A" gia' provata)
    TUTTI             E1, E0, X, Y uno dopo l'altro (3 s di pausa tra uno e l'altro; Z escluso)
    INSIEME           E1, E0, X, Y NELLO STESSO MOMENTO (stessa velocita'; verso come da pin DIR alto/basso)
    PASSI n           passi per ogni direzione (100..6400, standard 800)
    HZ n              velocita' massima in passi/s (200..3000, standard 1200)
    !  oppure STOP    ferma subito e spegne tutto
    ?                 aiuto

  Pin da Marlin pins_GT2560_REV_A.h (X 25/23/27, Y 31/33/29, Z 37/39/35, E0 43/45/41, E1 49/47/48 = STEP/DIR/EN).
  EN attivo BASSO. Riscaldatori 2,3,4 e ventola 7 sempre bassi. Nessun finecorsa letto.
  Quanti giri sono 800 passi dipende dai ponticelli di microstep (200 passi/giro: 1/16 -> 1/4 di giro; passo intero -> 4 giri).
*/
#include <Arduino.h>

struct Driver { const char* nome; uint8_t step, dir, en; };
const Driver DRIVER[] = {
  { "E1", 49, 47, 48 },
  { "E0", 43, 45, 41 },
  { "X",  25, 23, 27 },
  { "Y",  31, 33, 29 },
  { "Z",  37, 39, 35 },
};
const uint8_t N = sizeof(DRIVER) / sizeof(DRIVER[0]);
const uint8_t ORDINE_TUTTI[] = { 0, 1, 2, 3 };   // E1, E0, X, Y

const uint8_t PIN_SPENTI[] = { 2, 3, 4, 7 };     // riscaldatori e ventola

uint16_t passi = 800;
uint16_t hzMax = 1200;
const uint16_t HZ_PARTENZA = 250;
const uint16_t RAMPA_PASSI = 200;                // passi per arrivare da HZ_PARTENZA a hzMax (e per frenare)
bool fermaRichiesto = false;

void spegniTutto() {
  for (uint8_t i = 0; i < N; ++i) digitalWrite(DRIVER[i].en, HIGH);
}

void controllaStop() {
  while (Serial.available()) {
    const char c = Serial.read();
    if (c == '!') fermaRichiesto = true;
  }
}

// Un movimento: N passi nella direzione data, con rampa di accelerazione e di frenata.
// idx = elenco dei driver (indici in DRIVER[]) che fanno lo STESSO movimento nello stesso momento.
bool muovi(const uint8_t* idx, uint8_t k, bool avanti, uint16_t n) {
  for (uint8_t j = 0; j < k; ++j) digitalWrite(DRIVER[idx[j]].dir, avanti ? HIGH : LOW);
  delayMicroseconds(20);
  const uint16_t rampa = (n / 2 < RAMPA_PASSI) ? n / 2 : RAMPA_PASSI;
  for (uint16_t i = 0; i < n; ++i) {
    uint16_t hz = hzMax;
    if (i < rampa) hz = HZ_PARTENZA + (uint32_t)(hzMax - HZ_PARTENZA) * i / rampa;
    else if (n - i <= rampa) hz = HZ_PARTENZA + (uint32_t)(hzMax - HZ_PARTENZA) * (n - i) / rampa;
    for (uint8_t j = 0; j < k; ++j) digitalWrite(DRIVER[idx[j]].step, HIGH);
    delayMicroseconds(4);
    for (uint8_t j = 0; j < k; ++j) digitalWrite(DRIVER[idx[j]].step, LOW);
    delayMicroseconds(1000000UL / hz - 4 - 8 * k);   // 8 us circa per scrittura di pin: il tempo del giro resta 1/hz
    if ((i & 15) == 0) { controllaStop(); if (fermaRichiesto) return false; }
  }
  return true;
}

// Avanti, pausa, indietro per i driver dati; gli altri restano spenti.
void sequenza(const uint8_t* idx, uint8_t k, const char* titolo) {
  Serial.print(F("INIZIO ")); Serial.print(titolo);
  Serial.print(F(" passi=")); Serial.print(passi);
  Serial.print(F(" hz=")); Serial.println(hzMax);
  for (uint8_t j = 0; j < k; ++j) digitalWrite(DRIVER[idx[j]].en, LOW);
  delay(200);
  bool ok = muovi(idx, k, true, passi);
  if (ok) { Serial.println(F("  avanti fatto")); delay(500); ok = muovi(idx, k, false, passi); }
  if (ok) Serial.println(F("  indietro fatto"));
  spegniTutto();
  Serial.print(ok ? F("FINE ") : F("INTERROTTO "));
  Serial.println(titolo);
}

void prova(uint8_t i) {
  const uint8_t uno[] = { i };
  sequenza(uno, 1, DRIVER[i].nome);
}

// INSIEME [nomi...]: i driver nominati nello stesso momento (es. "INSIEME E1 Y Z"); senza nomi: E1 E0 X Y.
void insieme(char* nomi) {
  uint8_t idx[N];
  uint8_t k = 0;
  for (char* tok = strtok(nomi, " "); tok && k < N; tok = strtok(nullptr, " ")) {
    int8_t trovato = -1;
    for (uint8_t i = 0; i < N; ++i) if (!strcmp(tok, DRIVER[i].nome)) trovato = i;
    if (trovato < 0) { Serial.print(F("Driver sconosciuto: ")); Serial.println(tok); return; }
    idx[k++] = trovato;
  }
  if (k == 0) { memcpy(idx, ORDINE_TUTTI, sizeof(ORDINE_TUTTI)); k = sizeof(ORDINE_TUTTI); }
  sequenza(idx, k, "INSIEME");
}

void aiuto() {
  Serial.println(F("GT2560 PROVA MOTORI - PRONTO. Driver spenti, riscaldatori spenti."));
  Serial.println(F("E1 E0 X Y Z | TUTTI (uno dopo l'altro) | INSIEME (E1 E0 X Y insieme) | PASSI n | HZ n | ! = ferma | ? = aiuto"));
}

void eseguiRiga(char* t) {
  while (*t == ' ') ++t;
  for (char* p = t; *p; ++p) *p = toupper(*p);
  if (!*t) return;
  fermaRichiesto = false;
  if (!strcmp(t, "?")) { aiuto(); return; }
  if (!strcmp(t, "STOP")) { spegniTutto(); Serial.println(F("FERMO")); return; }
  if (!strncmp(t, "INSIEME", 7) && (t[7] == '\0' || t[7] == ' ')) { insieme(t + 7); return; }
  if (!strcmp(t, "TUTTI")) {
    for (uint8_t k = 0; k < sizeof(ORDINE_TUTTI); ++k) {
      prova(ORDINE_TUTTI[k]);
      if (fermaRichiesto) return;
      delay(3000);
    }
    Serial.println(F("FINE TUTTI"));
    return;
  }
  if (!strncmp(t, "PASSI ", 6)) {
    const long v = atol(t + 6);
    if (v >= 100 && v <= 6400) { passi = v; Serial.print(F("passi=")); Serial.println(passi); }
    else Serial.println(F("PASSI: da 100 a 6400"));
    return;
  }
  if (!strncmp(t, "HZ ", 3)) {
    const long v = atol(t + 3);
    if (v >= 200 && v <= 3000) { hzMax = v; Serial.print(F("hz=")); Serial.println(hzMax); }
    else Serial.println(F("HZ: da 200 a 3000"));
    return;
  }
  for (uint8_t i = 0; i < N; ++i) {
    if (!strcmp(t, DRIVER[i].nome)) { prova(i); return; }
  }
  Serial.println(F("Comando non valido. Scrivi ?"));
}

void setup() {
  for (uint8_t i = 0; i < N; ++i) {
    digitalWrite(DRIVER[i].en, HIGH);  pinMode(DRIVER[i].en, OUTPUT);     // prima il livello, poi uscita: driver spento
    digitalWrite(DRIVER[i].step, LOW); pinMode(DRIVER[i].step, OUTPUT);
    digitalWrite(DRIVER[i].dir, LOW);  pinMode(DRIVER[i].dir, OUTPUT);
  }
  for (uint8_t pin : PIN_SPENTI) { digitalWrite(pin, LOW); pinMode(pin, OUTPUT); }
  Serial.begin(115200);
  aiuto();
}

void loop() {
  static char riga[24];
  static uint8_t len = 0;
  while (Serial.available()) {
    const char c = Serial.read();
    if (c == '!') { spegniTutto(); Serial.println(F("FERMO")); len = 0; }
    else if (c == '\n' || c == '\r') { riga[len] = '\0'; len = 0; eseguiRiga(riga); }
    else if (len < sizeof(riga) - 1) riga[len++] = c;
  }
}
