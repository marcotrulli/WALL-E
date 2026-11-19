# Firmware della scheda stampante 3D (Geeetech GT2560 Rev A/A+)

Sostituisce Marlin. Pilota **4 NEMA 17 con driver A4988**: 2 cingoli e 2 assi dei bracci. Parla con il Raspberry via USB
(FT232RQ, seriale 115200) nel protocollo a righe `CHIAVE:VALORE,...*CS` (sezione 7 di `comunicazioni software/readme_comunicazioni.txt`;
il simulatore di riferimento e' `sim/scheda_sim.py`).

Versione **0.1.0 + correzioni del 19/11** (la stringa `VER` dice ancora 0.1.0) - 14,5 KB di flash su 248, 1,4 KB di RAM su 8.
**Caricato sulla scheda il 19/11/2026 e provato con `prova_scheda.py --movimento` sulla scheda vera (dal Pi): 14/14** (protocollo, ERR, checksum, Q ripetuto,
watchdog, RUN dei due cingoli, TURN con FINITO; i movimenti sono verificati a livello di stati/eventi, non visti dal vivo). HOME e finecorsa NON provati.

## Dove si cambia cosa

| Voglio cambiare...                          | Si tocca |
|---------------------------------------------|----------|
| pin, quale motore e' su quale driver, verso | `scheda/config.h` (tabella `MOTORI`) |
| passi/mm, velocita' massime, rampe, curve   | `scheda/config.h` (note `[DA CALIBRARE]`) |
| un nuovo comando                            | `scheda/comandi.cpp` + la funzione in `scheda/movimento.cpp` |
| come si leggono/scrivono le righe           | `scheda/protocollo.*` |
| come si generano gli impulsi                | `scheda/stepper.*` (nessuna logica li' dentro) |

Struttura: `config.h` -> `stepper` (hardware) -> `movimento` (logica) -> `comandi` (protocollo->logica) -> `scheda.ino` (ciclo, battito, watchdog).
Un solo timer a 10 kHz fa girare tutti i motori (accumulatore di fase per motore): max 5000 passi/s per motore.

## Pin (da Marlin `pins_GT2560_REV_A.h`, gli stessi dello sketch di prova del 27/10)

Provati con `prova_motori` il 19/11/2026 (il motore gira): **E1, E0, Y, Z**. **X non gira** e non serve: resta spento e fermo.

| Driver | STEP | DIR | EN | finecorsa MIN | assegnato a | provato |
|--------|------|-----|----|---------------|-------------|---------|
| E1 (porta A) | 49 | 47 | 48 | -     | `cingolo_sinistro` | si' |
| E0     | 43   | 45  | 41 | -             | `cingolo_destro`           | si' |
| Y      | 31   | 33  | 29 | 26            | `braccio_stepper_sinistro` | si' (finecorsa no) |
| Z      | 37   | 39  | 35 | 30            | `braccio_stepper_destro`   | si' (finecorsa no) |
| X      | 25   | 23  | 27 | 22            | (non usato: nessun motore) | no, non gira |

Quale cingolo e' sinistro/destro e quale braccio e' sinistro/destro e' una scelta provvisoria da confermare sul robot montato.

Riscaldatori 2, 3, 4 e ventola 7: sempre bassi. EN attivo basso.

## Comandi (identici al simulatore)

`HOME` (azzera un braccio sul finecorsa), `MOVE` (braccio a POS mm), `RUN` (cingolo, vale 500 ms: va rinnovato), `TURN` (curva, poi `EVT:FINITO`), `STOP`
(EN alto su tutti i driver). Risposte `ACK:q` / `ERR:q,MOTIVO`; stati `ID:...,STATUS:...`; eventi `ARRIVATO`, `LIMITE`, `FINITO`, `WATCHDOG`,
e due nuovi: `EVT:AVVIO,FW,VER` (all'accensione) e `EVT:HOME_FALLITO` (finecorsa non trovato entro 140 mm).
Un `Q` ripetuto viene riconfermato senza rieseguire. Heartbeat `HB:n` ogni 0,5 s (il Pi riapre il collegamento dopo 8 s di silenzio).

## Sicurezza

- All'accensione e a ogni reset: driver spenti, riscaldatori bassi, fermo.
- Il Pi tace per 1,5 s: STOP + `EVT:WATCHDOG`. Un RUN non rinnovato si ferma da solo (con rampa).
- Watchdog hardware 1 s (stesso schema dello sketch di prova).
- **Dopo STOP/watchdog i bracci restano "azzerati" come nel simulatore, ma senza corrente possono muoversi a mano: rifare HOME se si tocca il robot.**
- Su un reset i pin EN diventano ingressi: finche' non si verifica sulla scheda vera che restino spenti (pull-up), non fidarsi a occhi chiusi.

## Costruire e caricare

```powershell
$cli = "C:\Program Files\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
& $cli compile --fqbn arduino:avr:mega:cpu=atmega2560 --warnings all scheda          # da questa cartella
& $cli upload  --fqbn arduino:avr:mega:cpu=atmega2560 -p COM12 scheda               # COM12 = porta della scheda sul PC
```

`build/scheda.hex` e' l'ultimo compilato. **Backup del firmware originale**: `backup_originale_GT2560/` (flash + EEPROM letti il 27/10, con SHA256).
Per tornare indietro: `avrdude -p m2560 -c wiring -P <porta> -b 115200 -D -U flash:w:GT2560-original-flash.hex:i`.
Caricare un nuovo firmware cancella Marlin: tenere sempre quel backup.

## Prove

`strumenti/prova_scheda.py <url-seriale> [--movimento]` - parla il protocollo vero (stesse librerie del Pi): AVVIO, HB, ERR, checksum sbagliato,
Q ripetuto, watchdog; con `--movimento` fa girare i cingoli piano e una curva (motori liberi!). Sul Pi fermare prima i programmi del robot
(`python deploy_robot.py --stop`): una sola porta, un solo programma.

## Cose aperte (da chiudere con la scheda vera)

1. **Cablaggio**: sinistro/destro di cingoli e bracci, verso di rotazione (`invertiDir`), finecorsa dei bracci (Y_MIN pin 26, Z_MIN pin 30: da collegare, polarita' in `FINECORSA_ATTIVO_BASSO`). Senza finecorsa `HOME` risponde `ERR:NO_FINECORSA`.
2. **Calibrazioni**: `PASSI_PER_MM`, `CINGOLO_HZ_MAX` (provvisorio: 2000 passi/s), accelerazioni, `GRADI_AL_SECONDO_A_VEL_100` (anche in `robot.json`).
3. **Aprire la seriale RESETTA la scheda (DTR) e il bootloader si blocca se riceve QUALUNQUE byte nel primo secondo** (provato il 19/11: un solo HB
   mandato subito dopo l'apertura e l'applicazione non parte piu'; con 3 s di silenzio l'AVVIO arriva a 1,0 s). **Corretto in `pi/loco.py`** (`Device.write`
   non scrive finche' il dispositivo non ha parlato, max 4 s; HOME parte dopo la prima riga ricevuta). Chiunque apra la porta (script, minicom) deve aspettare
   l'`EVT:AVVIO` prima di scrivere. Con `--vero` il Pi reale NON e' stato provato con la scheda vera (HOME senza finecorsa muoverebbe i bracci fino a 140 mm).
4. Corrente a riposo: i cingoli restano alimentati dopo un RUN (tengono la posizione) e si spengono solo con STOP/watchdog: controllare il calore dei driver.
5. Il doc del protocollo non nomina `AVVIO` e `HOME_FALLITO`: aggiungerli a `readme_comunicazioni.txt` sezione 7.
