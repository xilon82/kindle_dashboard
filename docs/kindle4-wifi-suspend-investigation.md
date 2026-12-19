# Kindle 4 — Wi-Fi, RTC, sospensione e ripresa

Branch: `investigation/kindle4-wifi-suspend`.

Obiettivo: completare il ciclo nativo aggiungendo la gestione energetica (Wi-Fi on/off, sospensione RTC, ripresa), senza compromettere il ciclo di disegno già verificato.

Questa indagine parte dal ciclo già verificato: download → verifica PNG → disegno → warm-up → stop immediato, server nel container, `h=800` per 600x800.

## Situazione di partenza (2026-11-14)

| Componente | Stato | Nota |
|---|---|---|
| `eips` | **Verificato** | disegna 600x800 `L` 8 bit con framework avviato |
| Ciclo | **Verificato** | download → verifica → disegno; warm-up 3×5 s; stop immediato |
| Server | **Container** | `docker compose up -d`, `0.0.0.0:8787`, healthcheck OK |
| PNG nativo | **Verificato** | `?h=800` → 600x800 `L` 8 bit; warm-up 3×5 s |
| Wi-Fi | **CONNECTED** (da `inventory`) | `cmState` letto; rete PC è `Public` → serve regola firewall |
| RTC | **Presente** | `rtc0` = `mxc_rtc`, `rtc1` = `pmic_rtc`; `/sys/power/state` = `standby mem` |
| BusyBox | **1.7.2** | no `command -v`, no `grep -E`, no `wget -T` (già gestiti) |
| Shell | **ash** | `trap 0` non scatta su `kill` → pid rimosso a mano |
| Framework | **Non toccato** | non si ferma mai; warm-up mitiga i ridisegni |

## Esperimenti (in ordine)

### E6 — Wi-Fi on/off (verificato il 2026-11-15)

Comandi verificati con `inventory`:
```sh
lipc-get-prop com.lab126.wifid cmState          # CONNECTED
lipc-set-prop com.lab126.cmd wirelessEnable 0   # spegne -> cmState = NA
lipc-set-prop com.lab126.cmd wirelessEnable 1   # riaccende -> CONNECTED in 6 s
```

- La sessione SSH via Wi-Fi muore alla disconnessione: il canale di recupero è USB + `inventory`.
- Ciclo off/on misurato: **31 s**. È il motivo per cui il ciclo autonomo non spegne la radio a ogni
  giro: 31 s su 90 di cadenza sarebbero un terzo del tempo, e lo standby la spegne già.
- Il consumo reale della radio non è misurato (matrice W4): `cmState = NA` prova lo stato, non i mA.

### E7 — RTC, sospensione, ripresa (fatto il 2026-11-15)

Il risveglio RTC **funziona**, ma non per la strada documentata altrove:

| Tentativo | Esito |
|---|---|
| `lipc-set-prop com.lab126.powerd rtcWakeup N` (+ 8 nomi alternativi, con e senza `-i`) | **tutti RIFIUTATI**: su questo firmware `powerd` non ha proprietà RTC |
| `powerd_test -h` | **non è help**: simula «power button held» e spegne lo schermo |
| `powerd_test s` | stampa l'usage; la sintassi giusta è **`powerd_test -s`** (stato: `Active`, `defer_suspend`, batteria) |
| `/sys/class/rtc/rtc0/wakealarm` | **non esiste** (`mxc_rtc`) |
| `/sys/class/rtc/rtc1/wakealarm` | esiste (`pmic_rtc`) e **accetta scrittura** |
| rilettura di `wakealarm` | **vuota** (`pmic_rtc` non supporta la lettura dell'allarme) |

La strada giusta: `rtc1` conta dall'accensione (`since_epoch=7655`), quindi si scrive
**`since_epoch + N`**, non un epoch Unix, e si entra in standby con `echo mem > /sys/power/state`.
La rilettura vuota non significa «non armato»: la sospensione lo dimostra.

Prova reale (2026-11-15):

```
13:55:25 suspend_rtc: base=7859 wakealarm=7919 (tra 60 s), riletto=vuoto
13:55:25 suspend_rtc: rilettura non supportata dal driver, provo comunque la sospensione
13:55:25 suspend_rtc: sospensione...
13:56:26 suspend_rtc: risvegliato, uptime=7854.21 0.00 59 59
```

Sospensione di **61 secondi** e **uptime continuo**: è una ripresa, non un riavvio. Entrambi gli RTC
sono `enabled` per il wake a livello di device (`rtc_wakeup`). `powerd` entra da solo in standby dopo
~600 s di inattività (`Remaining time in this state`), quindi un ciclo reale deve usare questo
meccanismo, non un timeout proprio.

### E8 — Ciclo autonomo (3 giri verificati)

Il ciclo completo non usa una cadenza fissa: chiede al server `/next` (secondi al prossimo
aggiornamento, calcolati da `schedule.py`) e usa quel valore come durata della sospensione RTC.
Sequenza a ogni giro: `update_panel` → `draw_panel` → `/next` → `suspend_rtc` → risveglio.

Lo stop è quello di `loop` (`STOP` + `kill`): il processo muore prima di sospendersi, quindi non
resta un device addormentato con un aggiornamento in coda. Se `suspend_rtc` fallisce, il ciclo
attende con `sleep` invece di girare a vuoto.

Criterio di completamento: **20 cicli** con cadenza reale (90 s giorno, 3600 s notte), server
offline gestito (l'ultimo PNG resta), stop manuale, misura di autonomia su un periodo significativo.

#### E8.1 — Tre giri reali (2026-11-15)

```
14:17:32 cycle: avvio (giri=3, 0=infinito)
14:17:36 loop: scaricato panel.png (33185 byte)
14:17:36/41/46 cycle: disegnato (warm-up)
14:18:06 cycle: sospensione 90 s
14:19:38 suspend_rtc: risvegliato, uptime=9157.24
14:19:43 loop: scaricato panel.png (33630 byte)
14:19:44 cycle: aggiornato (giro 1)
14:21:30 suspend_rtc: risvegliato, uptime=9180.51   (giro 2)
14:23:22 suspend_rtc: risvegliato, uptime=9204.13   (giro 3)
14:23:28 cycle: raggiunto il limite di 3 giri
```

Fatti verificati:

- tre sospensioni da 90 s e tre risvegli dopo **92/91/91 s**;
- **uptime continuo** (9157 → 9180 → 9204): sono riprese, non riavvii;
- **il Wi-Fi resta associato dopo il risveglio**: il download riesce 5 s dopo, senza
  riconnessione. Non serve `wifi_off` a ogni giro: il standby spegne già la radio;
- il ciclo si ferma da solo al limite di giri, senza corsa contro la sospensione.

Resta da misurare l'autonomia reale (20 cicli) e da decidere se avviare il ciclo all'accensione.

#### E8.2 — Vent'anni giri: un run completo e uno interrotto (2026-11-15)

Run completo (21:34:44–22:12:24):

- 20 giri, un risveglio ogni ~91 s (90 s di sospensione + aggiornamento), uptime 30995 → 31430
  continuo, nessun `download fallito`, `raggiunto il limite di 20 giri` e `cycle: terminato`.

Tentativo interrotto (22:21:28–22:46, giro 14):

```
22:21:28 cycle: avvio (giri=20, 0=infinito)
22:46:08 cycle: aggiornato (giro 14)
22:46:23 cycle: sospensione 30 s   (fallback: /next falliva)
22:46:23 suspend_rtc: sospensione...
23:37:04 loop: non in esecuzione   (dopo il riavvio: pid orfano)
```

Fatti:

- il ciclo si è fermato al **giro 14 di 20**, e non per lo stop: il device si è **riavviato** ~30 s
  dopo la sospensione. Prova: `rtc1 since_epoch=3057` all'inventario (boot ~51 min prima),
  `dmesg` con `wdog: Abnormal reset detected but saved buffer invalid`, `powerd_status` con
  `Battery Level: 95%` / `Charging: No`.
- due `download fallito` (22:44 e 22:46 del device) durante i giri 12-14: il ciclo ha tenuto l'ultimo
  PNG e ha continuato, come previsto (C3).
- la sospensione da **30 s** era il fallback usato perché `/next` non rispondeva; il Kindle era
  attaccato alla **USB del PC** (è così che il log veniva letto).
- ipotesi da verificare: sospendere con la USB del PC collegata (gadget `arcotg_udc` + PMIC, nel
  `dmesg` compaiono `chargerUsbHigh` e `charger times out`) può finire in reset.

Prove brevi (23:46 e 23:50), con il Kindle staccato dalla USB:

- una sospensione da 90 s ciascuna, ripresa corretta: `dmesg` con
  `PM: resume of devices complete after 1248 msecs` e
  `Battery: Resume - TimeSuspended(secs)=89, RSOC=97, capacity=97%`; uptime 3625/3728 continuo;
- fermate a mano dopo un giro, con `loop: fermato (pid …)`: lo stop uccide il processo prima della
  sospensione successiva.

Conclusione: il ciclo da 20 giri **ha funzionato per intero** quando il server rispondeva; il
fallimento era isolato al tentativo con la USB del PC collegata. Manca la batteria prima/dopo di un run
completo: va rifatto con caricatore e USB staccata, leggendo il log solo alla fine.

#### E8.3 — Venti giri con l'indirizzo sbagliato (2026-11-24/25)

Quattro run da 20 giri sono arrivati in fondo **senza aggiornare il pannello**: `HOST=` sul device era
`192.168.1.14`, cioè il **PC di sviluppo**, dove non ascolta nessuno; il pannello gira sul server
`192.168.1.187`, che invece stava rispondendo. Il log di ognuno è una ripetizione di:

```
2026-11-25T09:11:00 panel: download fallito (tengo l'ultimo panel.png)
2026-11-25T09:11:00 cycle: aggiornato (giro 15)
2026-11-25T09:11:15 cycle: sospensione 30 s        <- /next muto: ripiego
2026-11-25T09:11:15 suspend_rtc: base=815067 wakealarm=815097 (tra 30 s), riletto=vuoto
2026-11-25T09:11:46 suspend_rtc: risvegliato, uptime=656365.41 …
```

Fatti:

- **20 giri raggiunti** (`cycle: raggiunto il limite di 20 giri`) con uptime continuo: la sospensione
  RTC ha retto ~20 risvegli di fila anche in queste condizioni;
- **zero download riusciti**: il pannello a schermo era quello del giorno prima;
- cadenza di **30 s** invece di 90, perché il ripiego di `/next` era `LOOP_SECONDS`. Con un indirizzo
  che non risponde il device si svegliava ogni 30 s per ore: proprio il consumo che il ciclo doveva
  evitare.

Correzioni (in `dashboard.sh.template`, non solo nei documenti): il ciclo conta i download falliti e
dopo tre passa ad attese crescenti (300 → 600 → 1200 → 1800 s); il ripiego di `/next` è
`[panel] refresh_seconds` (90 s), renderizzato da `deploy.ps1` come `REFRESH_SECONDS`; il prefisso di
log di `update_panel` è passato da `loop:` a `panel:` (le righe storiche citate sopra restano quelle
del log originale). `deploy.ps1` ora prova `http://<host>:<porta>/health` prima di scrivere, e
`[server] device_host` fissa l'indirizzo invece di lasciarlo al DHCP.

### Il 2026-12-01: 31 risvegli di fila senza un download (radio non ancora pronta)

Il caso opposto a quello dell'indirizzo sbagliato, e più insidioso perché tutto *sembrava* funzionare:

```
2026-12-01T16:53:26 suspend_rtc: risvegliato, uptime=1028.34 …
2026-12-01T16:53:33 panel: scaricato panel.png (34201 byte)            <- ultimo successo
2026-12-01T16:55:20 suspend_rtc: risvegliato, uptime=1053.01 …
2026-12-01T16:55:20 panel: download fallito (tengo l'ultimo panel.png)  <- 0 s dopo il risveglio
…
2026-12-01T19:25:19 loop: fermato (pid 3825)                           <- 31 fallimenti dopo, a mano
```

Fatti:

- sospensioni e risvegli **perfetti** (uptime continuo, 89-90 s), nessun riavvio;
- il server rispondeva: `/health`, `/next` e `/panel.png` verificati da un altro PC **mentre** il device
  falliva, e `HOST=` puntava all'indirizzo giusto;
- i download **riusciti** arrivavano 6-7 s dopo il risveglio, quelli **falliti** in 0-3 s;
- alle 19:29, con il device sveglio da minuti, un `check` manuale da KUAL è riuscito (35.9 KB) e
  `cmState` era `CONNECTED`.

Diagnosi: dopo `echo mem` la radio impiega qualche secondo a tornare in grado di passare traffico, e il
`wget` di BusyBox 1.7.2 non riprova: fallisce subito. Il ciclo registrava il fallimento e risospendeva,
quindi non dava mai alla radio il tempo di riassociarsi — una cascata che il backoff rendeva più lunga,
non più corta.

Correzione (in `dashboard.sh.template`): `update_panel` scrive `wifi=$(wifi_state)` nella riga del
fallimento, chiama `wait_wifi 15` (poll di `cmState` ogni 2 s), riprova il download e, se serve, chiama
`wifi_on` e riprova ancora. Il contatore del ciclo e il backoff restano: cambia solo che un fallimento
non viene più contato senza aver provato a recuperare la radio.

**Seguito, stessa serata: il fix funziona, ma `lipc` appende il ciclo.** Con lo script aggiornato il
recupero è scattato cinque volte in 45 minuti, anche partendo da `PENDING` e da `READY`:

```
19:51:22 panel: download fallito (wifi=CONNECTED, …)
19:51:24 panel: recuperato dopo l'attesa del Wi-Fi (wifi=CONNECTED)
19:57:16 panel: download fallito (wifi=PENDING, …)
19:57:44 panel: recuperato dopo l'attesa del Wi-Fi (wifi=CONNECTED)
20:24:52 panel: download fallito (wifi=READY, …)
20:25:09 wifi_on: richiesto, attesa CONNECTED...
20:25:13 wifi_on: CONNECTED (dopo 4 s)
20:25:20 panel: recuperato dopo l'attesa del Wi-Fi (wifi=CONNECTED)
20:31:01 panel: download fallito (wifi=READY, …)
20:31:17 wifi_on: richiesto, attesa CONNECTED...
20:54:21 loop: fermato (pid 10941)      <- 23 minuti di silenzio
```

Tra le 20:31:17 e le 20:54:21 non c'è **nessuna** riga: il processo era appeso dentro
`lipc-get-prop com.lab126.wifid cmState`, che non ha timeout. Il costo non è solo il pannello fermo: il
device resta **sveglio** (niente sospensione) e la batteria scende. E un ciclo appeso non si distingue da
un ciclo morto guardando il log: manca tutto, non solo i download.

Seconda correzione: `lipc_get` (watchdog 3 s) e `lipc_set` (10 s) avvolgono le chiamate con lo stesso
`sleep` + `kill -9` di `fetch_url`, con l'output in `/tmp/lipc.out` (su una pipe `kill` non libera il
processo); `wifi_state`, `wifi_off`, `wifi_on`, `keep_awake`, `allow_sleep` e `inventory` passano tutte
da lì. L'attesa del Wi-Fi sale da 15 a **20 s**: `PENDING` → `CONNECTED` richiede 6-28 s secondo il log.

**Terza puntata, sera: il watchdog non basta.** Con `lipc_get`/`lipc_set` in produzione il pannello si è
fermato di nuovo, e stavolta il log mostra il meccanismo con precisione:

```
22:03:02 suspend_rtc: risvegliato, …
22:03:05 panel: download fallito (wifi=, tengo l'ultimo panel.png)
22:03:38 lipc_get: com.lab126.wifid non ha risposto (rc=1)     <- 8ª iterazione di wait_wifi
… silenzio 11m40s …
22:15:18 lipc_get: com.lab126.wifid non ha risposto (rc=1)     <- 9ª iterazione
22:15:28 panel: wifi non CONNECTED dopo 20 s, riprovo comunque
22:15:34 panel: scaricato panel.png (34003 byte)
…
22:21:07 panel: download fallito (wifi=, …)
… silenzio 30m32s …
22:52:05 loop: fermato (pid 16937)
```

`wait_wifi` conta secondi nominali (10 iterazioni × 2 s), quindi il processo è rimasto fermo **dentro una
chiamata `lipc-get-prop`**, non a fine giro. E `rc=1` invece di `137` dice che `kill -9` non l'ha ucciso:
in **D state** (uninterruptible sleep) un processo non muore finché il kernel non lo sblocca.

Terza correzione, quella strutturale: **LIPC esce dal percorso del ciclo**. `cmState` resta diagnostica
(menu, inventario), non un gate da cui dipende l'aggiornamento. `update_panel` ora fa tre tentativi con
attese crescenti (`for attempt in 0 5 15`, tetto ~65 s) e scrive nel log lo stato della radio letto dal
kernel (`wifi_note()`: `/sys/class/net/*/operstate` e `carrier`); `wait_wifi` è sparita e `wifi_on` non
viene più chiamata dal recupero automatico. `inventory` registra `ps`, `operstate`,
`/proc/net/wireless` e `ip link`, così alla prossima occorrenza si vede se il processo è davvero in D.

**Quarta puntata: il buco rimasto era `wget`, non `lipc`.** Con LIPC fuori dal ciclo l'aggiornamento non
si è più fermato, ma restavano due buchi anomali, entrambi fra `cycle: aggiornato` e
`cycle: sospensione` — dove il codice fa una cosa sola, `next_seconds` → `fetch_url`:

```
23:55:48 cycle: aggiornato (giro 27)
… silenzio 18m42s …
00:14:30 cycle: sospensione 90 s
```

Firma identica a quella di LIPC: `wget` in **D state** (I/O di rete bloccato mentre l'interfaccia cade),
`wait` del padre che non ritorna e watchdog `kill -9` inerte. E le righe di stato confermano che in quei
momenti il kernel vede `wlan0=down/0`: la radio è davvero giù.

Correzioni: (a) `fetch_url` e `draw_panel` non fanno più `wait` sul figlio — il figlio scrive una
sentinella e il padre fa polling con un tetto (15 s per il download, 20 s per il disegno); (b)
`update_panel` salta il fetch quando il kernel dichiara `down/0` e usa un file di lavoro per tentativo;
(c) il ciclo campiona la batteria **ogni 10 minuti** con livello e stato di carica, che è il dato per
chiudere C9 senza aprire `inventory`.

**Quinta puntata: il blocco rimasto è la sospensione, e il "caso" era una correlazione perfetta.** Con le
sentinelle al posto di `wait` e con LIPC fuori dal ciclo i buchi sono finiti (218 sospensioni classificate:
184 con la durata richiesta, **zero più lunghe**), ma il ciclo muore lo stesso, due volte in due giorni:

```
2026-12-01T09:00:21 suspend_rtc: base=31609 wakealarm=31909 (tra 300 s)
2026-12-01T09:00:21 suspend_rtc: sospensione...
        … 6h51m di silenzio, poi `cycle: avvio` (processo nuovo) e base=319: il device si è riavviato …
2026-12-02T08:15:49 suspend_rtc: base=28651 wakealarm=28741 (tra 90 s)
2026-12-02T08:15:49 suspend_rtc: sospensione...        <- ultima riga, 15 ore dopo ancora niente
```

Nessun `risvegliato`, nessun `cycle: terminato`: il pannello resta congelato e ripartire richiede KUAL,
perché non c'è autostart. La differenza fra le due morti e un sonno normale non era nel log — mancava il
dato. Incrociando l'esito del giro con la durata **effettiva** della sospensione successiva:

| giro precedente | richiesti | rientrata <30 s | rientrata nel tempo |
|---|---|---|---|
| `panel: salto il download ( wlan0=down/0)` | 90 s | **26** | **0** |
| `panel: scaricato panel.png` | 90 s | 1 | 157 |

Ventisei su ventisei. Dopo un risveglio il kernel dichiara `wlan0=down/0` per qualche secondo mentre
l'AR6003 ricarica il firmware (`active_calibration`, `otp.bin`, `athwlan.bin`; e l'avviso
`firmware mmc0:0001:1: parent mmc0:0001:1 should not be sleeping`): il ciclo di allora **saltava il fetch e
sospendeva subito**, e in quello stato la sospensione abortisce dopo 10 s (il `resume` completo) e, con
frequenza ~2/218 ≈ 1%, non torna affatto. A 90 s di cadenza sono ~660 sospensioni al giorno.

Correzioni: (a) `update_panel` **aspetta il link** (`wait_link 20`, sysfs) invece di saltare il giro, e
restituisce 0 fresco / 1 server irraggiungibile / 2 radio giù; (b) `suspend_preflight` è l'unica porta
d'ingresso alla sospensione nel ciclo: non arma se l'ultima sospensione è stata abortita, se l'ultimo giro
è fallito da poco o se il link non è su e stabile dopo 5 s di quiete — in quei casi usa `sleep`; (c)
`suspend_rtc` logga `risvegliato dopo Ns (richiesti Ms)`, `sospensione abortita` sotto metà e l'errore del
kernel da `/tmp/suspend.err`; (d) il backoff **estende** la cadenza (di notte 3600 s diventavano 300) e il
giro senza download non si chiama più `aggiornato`; (e) all'avvio il ciclo registra l'ultima riga del log e
`dmesg` filtrato su wdog/mmc0/suspend/resume, così la prossima morte porta con sé la causa. Il criterio per
dichiararla risolta: **24 h con zero `sospensione abortita` e zero `giro senza aggiornamento`**. Resta
aperta la traccia USB: `G:\DONT_HALT_ON_REPAIR` è stato creato 4 s prima della sospensione fatale, quindi i
cicli si provano con il caricatore e la USB staccata.

**Sesta puntata: il sonno che non armavamo noi.** Il 2026-12-03 il pannello si è fermato tre volte e ogni
volta si è ripreso **premendo una volta il tasto accensione**, con il **salvaschermo** a schermo:

```
2026-12-03T13:26:03 suspend_rtc: risvegliato dopo 91s (richiesti 90s) rc=0 uptime=6708.03
2026-12-03T14:36:40 panel: giro senza aggiornamento (radio giu',  wlan0=down/0)     <- 4237 s dopo
2026-12-03T16:57:02 panel: riprovo tra 15 s                                        <- poi 2440 s di silenzio
2026-12-03T17:37:42 suspend_rtc: base=120085 wakealarm=120175 (tra 90 s)           <- a metà funzione
2026-12-03T18:57:33 suspend_rtc: risvegliato dopo 91s (richiesti 90s) rc=0 uptime=8854.90
2026-12-03T19:42:26 === inventario ===                                             <- 2693 s dopo
```

Il ciclo non era morto (pid vivo, `kill -0` positivo, `loop: fermato (pid 2019)` alle 19:42:35) e non mancava
un allarme: mancava la riga che dice *chi* dorme. La risposta è in `dmesg`:

```
PM: suspend of devices complete after 531.285 msecs
PM: resume of devices complete after 1136.953 msecs
Battery: Resume - TimeSuspended(secs)=4213, …
```

`4213 s` e `2678 s` coincidono al secondo con due dei tre buchi: il device era **dormiente**, non appeso, e
nessuna riga `suspend_rtc` aveva armato quel sonno. Dopo il risveglio `powerd_test -s` dice
`Powerd state: Active | Remaining time in this state: 599.234 | defer_suspend:0 | prevent_screen_saver:0`: il
conto alla rovescia di `powerd` era appena ripartito, cioè quel passaggio era suo. `powerd` conta la
**inattività dell'utente** (non la nostra attività), e quando scade entra in `Screen Saver` → `Ready to
suspend` → standby **senza allarme RTC**: l'unica sveglia resta il tasto. In più, in `Ready to suspend` il
Wi-Fi non passa più traffico — ed è per questo che i tre episodi cominciano tutti con
`download fallito ( wlan0=down/0)` e con `suspend_preflight: link giu' … sospendo comunque`: la quinta
puntata attribuiva quel sintomo solo alla ricarica del firmware ar6k, mentre qui la causa è a monte.

Difese, tutte nel codice e tutte senza LIPC nel percorso del ciclo:

1. `preventScreenSaver=1` all'avvio del ciclo, `0` allo stop, **fire-and-forget**
   (`( keep_awake ) >/dev/null 2>&1 &`): con quella proprietà `powerd` registra *«Prevent screen saver set.
   Ignoring power button»* e **non sospende**. Niente `wait`, perché in D state un processo non muore con
   `kill -9` (regole 32-34).
2. `arm_fallback`: 120 s dopo **ogni** risveglio `rtc1/wakealarm` viene ri-armato, così qualunque sonno non
   nostro rientra entro due minuti invece che entro ore; la sospensione successiva lo sostituisce col valore
   giusto.
3. `sonno non armato dal ciclo di Ns`: il ciclo misura parete − `/proc/uptime`, che sul K4 **non** conta il
   tempo sospeso (104 s di parete contro 15 s di uptime fra due risvegli). È la riga che avrebbe risparmiato
   un pomeriggio.
4. `loop_running` verifica `/proc/<pid>/cmdline` e non solo `kill -0`: con un pid riusato `stop` uccide un
   innocente e `start_cycle` risponde «gia' in esecuzione» a un ciclo che non c'è.

Resta aperta una domanda: nella puntata delle 16:57 mancano cinque righe che il ciclo avrebbe dovuto scrivere
fra il terzo `download fallito` e il `base=` (una scrittura persa su `mmcblk0`, lo stesso controller `mmc0`
dell'ar6k SDIO?). Ora il fenomeno è misurabile senza quelle righe, perché l'allarme di fallback e la riga del
sonno nascosto non dipendono da cosa è riuscito a finire su disco.

**Settima puntata: due morti con la stessa firma, `nessuna-interfaccia`.** Il log del 15–19/12 (14.841
righe, un solo `cycle: avvio`) contiene due sole anomalie e sono identiche: 15/12 13:55 e 19/12 09:47 il
ciclo scrive `panel: giro senza aggiornamento (radio giu', nessuna-interfaccia)` — cioè `wlan0` **assente**
da `/sys/class/net`, non solo `down/0` — poi `suspend_preflight: … sospendo comunque` e il log si ferma:
7h30 e 6h25 di silenzio, con la home del Kindle a schermo e un reset a mano. Con `wlan0=down/0` la stessa
sospensione è invece rientrata **4 volte su 4** nello stesso log. Il discriminante non è «la radio è giù»,
è «l'interfaccia non esiste»: è lo stato in cui il driver ar6k/MMC si è staccato e il resume non torna. Il
pre-flight ora ha `interfaces_present()` come prima condizione (niente `echo mem`), e `update_panel` non
aspetta più 20 s un link che non c'è.

Nello stesso periodo la batteria è scesa 78% (15/12 09:54) → 7% (17/12 08:12) → **0%** (dal 17/12 08:23),
con **213 campioni a 0%** in due giorni e mai un `carica=Yes`: il gauge si ferma a zero e il device
continua, e la radio è morta due minuti dopo un campione a `batteria=0%`. Quindi la lettura della batteria non
serve solo alla misura C9: sotto il 10% il ciclo dirada i risvegli (900 s), sotto il 2% non scarica, non
sospende e mostra `battery-low.png` (600x800, `L`, generato con gli stessi TTF del pannello), con l'attesa
a pezzi da 60 s per accorgersi del caricatore entro dieci minuti. Criterio per chiudere: 24 h senza
`sospendo comunque` preceduti da `nessuna-interfaccia` e nessuna `sospensione...` come ultima riga.

## Vincoli di sicurezza

- **Nessun comando** che spegne Wi-Fi, sospende o riavvia senza tua approvazione esplicita.
- Canale di recupero sempre USB + `inventory` (SSH muore con il Wi-Fi).
- Log su `G:\dashboard\dashboard.log` leggibile con framework avviato.
- `config.xml` dichiara il menu KUAL; le voci (`Wi-Fi off`, `Wi-Fi on`, `Test Wi-Fi cycle`, `Suspend RTC (60s)`, `Resume check`, `Test RTC cycle (60s)`, `RTC info`, `RTC test arm`, `Avvia ciclo RTC`, `Test ciclo RTC (3 giri)`, `Test ciclo RTC (20 giri)`) si aggiungono con `menu.json`.
- Nessun binario installato; solo script `sh` compatibili BusyBox 1.7.2.

## Deliverable in questa branch

- `docs/kindle4-wifi-suspend-investigation.md` (questo documento)
- `docs/kindle4-test-matrix.md` (matrice unica: qui sono confluite le righe Wi-Fi/RTC/ciclo)
- Aggiornamenti a `dashboard.sh.template`: `wifi_off`, `wifi_on`, `wifi_cycle`, `suspend_rtc`, `resume_check`, `rtc_info`, `rtc_arm`, `rtc_cycle`, `cycle` (lock pid, backoff, ripiego di cadenza)
- Aggiornamenti a `menu.json`: voci per pilotare i test da KUAL, con il ciclo nativo in testa
- Aggiornamenti a `README.md`, `AGENTS.md`, `.clinerules` per le nuove regole

---

**Stato attuale**: E6, E7 ed E8 sono chiusi. Il ciclo nativo è la visualizzazione predefinita
(`Avvia pannello (ciclo RTC)`); il browser resta il ripiego. Restano due cose, e sono misure, non
decisioni: la **batteria prima/dopo** di un run da 20 giri con i download che riescono (matrice C2/C9)
e il **backoff** con il server spento provato sul device (C10).
