# kindle-dashboard

Pannello e-ink per un Kindle jailbroken: **meteo**, **mare**, **Google Calendar**, **raccolta
differenziata** e **partenze dei treni** vengono raccolti sul PC e disegnati in un PNG da 600x800
(risoluzione nativa del Kindle 4/Touch).
Il Kindle non esegue codice del progetto: scarica il PNG via Wi-Fi e lo mostra a schermo intero con
`eips`. Un pannello non deve mai bloccarsi, quindi ogni sezione ha un fallback.

![Il pannello sul Kindle](docs/preview.png)

L'anteprima qui sopra usa **dati inventati** — eventi, località, stazione, temperature e partenze —
perché serve a mostrare il layout, non a raccontare il calendario di chi lo usa. Si rigenera
offline con `python docs/make_preview.py`: nessuna rete, nessun `config.toml`.

## Requisiti

- **Docker + Compose** (percorso principale: vedi [Avvio con Docker](#avvio-con-docker-percorso-principale)) — *oppure* PC con **Python 3.11+** per sviluppo, anteprime e gate (verificato su Windows 11, Python 3.13).
- Kindle jailbroken con **KUAL** installato, collegato alla stessa rete del PC (KOReader non serve: il
  disegno usa `eips`, presente nel firmware, mentre il `fbink` di KOReader è compilato senza supporto
  immagini). Verificato su un Kindle 4 (`reader.lua` riporta `device Kindle4`,
  600x800 @ 167 dpi). Attenzione: il Kindle 4 ha solo Wi-Fi **2.4 GHz**, quindi il PC deve essere
  raggiungibile da quell'SSID (stessa subnet).
- Nessuna API key: meteo e mare da Open-Meteo, treni da Transitous.

## Installazione per lo sviluppo (venv)

Il pannello si esegue con Docker (sezione [Avvio con Docker](#avvio-con-docker-percorso-principale)):
quanto segue serve per sviluppo, gate e anteprime, ed è il percorso didattico di
[docs/venv.md](docs/venv.md).

Da un venv dedicato, così le dipendenze non finiscono nell'ambiente globale:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

L'extra `[dev]` aggiunge `pytest` e `ruff`, gli strumenti del gate: senza di lui il pannello funziona
lo stesso, ma `python -m pytest` e `python -m ruff` non sarebbero disponibili nel venv.

Su Windows il pacchetto `tzdata` è obbligatorio: il sistema non fornisce il database dei fusi
orari usato da `zoneinfo`. È dichiarato in `pyproject.toml`, non serve installarlo a mano.

Perché il venv, come ricrearlo, vantaggi e limiti rispetto a Docker: [docs/venv.md](docs/venv.md).

## Configurazione

```powershell
Copy-Item config.example.toml config.toml
```

`config.toml` è ignorato da git: contiene l'URL iCal segreto del calendario, ma anche le coordinate di
casa e la stazione da cui parti. Una chiave sconosciuta (o una chiave nella sezione sbagliata) fa
fallire l'avvio con un messaggio che indica la sezione giusta, invece di essere ignorata in silenzio.

| Sezione | Chiave | Default | Significato |
|---|---|---|---|
| `panel` | `width` / `height` | 600 / 800 | risoluzione del PNG: è la tela del framebuffer del Kindle 4, la stessa per browser e device (il browser la scala via CSS; `?h=720` serve al browser del K4, che non supporta `max-height:100vh`) |
| `panel` | `refresh_seconds` | 90 | ogni quanto la pagina si ricarica: il PNG è ridisegnato a ogni richiesta, quindi l'orologio resta preciso |
| `location` | `name`, `latitude`, `longitude` | — | posizione per il meteo (assente = niente meteo) |
| `weather` | `days` | 3 | giorni di previsione disegnati (max 7); il vento è in **nodi** |
| `weather` | `timezone` | `Europe/Rome` | fuso usato per orari, calendario e treni |
| `sea` | `enabled` | `false` | condizioni del mare dalle stesse coordinate di `[location]`: stato, altezza d'onda e temperatura dell'acqua (`config.example.toml` lo attiva) |
| `sea` | `days` | 3 | giorni di mare nella striscia delle previsioni, accoppiati **per data** al meteo |
| `calendar` | `ics_url` | vuoto | URL iCal segreto di Google Calendar |
| `calendar` | `max_events`, `days_ahead` | 4, 7 | quanti eventi e su quanti giorni |
| `waste` | `ics_url` | vuoto | URL iCal **pubblico** del calendario della raccolta differenziata (vuoto = colonna destra assente) |
| `waste` | `days` | 3 | giorni mostrati nella colonna: oggi, domani e il successivo |
| `trains` | `base_url` | `https://api.transitous.org` | servizio usato per le partenze |
| `trains` | `station`, `stop_id` | — | stazione del tabellone (assente = niente treni); lo `stop_id` si ricava con `python -m kindle_dashboard resolve-station "..."` |
| `trains` | `max_departures` | 3 | partenze mostrate |
| `trains` | `destinations` | `[]` | filtro per sottostringa (vuoto = tutte) |
| `trains` | `stop_details` | `false` | seconda riga per treno con le fermate che corrispondono a `destinations` (una richiesta HTTP per treno) |
| `trains` | `stop_priority` | `[]` | fermate da tenere sempre quando la riga non basta: le altre vengono ridotte |
| `render` | `font`, `font_bold` | vuoto | percorsi TTF alternativi a Liberation Sans, che viaggia nel pacchetto (`kindle_dashboard/render/fonts/`) |
| `server` | `host`, `port` | `0.0.0.0`, 8787 | dove ascolta il server |
| `server` | `device_host` | vuoto | indirizzo con cui il Kindle raggiunge il server: `deploy.ps1` lo scrive in `HOST=`. Vuoto = IP della scheda della rotta di default; con un IP **riservato dal router** l'indirizzo non cambia più |
| `schedule` | `night_start`, `night_end` | `23:00`, `06:30` | fascia notturna (finestra anche a cavallo di mezzanotte) |
| `schedule` | `night_refresh_seconds` | `3600` | ricarica di notte; di notte l'ora è sostituita da `NOTTE` |
| `cache` | `dir` | `cache` | ultimo payload buono, mostrato quando una fonte cade |

### Google Calendar

Google Calendar > Impostazioni del calendario > *Indirizzo segreto in formato iCal*: incolla l'URL
in `calendar.ics_url`. In alternativa usa la variabile d'ambiente `KDASH_ICS_URL`, che ha la
precedenza solo se il file non specifica nulla: utile per non scrivere la credenziale su disco.

Il titolo dell'evento che non entra nella colonna **va a capo su una seconda riga**, rientrata sotto
il titolo; il taglio cade sempre su uno spazio, mai dentro una parola. La seconda riga si prende solo
lo spazio che avanza: se non basta si torna a una riga sola con i puntini, e il numero di eventi
mostrati resta quello di prima — un evento lungo non può far sparire quello successivo.

### Raccolta differenziata

Se il comune pubblica i giorni di raccolta come calendario iCal (un evento all-day per giorno, il
materiale nel titolo: `Umido`, `Secco`, `Plastica`, `Carta`), incolla l'URL **pubblico** in
`waste.ics_url`. Con quella sezione configurata il blocco del calendario si divide in **due colonne**:
gli eventi a sinistra e la differenziata a destra con oggi, domani e il giorno successivo (`days`).
I giorni senza raccolta mostrano `niente`, così si vede subito che oggi non va messo fuori nulla;
se il calendario è spento la colonna sparisce e gli eventi tornano a tutta larghezza.

L'URL è pubblico e non è una credenziale, quindi niente variabile d'ambiente. Attenzione
all'intervallo coperto dal calendario: quello di Santa Marinella arriva dal 01/06/2026 al 31/12/2026,
quindi fuori da quelle date la colonna mostra solo `niente` finché il comune non lo aggiorna.

### Intestazione

La parte alta del pannello è a due colonne:

- a sinistra data e orologio; sotto, **alba e tramonto** con il sole sul filo dell'orizzonte e la
  freccia su/giù, poi il **vento** in nodi con direzione e nome tradizionale (`6 kn ESE · Levante`);
- a destra il luogo, l'icona del meteo con la temperatura e, sulla riga dei dettagli ingrandita,
  **umidità** (goccia), **probabilità di pioggia** nelle prossime sei ore (ombrello) e **percepita**
  (persona); sotto, la descrizione e il mare.

Se la riga dei dettagli si stringe cede prima la **percepita** — la temperatura reale è già scritta
grande sopra — e poi la **pioggia**: l'umidità resta come ancora. I pezzi cadono sempre a coppie
intere, icona e numero insieme, mai un'icona senza valore.

Le icone del meteo usano **due toni**: nel *poco nuvoloso* il sole dietro la nuvola è grigio, così le
due forme non si fondono in una macchia nera (lo stesso vale per il lampo del temporale).
I titoli delle sezioni hanno la loro icona — calendario, bidone della differenziata, treno — ma è
decorazione: se il titolo è lungo (con `· agg. HH:MM` perché quei dati vengono dalla cache) l'icona
cede e resta il testo.

Il nome del vento segue la rosa a 16 settori: ogni direzione ha il suo nome e gli intermedi prendono
il nome dei due venti principali **nell'ordine delle lettere della sigla** (`OSO` = Ponente-Libeccio,
`NNO` = Tramontana-Maestrale): leggendo la sigla si sa sempre a quale punto cardinale il nome è
legato. Se la fonte non fornisce alba/tramonto (cache scritta prima di questi campi) la descrizione
torna al posto degli orari, così la riga non resta vuota.

### Mare

Con `sea.enabled = true` il pannello aggiunge le condizioni del mare dalle **stesse coordinate di
`[location]`** (Open-Meteo Marine API, nessuna chiave):

- nella riga del vento, nella colonna di destra: stato in parole, altezza d'onda e temperatura
  dell'acqua (`mosso 0.6m 21°`);
- sotto ciascuna delle tre giornate: **forza Douglas** (`F4`), altezza d'onda, vento massimo in nodi
  e direzione (`F4 1.3m 21 kn NNE`). La forza costa 15 px contro i 75 di `poco mosso`: è ciò che fa
  entrare altezza, unità e direzione nella colonna da 185 px.

La scala Douglas è quella ufficiale dei bollettini, con le soglie a 0,10 / 0,50 / 1,25 / 2,50 / 4 /
6 / 9 / 14 m: 0 calmo, 1 quasi calmo, 2 poco mosso, 3 mosso, 4 molto mosso, 5 agitato, 6 molto
agitato, 7 grosso, 8 molto grosso, 9 tempestoso. Si classifica **l'altezza del dato**, non quella
arrotondata: le prime fasce sono larghe 10 e 40 cm e arrotondando 0,46 m sarebbe finito in "mosso".
Sotto i 10 cm l'altezza compare in centimetri (`8cm`), così il numero resta esatto e dentro la sua
fascia; da 0,10 m in su basta un decimale (`0.5m`). Il grado 0 arriva a 2 cm inclusi: Open-Meteo
Marine non scende sotto 0,02 m, quindi il suo valore di fondo scala è il "calmo" della tabella. Se
la fonte cade il pannello mostra `mare n.d.` senza occupare una riga in più, e il footer segnala che
alcuni dati vengono dalla cache. Per una località lontana dal mare conviene lasciare la sezione
spenta.

### Stazione dei treni

```powershell
python -m kindle_dashboard resolve-station "Genova Brignole"
```

Stampa coppie `NOME  ->  stop_id`; copia lo `stop_id` in `trains.stop_id`.

## Uso

Anteprima sul PC (nessun device richiesto):

```powershell
python -m kindle_dashboard render -o preview.png
```

Server per il Kindle (percorso principale, nel container):

```bash
docker compose up -d
# pannello: http://localhost:8787/panel.png
```

Senza Docker (sviluppo):

```powershell
python -m kindle_dashboard serve
```

Estensione KUAL sul Kindle collegato via USB:

```powershell
.\kindle\deploy.ps1 -DryRun                            # mostra cosa farebbe
.\kindle\deploy.ps1                                    # copia in <unita'>:\extensions\dashboard
powershell -ExecutionPolicy Bypass -File .\kindle\allow-lan.ps1   # da amministratore: rete + firewall
```

`deploy.ps1` rileva da solo l'unità del Kindle (quella con `documents\` e `system\`) e legge
`config.toml` con il Python del venv (o quello nel `PATH`): è l'unico punto in cui il deploy ha
bisogno di Python, mentre il server gira nel container. Dal file prende la porta, `[panel]
refresh_seconds` e l'indirizzo da scrivere in `HOST=`:

- `[server] device_host` se è impostato (l'IP riservato al server);
- altrimenti l'IPv4 della scheda che regge la rotta di default, non il primo dell'elenco (con
  Docker/WSL il primo è un adattatore virtuale che il Kindle non raggiunge);
- `-HostAddress <ip>` vince su entrambi.

Prima di scrivere prova `http://<indirizzo>:<porta>/health` e, se non risponde, lo dice subito: un
deploy "riuscito" verso un server spento lascia il device a scaricare nulla a ogni giro.

### Vederlo sul Kindle: il ciclo nativo (predefinito)

Sul Kindle, da KUAL: **Dashboard → Avvia pannello (ciclo RTC)**. Lo script scarica
`http://<indirizzo>:8787/panel.png?h=800`, lo disegna con `eips` e **sospende il device** con
l'allarme RTC; al risveglio riscarica e ridisegna. **Ferma ciclo** ferma tutto subito, e il file
`STOP` su `/mnt/us/dashboard/` fa lo stesso da USB.

- La cadenza arriva dal server: il device chiede `/next` (90 s di giorno, `night_refresh_seconds` di
  notte) e usa quel valore come durata della sospensione. La regola resta in `schedule.py`.
- Il PNG nativo è **600x800**: copre tutto il framebuffer (con 720 gli ultimi 80 px restavano quelli
  di KUAL, «pagina 1 di 2»). `h` è validato (200-1600) e senza parametro vale la configurazione.
- Se il server non risponde il ciclo **tiene l'ultima immagine buona** e allunga l'attesa (300 s, poi
  600, 1200, fino a 1800) invece di svegliare il device ogni 90 s per ore.
- Il Wi-Fi **resta associato** durante lo standby (provato: download riuscito 5 s dopo il risveglio),
  quindi il ciclo non spegne la radio a ogni giro.
- Mentre il ciclo gira il pannello copre l'interfaccia: KUAL si raggiunge nella pausa fra due disegni.

Alimentazione da caricatore, non dalla porta USB del PC: una prova con la USB collegata si è chiusa
con un riavvio del device (`wdog: Abnormal reset detected`).

### Di ripiego: il browser

Senza il ciclo nativo — o per guardare la pagina da un altro device — apri il browser sul Kindle
(**Home → Menu → Browser**) e digita:

```
http://<indirizzo>:8787/panel.html
```

La pagina mostra il PNG e si **ricarica da sola** ogni `refresh_seconds`, e a ogni ricarica il
pannello viene **ridisegnato con l'ora corrente** e i dati raccolti in quel momento: non c'è un TTL
separato, quindi orologio e dati non possono disallinearsi. Non serve installare nulla sul device e
non si tocca il framework: l'unità USB resta disponibile, il Kindle si comporta normalmente e per
fermare il pannello basta uscire dal browser. La tela servita qui è **600x800**, la stessa che il
device disegna con `eips`: quello che vedi nel browser è quello che vede il Kindle, troncamenti
compresi (il browser la scala con `max-height:100vh`; sul browser del K4, che non la supporta, chiedi
`/panel.png?h=720`).

Di notte (finestra `[schedule]`, default **23:00–06:30**) la pagina si ricarica ogni
`night_refresh_seconds` e al posto dell'ora compare **`NOTTE`**: l'ora sarebbe vecchia fino a un'ora,
mentre il footer `dati HH:MM` continua a dire quando i dati sono stati raccolti. L'intervallo non
supera mai il cambio di fascia, quindi alle 06:29 la pagina si ricarica entro pochi secondi e torna
alla cadenza diurna. Per vedere l'anteprima notturna senza aspettare le 23: `render --night`.

Per tenerlo visibile: timeout schermo al massimo nelle impostazioni. Se compare il salvascherino, un
tocco riporta la pagina.

### Avvio con Docker (percorso principale)

Il container è il modo principale di eseguire il pannello: non serve installare Python e dipendenze
sull'host.  
Requisiti: **Docker Engine + plugin Compose v2** (`docker compose`; su Ubuntu recente il pacchetto
è `docker-compose-v2`, oppure si installa il plugin dal repository Docker). Su Windows/macOS basta
Docker Desktop avviato.

Guida didattica completa (scelte, volumi, trappole, rollback): [docs/docker.md](docs/docker.md).

```bash
# 1. Build immagine (prima volta o dopo modifiche a Dockerfile/pyproject.toml)
docker compose build

# 2. Avvia server in background (porta 8787)
docker compose up -d

# 3. Verifica
curl http://localhost:8787/health      # → ok
curl http://localhost:8787/panel.png -o /tmp/test.png && file /tmp/test.png
```

**Comandi utili**

| Operazione | Comando |
|------------|---------|
| Log live | `docker compose logs -f` |
| Ferma (mantieni container) | `docker compose stop` |
| Riavvia | `docker compose start` |
| Ricarica config cambiata | `docker compose restart` |
| Rimuovi tutto (container + network) | `docker compose down` |
| Render one-shot (senza server) | `docker compose run --rm -v "${PWD}:/out" dashboard render -o /out/preview.png` |

**Volumi montati** (stessi file del venv):
- `./config.toml` → `/home/appuser/config.toml` (read-only)
- `./cache/` → `/home/appuser/cache/` (read-write)
- `./kindle_dashboard/` → `/home/appuser/kindle_dashboard/` (read-only, solo sviluppo: dopo una
  modifica ai sorgenti serve `docker compose restart`, il processo tiene il codice in memoria)

> **Nota**: il file `config.toml` deve esistere prima del primo `up`. Copialo da `config.example.toml` e modificalo.

> **Non avviare l'immagine da sola.** L'immagine non contiene `config.toml` (è un segreto, escluso da
> `.dockerignore`): il file arriva **solo** dal volume montato da Compose. Con `docker run
> kindle-dashboard:local` o col pulsante **Run** di Docker Desktop il processo esce subito con
> `errore di configurazione: configurazione non trovata: config.toml` (exit code 2) e il container
> resta lì come `Exited`. Il comando giusto è `docker compose up -d`. Per un comando one-shot
> esplicito: `docker run --rm -v "$PWD/config.toml:/home/appuser/config.toml:ro"
> kindle-dashboard:local render`.

---

### Deploy su target remoto (Raspberry Pi, thin client, VPS)

```bash
# Sul target
git clone <repo-url> kindle_dashboard
cd kindle_dashboard
git checkout main                 # oppure il tag della release
cp config.example.toml config.toml
vim config.toml                    # lat/lon, calendari, treni, ecc.
docker compose up -d
```
Il Kindle punterà a `http://<ip-target>:8787/panel.png` (ciclo nativo) e a
`http://<ip-target>:8787/panel.html` nel browser di ripiego: l'indirizzo si fissa in
`[server] device_host` e si scrive sul device con `.\kindle\deploy.ps1`.

Gli aggiornamenti successivi (fetch dei tag, backup dell'immagine, build, verifica, rollback) sono in
[docs/docker.md §7](docs/docker.md#aggiornare-un-server-di-casa-via-ssh).

---

### Avvio automatico del server senza Docker (sviluppo)

Il pannello si aggiorna solo se il server sul PC è acceso. Per non lanciarlo a mano:

```powershell
powershell -ExecutionPolicy Bypass -File .\kindle\autostart.ps1 -Enable    # attiva
powershell -ExecutionPolicy Bypass -File .\kindle\autostart.ps1 -Disable   # disattiva
powershell -ExecutionPolicy Bypass -File .\kindle\autostart.ps1            # stato
```

Come funziona: `-Enable` crea la scorciatoia **`kindle-dashboard.lnk`** nella cartella *Esecuzione
automatica* dell'utente (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`), che lancia
`kindle\serve.ps1` con finestra nascosta. Niente privilegi di amministratore, niente servizi di
sistema: `-Disable` cancella la scorciatoia e l'avvio automatico sparisce.

- Ha effetto **dal prossimo accesso a Windows**. Per avviarlo subito:
  `powershell -ExecutionPolicy Bypass -File .\kindle\serve.ps1` (o `python -m kindle_dashboard serve`
  se vuoi vedere l'output nel terminale).
- I messaggi del server finiscono in **`cache\server.log`**, compresi gli errori come *"porta 8787 non
  disponibile: chiudi l'istanza già in ascolto"*.
- `-Status` dice anche se il server è in ascolto e con quale PID.
- Per fermarlo senza disattivare l'avvio automatico:
  `Get-NetTCPConnection -LocalPort 8787 -State Listen | ForEach-Object { Stop-Process -Id $_.OwningProcess }`.

### Estensione KUAL

L'estensione in `kindle/extensions/dashboard/` è il modo in cui il Kindle mostra il pannello: la prima
voce avvia il ciclo nativo, le altre servono a capire perché non funziona. Voci, in ordine di menu:

| Voce | Cosa fa |
|---|---|
| Avvia pannello (ciclo RTC) | ciclo autonomo: scarica, disegna, chiede `/next`, sospende il device con l'RTC e aggiorna al risveglio; si ferma con **Ferma ciclo** |
| Ferma ciclo | ferma subito il ciclo (file `STOP` + `kill`) |
| Verifica server | scarica `/panel.png` con timeout 15 s e scrive esito, dimensione e «è davvero un PNG» in `/mnt/us/dashboard/dashboard.log` |
| Diagnostica | kernel, percorsi di `wget`/`eips`/`fbink`, batteria, URL e poi la verifica server |
| Inventario | sola lettura: `/etc/version`, `/proc`, `/sys`, presenza di `curl`/`file`/`rtcwake`, geometria da `eips -i`, stato Wi-Fi, batteria (da `capacity` oppure da `powerd_test -s`). Serve a capire cosa c'è su *questo* firmware |
| Mostra panel.png | disegna l'ultimo PNG scaricato: separa il problema del download da quello del rendering |
| Tieni schermo acceso | `lipc-set-prop com.lab126.powerd preventScreenSaver 1`: niente salvascherino mentre guardi il pannello. Il ciclo la imposta da solo **solo durante le attese lunghe da sveglio** (sospensione rinviata, batteria critica) e la azzera quando si addormenta con l'RTC: con la proprietà attiva `powerd` **ignora il tasto accensione**, quindi non va lasciata a 1 quando il ciclo dorme |
| Riattiva salvascherino | riporta la proprietà a `0` quando hai finito |
| Ciclo di ripiego (30s) | come il ciclo nativo ma **senza sospendere** il device: ridisegna ogni 30 s, utile quando l'RTC non è affidabile |
| Test immagini (eips) | disegna le varianti di formato di `cache\testimages` (grigi, 1 bit, RGB, palette, JPEG) senza fermare il framework |
| Test ciclo RTC (3 giri) | come Avvia pannello, ma si ferma da solo dopo 3 giri: fra due sospensioni la finestra per fermarlo è di pochi secondi |
| Test ciclo RTC (20 giri) | misura di autonomia: 20 giri da 90 s (~30 min) **con caricatore e USB staccata**; l'inventario riporta la batteria prima e dopo |
| Wi-Fi on | riaccende la radio e aspetta `CONNECTED` (timeout 60 s) |
| Wi-Fi off | spegne la radio Wi-Fi (`lipc-set-prop com.lab126.cmd wirelessEnable 0`) |
| Test Wi-Fi cycle | spegne e riaccende il Wi-Fi misurando il tempo per tornare a `CONNECTED` |
| RTC info (sola lettura) | `name`, `since_epoch` e `wakealarm` di `rtc0` e `rtc1` |
| RTC test arm (120s) | arma l'allarme a 120 s e lo rilegge, **senza** sospendere: prova che il driver accetta il valore |
| Suspend RTC (60s) | scrive `since_epoch+60` in `rtc1/wakealarm`, entra in standby e registra il risveglio (verificato: 61 s, uptime continuo) |
| Test RTC cycle (60s) | come sopra, in un comando solo |
| Resume check | registra che il device è risvegliato e lo stato del Wi-Fi |

Nessuna di queste voci ferma il framework. Le voci Wi-Fi e RTC cambiano lo stato del device, e solo
quando le scegli: la sospensione arma prima l'allarme RTC e, se la scrittura fallisce, non addormenta
nulla. Il ciclo nativo sospende il device a ogni giro con lo stesso meccanismo. Il recupero passa da
USB e `dashboard.log`, perché con la radio spenta SSH non risponde. Mentre il ciclo gira il pannello
copre l'interfaccia a ogni giro, quindi KUAL si raggiunge nella pausa fra due disegni; **Ferma ciclo**
è immediato. Le varianti di formato si generano con `python kindle\make_test_images.py` e si copiano
con `.\kindle\deploy.ps1 -TestImages`.

Con il pannello aperto nel browser il Kindle va in salvascherino dopo il timeout di inattività: usa
**Tieni schermo acceso** (vale fino al riavvio del device) e, se serve, aumenta il timeout schermo
nelle impostazioni. L'esito del comando finisce nel log, così si vede subito se il firmware lo accetta.

Come è stato verificato il ciclo nativo — e con quali limitazioni — è in
[docs/kindle4-investigation.md](docs/kindle4-investigation.md),
[docs/kindle4-wifi-suspend-investigation.md](docs/kindle4-wifi-suspend-investigation.md) e
[docs/kindle4-test-matrix.md](docs/kindle4-test-matrix.md).

## Comandi

| Comando | Cosa fa |
|---|---|
| `docker compose up -d` | avvia il server nel container (percorso principale) |
| `python -m kindle_dashboard render [-o preview.png]` | genera il PNG una volta |
| `python -m kindle_dashboard serve` | serve `/panel.png` (con `?h=`), `/panel.html`, `/health` e `/next` senza Docker (sviluppo) |
| `python -m kindle_dashboard resolve-station "Genova Brignole"` | trova lo `stop_id` |
| `.\kindle\deploy.ps1 [-DryRun] [-TestImages]` | copia l'estensione KUAL sul Kindle (con o senza le varianti di formato) |
| `python kindle\inspect_png.py <file>` | formato, dimensione, modo, profondità e interlace di un'immagine |
| `python kindle\make_test_images.py [--source panel.png]` | scheda di test con timestamp e varianti in `cache\testimages` |
| `python kindle\make_battery_panel.py` | genera l'avviso «Batteria scarica» (600x800, 8 bit) che `deploy.ps1` rigenera e copia sul device |

Tutti accettano `--config <file>` dopo il sottocomando; gli script `kindle\*.py` sono diagnostica
locale e non leggono `config.toml`.

## Troubleshooting

| Sintomo | Causa e rimedio |
|---|---|
| `fuso orario 'Europe/Rome' non disponibile` | manca `tzdata`: `python -m pip install tzdata` |
| Nel pannello compaiono quadratini al posto delle accentate o del segno di moltiplicazione | il font scelto non ha quei caratteri: succede dove non è installato nessun TTF, e Pillow usa un font incorporato incompleto | installa un font di sistema (su Debian/Ubuntu `fonts-liberation`, `fonts-dejavu-core` come riserva) oppure indica un `.ttf` in `[render] font` e `font_bold` |
| Nel container le righe finiscono con `…` (`REG 12…`, `SAB 18°/…`, `poco mosso`) mentre l'anteprima sul PC è integra | l'anteprima e il device misurano font diversi: le colonne, misurate con `font.getlength`, tagliano il testo | il PC non sta usando il TTF incluso nel pacchetto. Diagnosi: `python -c "from kindle_dashboard.render import fonts; print(fonts.load(19).path)"` deve stampare un percorso dentro `kindle_dashboard/render/fonts/`, non `C:\WINDOWS\Fonts\…`; se esce dal repo, reinstalla (`python -m pip install -e .`) o togli l'override in `[render] font`/`font_bold`. Se il PC è a posto, è il container a essere vecchio: `docker compose build` + `docker rm -f kindle-dashboard` + `docker compose up -d`. Per il confronto usa `python -m kindle_dashboard render -o preview.png` |
| Voglio cambiare o aggiornare il font del pannello | i TTF stanno nel repo (`kindle_dashboard/render/fonts/`), così PC e device usano lo stesso file | sostituisci `LiberationSans-Regular.ttf`/`LiberationSans-Bold.ttf` (e `OFL.txt` se cambi famiglia: la licenza deve viaggiare con i binari) e rifai **tutte** le misure: `python -m pytest -q`, `python -m kindle_dashboard render -o preview.png`, poi guarda il PNG. Per il container serve ricostruire **e** ricreare (`docker compose build` + `docker rm -f kindle-dashboard` + `docker compose up -d`) |
| Il Kindle non scarica nulla | verifica `http://<indirizzo>:8787/panel.png` dal PC, poi dallo stesso URL nel browser del Kindle; `.\kindle\deploy.ps1 -DryRun` stampa `HOST=`, `PORT=` e `REFRESH_SECONDS=` e prova `/health` |
| Dopo aver installato Docker o WSL il Kindle non raggiunge più il PC | `deploy.ps1` scriveva in `HOST=` il primo IPv4 dell'elenco, che ora è l'adattatore virtuale (`192.168.208.x`, senza gateway). Ora l'ordine è `[server] device_host`, poi l'IP della scheda della rotta di default, e `-HostAddress <ip-lan>` vince su tutto: rilancia `.\kindle\deploy.ps1` |
| L'IP del server cambia e il pannello smette di aggiornarsi | l'indirizzo è scritto in `HOST=` sul device: mettilo in `[server] device_host` con un IP **riservato dal router**, poi rilancia `.\kindle\deploy.ps1`. Il deploy prova `/health` e avvisa se il server non risponde |
| Il pannello resta fermo per ore, con l'ora vecchia | il ciclo è morto **dentro la sospensione**: l'ultima riga di `dashboard.log` è `suspend_rtc: sospensione...` senza `risvegliato` (o `cycle: sospensione N s` se la morte è arrivata prima di armarla), e non c'è autostart che lo rilanci. Se poco prima c'è `nessuna-interfaccia`, è il caso del 2026-12-15/19: `wlan0` sparito da sysfs e sonno armato lo stesso | riavvia il Kindle, apri KUAL e scegli **Avvia pannello (ciclo RTC)**. La riga `cycle: avvio (… ultima-riga=…)` dice da dove è ripartito; cerca `sospensione abortita` e `sospensione rinviata`, che sono i casi in cui il ciclo evita di dormire. I cicli si provano **con il caricatore e la USB staccata**: una sospensione armata con la USB inserita è una delle condizioni osservate prima dei blocchi |
| Nel log compaiono molti `sospensione rinviata (…)` | è la pre-flight che si rifiuta di dormire in stato non sicuro (interfaccia assente, link giù, ultimo giro fallito, sospensione appena abortita): il pannello continua ad aggiornarsi con un `sleep` | se dura a lungo controlla `batteria=` e `wifi_note()`. Con `Wi-Fi off` dal menu, **se la radio sparisce da sysfs**, il ciclo non sospende più: resta sveglio e lo scrive nel log — è una scelta, perché è l'unico stato in cui il sonno non è mai tornato |

| Dal browser del Kindle "impossibile connettersi" | la rete è classificata **Public** da Windows e la regola `Private` non si applica: lancia `kindle\allow-lan.ps1` come amministratore (riclassifica la rete e apre la porta). Se alterni 2.4/5 GHz, usa `-AnyProfile`: il profilo firewall è per SSID, quindi cambiando banda la regola `Private` smetterebbe di valere |
| Il Kindle non vede la rete Wi-Fi del PC | SSID a 5 GHz: il Kindle 4 ha solo radio 2.4 GHz, collegalo all'SSID 2.4 GHz dello stesso router (stessa subnet, senza "AP isolation") |
| PNG scaricato ma schermo bianco/nero | `eips` non ha disegnato: prova a mano sul device `eips -c` e poi `/usr/sbin/eips -f -g /mnt/us/dashboard/panel.png` (l'immagine deve essere 8 bit) e leggi `/mnt/us/dashboard/dashboard.log`, che riporta exit code e output sulla stessa riga |
| Il pannello si ferma da solo, con il **salvaschermo** a schermo | è lo standby autonomo di `powerd`, non il ciclo: sospende **senza allarme RTC**, quindi si rientra col tasto accensione e nel log c'è un buco **senza** `sospensione...`. Il ciclo ora chiede `preventScreenSaver=1` da solo (riga `preventScreenSaver=1 -> ok`); a mano resta la voce «Tieni schermo acceso» |
| Il pannello si ferma da solo, senza salvaschermo | estensione fermata o ciclo ucciso: rilancia da KUAL. Se il log finisce con `sospensione...` senza `risvegliato`, il device è morto dentro il sonno (vedi `.clinerules` §regola 35). Se il ciclo muore **da sveglio**, entro qualche minuto compare la schermata **«Pannello fermo»** (vedi riga sotto) |
| Compare **«Pannello fermo / Riavvia il Kindle»** | è il **guardiano**: il ciclo non dà più segni di vita (battito fermo in `/tmp/cycle.beat`, ultima riga del log utile a capire dove). Il guardiano ha già restituito il tasto accensione | tieni premuto il tasto accensione 20 s finché non si riavvia, poi dal menu **Avvia pannello (ciclo RTC)**. Nel log cerca l'ultima riga prima del silenzio: con `suspend_rtc: base=…` il blocco è nella scrittura dell'allarme, senza quella riga è prima (vedi `.clinerules` §regola 41) |
| Il menu di KUAL dell'estensione si apre **bianco** (nessuna voce) | KUAL legge `menu.json` da `/mnt/us`: con il bus di memoria in stallo quella lettura non torna, ed è lo stesso motivo per cui il ciclo può fermarsi | tieni premuto il tasto accensione 20 s per riavviare. Con il device sano, `inventory` → `processi_stato` mostra `state=` e `wchan=` dei processi del ciclo: è la prova di cosa si era bloccato |
| Il pannello è fermo e il **tasto accensione non risponde** | `preventScreenSaver=1` fa ignorare il pulsante a `powerd`: succede se il ciclo è morto mentre era in un'attesa lunga (o con la voce «Tieni schermo acceso» attiva). Il guardiano lo azzera, ma se è lui a non girare resta il reset | tieni premuto il tasto accensione 20 s. Dopo un riavvio la proprietà riparte da 0 |
| Il pannello sparisce e resta la **home con il menu**, e il Kindle va resettato | il ciclo è morto dormendo con il Wi-Fi **sparito** (`nessuna-interfaccia`: `wlan0` assente da sysfs), non solo spento; il 2026-12-15 e il 2026-12-19 è successo con la batteria quasi a terra | da questa versione `interfaces_present()` impedisce la sospensione in quello stato (`cycle: sospensione rinviata (nessuna interfaccia di rete…)`). Se lo rivedi **con questa versione**, leggi `batteria=` nella riga precedente: sotto il 2% il ciclo non scarica, non sospende e mostra `battery-low.png`; attacca il caricatore e riparte da solo |
| Compare l'avviso **«Batteria scarica»** invece del pannello | è il ciclo: batteria ≤ 2% e nessun caricatore collegato (`batteria: stato critica`). Non è un guasto | attacca il caricatore: al primo campione con `carica=Yes` tornano il pannello e la sospensione. Sotto il 10% la cadenza dirada a 900 s; l'avviso resta finché il livello non torna sopra il 10% (isteresi) |
| Il pannello mostra un'ora e il log un'altra | il log è datato dal **device**, il pannello dal **server**: il 2026-12-22 il device aveva un fuso avanti di un'ora con l'epoch corretto (pannello `06:46`, log `07:46`) | la voce di menu **Allinea orologio** legge `/time`, allinea il fuso e scrive lo scarto nel log; il ciclo lo fa da solo all'avvio e ogni 100 giri. Il device non ha NTP: lo scarto si legge nel log (`clock: ... scarto=...s`), non si deduce |
| Funziona anche con la regola assente | qualcos'altro sta aprendo la porta: vedi il comando sotto la tabella. Una regola `python.exe` su profilo `Public` è più larga di `kindle-dashboard PORT`, che apre una sola porta |
| Si vede ancora la versione vecchia del pannello | il server in ascolto è un'istanza precedente: `Get-NetTCPConnection -LocalPort 8787 -State Listen` e chiudi quel PID; in più ricarica la pagina (l'HTML referenzia `/panel.png?t=<timestamp>` per evitare la cache del browser) |
| `download fallito` nel log | server spento, `[server] device_host` sbagliato o IP cambiato (DHCP): avvia il server, controlla che `HOST=` nel device sia raggiungibile, riserva l'IP al server e rilancia il deploy. Se `check` da KUAL riesce mentre il ciclo fallisce, è la radio: dopo il risveglio il Wi-Fi non è subito pronto (il log ora scrive `wifi=…` e il ciclo aspetta e riprova da solo). Il ciclo tiene l'ultima immagine buona e dopo tre fallimenti allunga l'attesa fino a 30 min |
| Non vedo "Dashboard" in KUAL | `config.xml` deve dichiarare il menu con `<menus><menu type="json" dynamic="true">menu.json</menu></menus>`: senza quel blocco KUAL non elenca l'estensione (confronta con `extensions/koreader/config.xml`, che funziona). Dopo la copia riapri KUAL; se resta invisibile, riavvia il Kindle |
| Nel calendario vedo solo "URL pubblico" e "iframe" | il calendario non è tuo (lo sottoscrivi): Google non fornisce a chi lo sottoscrive l'indirizzo iCal. Chiedi al proprietario di passarti l'URL segreto o di rendere il calendario pubblico (allora vale `.../ical/<id>/public/basic.ics`), altrimenti serve l'API Google con OAuth |
| Calendario vuoto | `calendar.ics_url` mancante o URL revocato (Google lo rigenera) |
| La colonna della differenziata non compare | `[waste] ics_url` è vuoto: la sezione è spenta e il calendario resta a tutta larghezza |
| Differenziata tutta "niente" | il calendario pubblico copre solo un intervallo di date (Santa Marinella: 01/06/2026–31/12/2026) oppure `waste.ics_url` punta a un altro calendario |

Log del device: `/mnt/us/dashboard/dashboard.log`.

Per capire chi apre davvero la porta (Windows e non solo la regola del progetto):

```powershell
Get-NetFirewallApplicationFilter | Where-Object { $_.Program -like '*python*' } | Get-NetFirewallRule | Select-Object DisplayName,Profile,Direction
```

## Limiti noti

- Layout tarato su 600x800: altre risoluzioni scalano, ma non sono state provate sul campo.
- **Il disegno nativo dipende dal server acceso.** `eips` (in `/usr/sbin`) disegna PNG **a 8 bit** con
  il framework in esecuzione; il pannello è `L` 8 bit, cioè il formato giusto, e il `fbink` di KOReader
  resta senza supporto immagini (`Image=No`). **Non** serve fermare il framework: era proprio quello a
  produrre lo schermo bianco dei test vecchi. Il limite che resta è che il ciclo aggiorna il pannello
  solo se il server risponde: con il server spento tiene l'ultima immagine buona e allunga l'attesa,
  quindi quello a schermo può essere vecchio di ore. Prove e stato di ogni fase in
  [docs/kindle4-investigation.md](docs/kindle4-investigation.md),
  [docs/kindle4-wifi-suspend-investigation.md](docs/kindle4-wifi-suspend-investigation.md) e
  [docs/kindle4-test-matrix.md](docs/kindle4-test-matrix.md).
- Ricorrenze supportate: `FREQ` DAILY/WEEKLY/MONTHLY/YEARLY con `INTERVAL`, `COUNT`, `UNTIL` e
  `BYDAY` (solo settimanale). Altri `BY*` sono ignorati; un `TZID` sconosciuto ricade sul fuso del
  pannello.
- I treni arrivano da Transitous (MOTIS), servizio comunitario senza API key: se cambia, la sezione
  mostra i dati in cache. ViaggiaTreno non è utilizzabile da script (Akamai Bot Manager).
- Il ritardo è orario atteso meno programmato; i treni senza dati in tempo reale mostrano l'orario
  programmato.
- La destinazione mostrata è l'**etichetta commerciale** del treno (`tripTo`), non l'elenco delle
  fermate: su questa linea molte corse etichettate "Roma Termini" risultano fermare a Roma S.Pietro,
  Trastevere, Ostiense o Tuscolana. Con `trains.stop_details = true` quelle fermate compaiono su **una
  riga** sotto il treno: se non ci stanno si scartano prima quelle non elencate in
  `trains.stop_priority` (una richiesta HTTP per treno mostrato).
- Il ciclo nativo è verificato sul device (risvegli RTC di ~91 s con uptime continuo e due run da 20
  giri completati il 2026-11-15): restano da misurare la batteria prima/dopo di un run con download
  riusciti e il consumo della pagina aperta per ore. Prove e limitazioni:
  [docs/kindle4-test-matrix.md](docs/kindle4-test-matrix.md).

## Sviluppo

```powershell
python -m ruff check .
python -m pytest -q
```

I due comandi girano nel venv ([docs/venv.md](docs/venv.md)), che è l'ambiente di sviluppo, gate e
didattica. Il pannello invece gira nel container ([docs/docker.md](docs/docker.md)), il cui scopo è
l'esecuzione: l'immagine di produzione non contiene `tests/` né gli strumenti del gate.

Architettura, invarianti e come estendere il progetto: [AGENTS.md](AGENTS.md).
Percorso tecnico narrato (come funziona e perché, con i bug realmente incontrati):
[docs/technical-walkthrough.md](docs/technical-walkthrough.md).
