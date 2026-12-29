# Mappa tecnica — kindle-dashboard

> I vincoli operativi **non** sono qui: stanno in `.clinerules`.
> Questo file descrive architettura, invarianti e come intervenire senza romperli.

## Ambienti

- **Container = percorso principale**: `docker compose up -d` è come il pannello gira. L'immagine è
  il runtime di produzione: non contiene `tests/` e non installa `pytest`/`ruff`.
- **Venv = sviluppo, gate e didattica**: `python -m pip install -e ".[dev]"`, poi
  `python -m ruff check .` e `python -m pytest -q`; serve anche per anteprime e CLI senza Docker.
- Il gate resta nel venv (`.clinerules` §Workflow): non piegare l'immagine di produzione a fare da
  ambiente di test. Dettagli: `docs/docker.md` e `docs/venv.md`.

## Architettura

Flusso unidirezionale, nessun ciclo:

```
config.toml -> collect() -> PanelData -> render_panel() -> PNG / HTTP
                   ^
      sources/* (fetch_payload -> parse) + Cache (fallback)
```

| Modulo | Responsabilità | Non deve fare |
|---|---|---|
| `config.py` | leggere/validare il TOML, risolvere i percorsi | chiamare la rete |
| `schedule.py` | decidere fascia giorno/notte e intervallo (con clamp al confine) | leggere config o disegnare |
| `collect.py` | orchestra le tre sezioni, gestisce cache e `Sync` | disegnare |
| `sources/*` | `fetch_payload` (solo rete) + `parse` (solo trasformazione); `weather`, `marine`, `calendar`, `waste`, `trains` | formattare per lo schermo |
| `sources/values.py` | lettura tollerante dei valori JSON opzionali (`optional_float`, `series_int`, …) | contenere logica di dominio |
| `cache.py` | persistere l'ultimo payload buono | contenere modelli |
| `model.py` | dataclass immutabili | importare Pillow |
| `render/*` | disegnare `PanelData` | fare I/O di rete |
| `server.py` | HTTP: `/panel.png` (con `?h=`), `/panel.html`, `/health`, `/next` (secondi al prossimo giro) + riuso breve dei dati raccolti | contenere layout |
| `__main__.py` | CLI sottile | logica di dominio |

### Invarianti

1. **`fetch_payload` e `parse` restano separati** in ogni sorgente: è ciò che permette di salvare il
   payload grezzo in cache e ri-analizzarlo quando la fonte cade. Non unirli.
2. **Ogni sezione è indipendente**: un errore su una fonte non impedisce il disegno delle altre. Il
   fallimento si rappresenta con `Sync(error=..., stale=...)`, non con un'eccezione che risale.
3. **Tutti gli orari sono aware e nel fuso di `config.weather.timezone`**; `ZoneInfo` si crea solo in
   `timezone_utils.zone()`.
4. **L'ora mostrata è quella del PC** (baked nel PNG): il clock del Kindle non viene mai letto. Il
   device però ha un orologio suo, che nessuno sincronizza: il 2026-12-22 mostrava un'ora in più
   (fuso UTC+2 invece di UTC+1) con l'epoch corretto, quindi il log diceva 07:46 dove il pannello
   mostrava 06:46. Il ciclo non usa mai l'ora del device per decidere (solo differenze di tempo), ma
   `sync_clock()` allinea la **visualizzazione** del log al server con `/time` (epoch, offset, istante
   formattato) ed esporta `TZ` per il processo; `date -s` si applica solo se è l'**epoch** a scartare
   oltre `CLOCK_SKEW_LIMIT` (60 s), mai per compensare un fuso sbagliato. Lo scarto è loggato in
   `clock: device=… server=… scarto=…s` all'avvio e ogni 100 giri (cambio d'ora).
5. **Il renderer produce un'immagine "L"** alla risoluzione richiesta e non ridimensiona: il device
   non deve scalare nulla. Il server usa `panel.width/height`, che è la tela del framebuffer
   (600x800) **per tutti**: browser e device ricevono la stessa immagine e il browser la scala via
   CSS, così l'anteprima non può nascondere un troncamento che il device mostra. `?h=` (200-1600,
   validato) resta per client con altre altezze, e `?h=720` per il browser del K4, che non supporta
   `max-height:100vh` e a 800 lascerebbe gli ultimi 80 px (treni e footer) sotto la barra.
   Corollario imparato il 2026-12-03: **il font scala con l'altezza ma la larghezza no**, quindi due
   altezze diverse non sono due rese equivalenti — a 720 la stessa riga aveva ~11% di spazio in più e
   la direzione del vento entrava dove a 800 cadeva.
6. **Le larghezze di colonna si misurano con `font.getlength`**, mai con pixel fissi.
7. **L'intervallo di aggiornamento si calcola solo in `schedule.py`**: fascia corrente e clamp al
   prossimo cambio. Server e renderer leggono quel risultato, non lo ricalcolano. La stessa regola
   vale per la fascia notturna che decide `NOTTE` al posto dell'orologio: `is_night()` sta lì,
   `collect()` la applica ai dati raccolti e il server la **ricalcola all'istante del render** (i
   dati possono essere più vecchi di un'ora, l'orologio no); `python -m kindle_dashboard render`
   legge il valore di `collect()`, così anteprima e PNG servito mostrano la stessa cosa.
8. **Il vento è in nodi** (`wind_speed_unit=kn`): modello, header e striscia usano la stessa unità e
   nessuno converte nel renderer. La direzione si scrive a 16 settori (`NNE`) ed è **obbligatoria**:
   sulla riga del vento cede il nome tradizionale (`· Levante-Scirocco`), non la sigla. Il nome
   viene da `layout.wind_name()`, che usa lo stesso indice a 16 settori di `compass()`: gli
   intermedi sono composti dai due venti principali nell'ordine delle lettere della sigla
   (`OSO` = Ponente-Libeccio, `NNO` = Tramontana-Maestrale), così sigla e nome non possono
   divergere e si legge subito a quale punto cardinale il nome è legato. Il mare viene dalle
   coordinate di `[location]`, non da una sezione con coordinate proprie, e la sua
   classificazione (forza Douglas, parola, glifo) è una tabella sola in `sources/marine.py`.
   I gradi sono quelli ufficiali (0-9, soglie 0,10 / 0,50 / 1,25 / 2,50 / 4 / 6 / 9 / 14 m) e si
   classificano sull'altezza **del dato**, non su quella arrotondata: le prime fasce sono larghe
   10 e 40 cm, quindi un `round` renderebbe irraggiungibile «quasi calmo» e sposterebbe 5 cm per
   fascia nel grado superiore. Gli estremi stanno fuori tabella: «calmo» fino a 2 cm inclusi (il
   modello non scende sotto 0,02 m, quindi il suo fondo scala è lo «0 m» della tabella) e
   «tempestoso» oltre 14 m. L'arrotondamento resta nella sola stampa, e sotto i 10 cm
   `height_label` mostra i centimetri (`8cm`) perché il modello lavora a passi da 2 cm.
9. **Le righe miste testo+icona passano da `_draw_inline`**: i pezzi sono `_Segment` con `required`
   falso quando possono cedere (temperatura dell'acqua, nome del vento, frecce di alba/tramonto).
   Larghezze sempre da `font.getlength`, mai pixel scelti a occhio, e le icone si allineano al
   **centro dell'inchiostro** del testo via `_icon_top`, non al bordo del riquadro del font. Le
   righe 5 e 6 dell'intestazione sono a due colonne dentro `_draw_balanced_row`: il blocco destro si
   misura per primo (è allineato al bordo) e quello sinistro riceve lo spazio che resta.
10. **La riga dei dettagli del meteo (umidità, pioggia, percepita) usa `detail_font`**, non
   `small_font`: è nello slack sotto la temperatura grande, dove i 16 px degli elenchi si leggevano
   male, mentre `small_font` resta per footer, fermate e striscia mare. Il cedimento è deciso in
   `_draw_now_details` **a coppie intere** — prima la percepita, poi la pioggia — perché lasciarlo ai
   singoli `required` lascerebbe un'icona senza numero. L'umidità è opzionale (`optional_int`), così
   una cache scritta prima del campo resta disegnabile.
11. **Le icone hanno due toni**: nero per l'elemento principale, `_PALE` (`#8c8c8c`, metà scala
   dell'immagine in grigi) per quello che sta **dietro** — il sole coperto di `partly` (con i raggi) e
   la calotta di sole *senza raggi* di `cloud`/`rain`/`drizzle`/`snow` (via `_cloud_with_sun`), il
   lampo di `storm`, le righe di `fog`. Serve a separare due forme che si toccano senza contorni, che a
   20 px mangerebbero il disegno; altrove i glifi restano pieni e neri, perché un grigio debole su
   e-ink sparisce. Non è un'ombra decorativa né un secondo elemento: il secondo tono va sul pezzo che
   nella sagoma originale sta dietro, altrimenti si leggono due soli nello stesso glifo. Le icone dei
   titoli (`_column_title(..., icon=...)`) passano da `_title_icon`, che restituisce `(0, 0)` quando il
   titolo con `· agg. HH:MM` non ci starebbe: l'icona è decorazione e cede **prima del testo**, che
   porta l'informazione. I glifi di sezione (`calendar`, `waste`, `train`) seguono la geometria di
   Bootstrap Icons (MIT) tradotta in primitive — corpo pieno e ritagli bianchi, nessun asset esterno.
12. **Il font del pannello viaggia con il pannello**: `kindle_dashboard/render/fonts/` contiene
   `LiberationSans-Regular.ttf` e `LiberationSans-Bold.ttf` (i TTF di Debian `fonts-liberation`, che il
   container usa da sempre) più `OFL.txt`, la licenza **SIL OFL 1.1** che va ridistribuita accanto ai
   binari: il font non si rinomina e non si vende da solo. `fonts.shipped_font()` è la prima scelta di
   `load()`, `[tool.setuptools.package-data]` la porta nel pacchetto e `.ttf binary` in `.gitattributes`
   impedisce a git di normalizzare un binario. Il motivo è la misura, non l'estetica: le colonne si
   dimensionano con `font.getlength`, quindi anteprima e device devono usare **lo stesso file**. Con
   Liberation solo di sistema il PC sceglieva il Segoe UI Semibold — 89 px su `REG 12519` contro 102 px
   — e l'anteprima mostrava righe integre che il Kindle troncava; con un font più largo (DejaVu Sans
   Bold, ~1,30x) succedeva l'opposto, `REG 12…` e `SAB 18°/…` nel container.
   I ripieghi restano, in quest'ordine: override `[render] font`/`font_bold`, TTF incluso, ricerca di
   sistema (`font_directories()` su Windows `%WINDIR%\Fonts`, macOS, Linux
   `/usr/share/fonts/truetype/{dejavu,liberation,noto}` più `/usr/share/fonts/TTF` e
   `/usr/local/share/fonts`). Nella ricerca l'ordine è **per nome e poi per cartella** (con il ciclo
   cartella-major la prima cartella di `font_directories()`, `dejavu` su Debian, vinceva su tutto), e
   il primo nome è `LiberationSans-*`, lo stesso del file spedito: se i dati del pacchetto mancassero,
   il ripiego prenderebbe lo stesso font. `REQUIRED_GLYPHS` (`°·…×àèéìòù`) è il minimo che il font
   deve coprire e `missing_glyphs()` lo verifica confrontando il bounding box di ogni carattere con
   quello di U+E000, che Pillow disegna sempre uguale (senza questo controllo un container senza TTF
   stampava quadrati al posto delle accentate). `tests/test_fonts.py` tiene fermi l'esistenza e la
   licenza del file spedito, che `load()` usi quello e l'ordine dei ripieghi. Cambiare font cambia tutte
   le misure, quindi le regole di cedimento non vanno allentate «perché tanto il font è quello».
13. **L'indirizzo con cui il device raggiunge il server è configurazione, non un IP incollato**: sta in
   `[server] device_host` e `deploy.ps1` lo rende in `HOST=`. Il ripiego (IP della scheda della rotta di
   default) esiste solo per il primo avvio, ed è pericoloso su una macchina che non è il server: il
   pannello gira su `192.168.1.187`, il PC di sviluppo è `192.168.1.14`. Con `HOST=192.168.1.14` il
   device ha passato giorni su un'immagine vecchia, e il log diceva soltanto `download fallito`.
   `deploy.ps1` ora prova `http://<host>:<port>/health` prima di scrivere, anche in `-DryRun`.
14. **Un ciclo "verde" può non aver aggiornato niente**: i venti giri del 2026-11-25 sono finiti con
   «raggiunto il limite di 20 giri» avendo avuto **venti `download fallito`**, cioè con la sospensione
   RTC provata e il pannello mai aggiornato (e cadenza di ripiego a 30 s perché anche `/next` taceva).
   Prima di dichiarare riuscito un ciclo si contano i download riusciti nel log, e il ciclo ora conta i
   fallimenti, allunga l'attesa (300 → 600 → 1200 → 1800 s) e usa `[panel] refresh_seconds` come
   cadenza di ripiego invece di `LOOP_SECONDS`.
15. **La sospensione è l'unica operazione che può non tornare, quindi ha una pre-flight e una misura.**
   Il 2026-12-01 (09:00) e il 2026-12-02 (08:15) l'ultima riga del log è `suspend_rtc: sospensione...`
   senza `risvegliato`: device giù 6h51m e 15h, pannello congelato, recupero solo con un riavvio. Le due
   morti avevano un giro precedente non sano, e **26 sospensioni su 26** armate con `wlan0=down/0` sono
   rientrate dopo 10 s invece che dopo 90: è lo stato in cui l'ar6k sta ricaricando il firmware. Perciò
   `suspend_preflight()` è l'unica porta d'ingresso alla sospensione nel ciclo (esito dell'ultimo giro,
   sospensione precedente abortita, link da sysfs con quiete di 5 s) e `suspend_rtc` logga **durata reale
   contro richiesta**. Il ciclo distingue i tre esiti di `update_panel` (0 fresco, 1 server, 2 radio) e il
   backoff **estende** la cadenza invece di sostituirla. Non esiste autostart: dopo un riavvio il ciclo
   riparte solo dal menu, e per questo la riga `cycle: avvio (… ultima-riga=…)` è la prova che la volta
   prima si era morti dentro la sospensione. Dal 2026-12-03 l'invariante ha due gambe in più: **nessun sonno
   deve restare senza allarme** (`arm_fallback` ri-arma l'RTC a 120 s dopo ogni risveglio, così un sonno non
   nostro rientra entro due minuti invece che entro ore) e **`powerd` non deve decidere lui**
   (`preventScreenSaver` a 1 solo durante le attese lunghe sveglie — `sleep` di rinvio e
   `critical_wait` — e a 0 mentre si dorme con l'RTC: con quella proprietà `powerd` ignora la propria
   richiesta di sospensione, ma tenerla a 1 sempre significa che a ciclo morto il **tasto accensione è
   ignorato** e l'unica uscita è il reset lungo, come il 2026-12-29). La spia è la riga
   `sonno non armato dal ciclo di Ns`, misurata come parete meno `/proc/uptime`.

16. **La batteria è un dato operativo e l'interfaccia di rete è una condizione, non una nota.** Il gauge
   del K4 si ferma a 0% e il device continua (213 campioni a 0% in due giorni nel log del 2026-12-19),
   quindi `log_battery` non si limita a scrivere: scompone il campione in `battery_level`/`battery_charging`,
   ne ricava `battery_state` (`ok`/`bassa`/`critica`/`carica`/`sconosciuta`) e lo logga **solo sulle
   transizioni**. Sotto `BATTERY_LOW` (10%) la cadenza non scende sotto 900 s (anche per `sconosciuta`,
   che non vale `ok`: su un dato mancante non si decide, ma non si risveglia il device ogni 90 s come
   se il livello fosse noto e alto); sotto `BATTERY_CRITICAL` (2%) il ciclo **non scarica, non sospende**
   e disegna `battery-low.png` — **prima** dell'attesa di `critical_wait`, non dopo: il 2026-12-22 la
   transizione è scattata alle 06:46 e il primo tentativo di avviso è arrivato alle 07:16, mezz'ora di
   pannello vecchio proprio quando serviva l'avviso. `critica` ha **isteresi**: si esce solo con
   `carica=Yes` o sopra `BATTERY_LOW`, come promette il testo del PNG; senza isteresi un campione a 3%
   dichiarava `bassa` e faceva ripartire la sospensione con la batteria a terra. Il PNG (600x800, modo
   `L`, generato da `kindle/make_battery_panel.py`) è copiato da `deploy.ps1` in
   `<kindle>:\extensions\dashboard\`, che è **la stessa** cartella che il ciclo legge via
   `EXTENSION_DIR`: il 2026-12-22 lo cercava in `$WORK_DIR` e scriveva `avviso batteria ... assente`
   24 volte al giorno con il file a un percorso di distanza. Il PNG è statico e non porta un'ora:
   quella del deploy resterebbe a schermo per giorni.
   In parallelo `interfaces_present()` è la condizione che mancava al pre-flight: **`wlan0` assente da
   sysfs** (driver ar6k/MMC staccato) ha preceduto entrambe le morti del 2026-12-15 e del 2026-12-19,
   mentre `wlan0=down/0` è rientrato 4 volte su 4; senza interfaccia si usa `sleep`. Il log si tronca
   anche dentro il ciclo (`rounds % 100`) con tetto **20000** righe (coda 10000): con 1000 righe e
   cinque-sei righe per giro la storia copriva meno di quattro ore, e la mattina del 22/12 era già
   stata tagliata quando si è andati a leggerla.

   stata tagliata quando si è andati a leggerla.

17. **L'I/O che può dormire non tocca il ciclo: sentinella, non `wait`.** Il 2026-12-29 il log finisce con
   `cycle: sospensione 3600 s` e per 13 ore non aggiunge una riga: mancano `sospensione rinviata`,
   `sospendo comunque`, ogni `suspend_rtc: base=` e ogni errore, quindi il ciclo è morto fra quel log e
   l'armamento dell'allarme, sopra una lettura o scrittura di `rtc1` (I²C del PMIC) o del link. Il device
   è rimasto **sveglio** (nessun `echo mem`), pannello fermo alle 01:04 e batteria in discesa; il tasto
   accensione era ignorato da `preventScreenSaver=1` e il menu KUAL dell'estensione si apriva **bianco**
   (legge `menu.json` da `/mnt/us`: lo stesso bus). Da qui: `io_read`/`io_write` (figlio + sentinella in
   `/tmp` + tetto) per sysfs e per il nodo RTC; `lipc_get`/`lipc_set` con la sentinella invece di
   `sleep` + `kill -9` + `wait`; `report` protetto, così nessuna voce di menu (`inventory`, `diag`,
   `eips -i`, `ip link`, `powerd_test`) può restare appesa; `eips_guarded` per ogni disegno, `show` e
   `images` compresi; `battery_percent` che passa da `battery_sample`. `link_up` ha **tre** esiti (0 su,
   1 giù, 2 sysfs muto) e "non lo so" non autorizza a dormire: `suspend_preflight` rinvia con `sleep`,
   `update_panel` torna 2. `suspend_rtc` scrive `base=… wakealarm=…` **prima** delle scritture (punto di
   non ritorno leggibile) e non arma nulla se `since_epoch` non si legge. `stop` conserva `dashboard.pid`
   se dopo il `kill` il processo è ancora vivo: un secondo ciclo sopra un orfano in D state che si
   sblocca = due cicli che si contendono framebuffer e sospensione.

18. **Un ciclo morto non può disegnare il proprio avviso: c'è un guardiano.** `start_cycle` lancia accanto
   al ciclo un secondo processo (`guard`, pid in `dashboard.guard.pid`) che ogni 30 s confronta parete e
   `/proc/uptime` (che sul K4 **non** conta il tempo sospeso) e legge un battito in `/tmp` (tmpfs, nessun
   bus): `heartbeat` scrive `date +%s` e lo stato (`awake`, `waiting:N` prima di `sleep` e `critical_wait`,
   `sleeping:N` prima di `suspend_rtc`, `done` all'uscita). Se il battito è più vecchio di attesa + 300 s
   **e** il device è rimasto sveglio, il guardiano azzera `preventScreenSaver` (tasto libero), disegna
   `cycle-stuck.png` («Pannello fermo / Riavvia il Kindle», con l'istruzione per 20 s sul pulsante) ed
   esce. Il PNG lo genera `kindle/make_battery_panel.py` insieme a `battery-low.png`; una copia in `/tmp`
   è fatta all'avvio del ciclo, perché se è il bus MMC a bloccarsi anche il PNG sul FAT non si legge — ed
   è lo stesso motivo per cui il menu KUAL era bianco. `stop_loop` ferma guardiano e ciclo. Il guardiano
   non legge niente che possa dormire: solo `/tmp` e `/proc`.

### Configurazione

TOML con sezioni `panel`, `location`, `weather`, `sea`, `calendar`, `waste`, `trains`, `render`,
`server`, `schedule`, `cache`. `load_config()` restituisce dataclass immutabili; un valore non valido
produce `ConfigError` con il nome della sezione coinvolta. `calendar.ics_url` può arrivare da
`KDASH_ICS_URL` solo se il file non lo specifica. Una **sezione assente** disattiva la relativa parte
del pannello e non è un errore (`[location]` compresa); una **chiave** invece è validata: `_SECTION_KEYS`
elenca quelle ammesse per sezione, quindi una chiave sconosciuta o scritta nella sezione sbagliata
(`night_start` dentro `[server]`) fa fallire il caricamento indicando dove va. `tests/test_config.py`
tiene allineati `_SECTION_KEYS`, le dataclass, `config.example.toml` (che carica davvero) e la tabella
in `README.md`.

## Come estendere

### Nuova fonte dati
1. `sources/<nome>.py`: `fetch_payload(...)` (usa `sources/http.get_json`/`get_text`) e
   `parse(payload, ...)` che restituisce dataclass di `model.py` o lancia `SourceError`. Per i campi
   opzionali usa gli helper di `sources/values.py`: una cache scritta prima di un campo nuovo deve
   restare ri-analizzabile.
2. Modello in `model.py` (frozen) + campo in `PanelData` e relativo `Sync`.
3. Sezione TOML in `config.py` (dataclass + helper `_str`/`_int`/`_number`) e in `config.example.toml`.
4. `collect.py`: `_<nome>(config, cache, moment)` sul modello di `_weather` (fetch → store → parse,
   `except SourceError` → cache), poi valorizza `PanelData`.
5. Blocco di disegno in `render/panel.py` e chiamata dentro `render_panel`.
6. `tests/test_<nome>.py` con fixture registrata.

### Nuovo blocco nel pannello
1. `_draw_<blocco>(draw, style, data, y) -> int` in `render/panel.py`.
2. Usa `style.px()` per le misure e `fit_text()` per i testi: righe e larghezze dai font. Per una
   riga mista testo+icona usa `_draw_inline` con segmenti `_Segment` (`required=False` sui pezzi che
   possono cedere): il troncamento vive lì e non va duplicato.
3. Rispetta il budget verticale (`_TITLE_ROW_PX` per il titolo, costante di riga dedicata): il blocco
   treni è **ancorato** al fondo (`footer_top - _trains_height`) e l'agenda riceve lo spazio che
   resta, così i treni non restano a metà pagina quando gli eventi sono pochi. Una sezione che si
   riconosce dalle icone può fare a meno del titolo e usare `_section_rule` (solo separatore): la
   striscia meteo lo fa e guadagna una riga.
4. Aggiorna `tests/test_render.py`, rigenera `preview.png` per la verifica visiva e — se il layout
   cambia in modo visibile — anche `docs/preview.png`, quello del README, con
   `python docs/make_preview.py` (dati inventati, vedi la tabella dei file).
5. Il blocco agenda (`_draw_agenda`) ha due colonne solo quando `PanelData.waste` non è `None`: le
   larghezze vengono da `_EVENTS_SHARE` e `_COLUMN_GUTTER_PX`, non da pixel scelti a occhio.
6. **Il riassunto di un evento va a capo su due righe** (`layout.wrap_text`, passo
   `_CALENDAR_LINE_PX`) ma solo con lo spazio che avanza: `_draw_events` conta prima quanti eventi
   stanno su una riga sola (`room // row`) e riserva una riga a ciascuno, poi concede la seconda
   riga solo a chi ci sta dentro il margine. La regola non è cosmetica: senza prenotazione un evento
   lungo si prende lo spazio del successivo e lo fa sparire, che è peggio dell'ellissi che si voleva
   evitare. `wrap_text(text, font, width, lines=1)` è il ritorno all'ellissi quando non c'è spazio.

### Nuovo comando CLI
1. `commands.add_parser(..., parents=[common])` in `_build_parser()` (il parent fornisce `--config`).
2. `_cmd_<nome>(args) -> int` con `set_defaults(handler=...)`; errori utente su stderr e exit code
   diverso da zero.

### Nuova opzione di configurazione
Aggiungila alla dataclass, all'elenco `_SECTION_KEYS`, a `config.example.toml` e alla tabella in
`README.md`: le quattro cose devono restare allineate. Se la dimentichi in `_SECTION_KEYS` il
caricamento la rifiuta (e il test sull'esempio se ne accorge subito), se la dimentichi nell'esempio
`test_example_config_is_valid_and_shows_every_feature` fallisce.

## Test e verifica

| Comando | Cosa copre |
|---|---|
| `python -m pytest -q` | parsing, ricorrenze ICS, raccolta differenziata, mare (scala Douglas), config, pianificazione giorno/notte, cache, render, HTTP, allineamento menu/comandi del device |
| `python -m ruff check .` | stile (line-length 110, regole E/F/I/UP/B/SIM/RUF) |
| `python -m kindle_dashboard render -o preview.png` | verifica visiva reale |

- Fixture in `tests/fixtures/`; `conftest.py` espone `read_fixture`, `load_json`, `rome`.
- Isolamento obbligatorio: `monkeypatch` di `fetch_payload`/`get_json`, `tmp_path` per la cache,
  `FakeService` + `build_server()` per l'HTTP. Niente rete, niente filesystem utente, niente `G:\`.
- I test del renderer asseriscono dimensioni, mode e contenuto: niente snapshot fragili sui pixel.
- Il gate si esegue nel **venv**: il container di produzione non contiene `tests/` (escluso da
  `.dockerignore`) e non installa `pytest`. `docker compose run --rm dashboard pytest` non è un
  comando valido: l'`ENTRYPOINT` è la CLI (`python -m kindle_dashboard`). Vedi `docs/docker.md`.

## Verifiche sul device (aggiornato alle prove reali)

Confermato su un Kindle 4 (`Linux kindle 2.6.31-rt11-lab126`, FBInk lo identifica come
`Tequila on Yoshi`):

- `wget` presente (`/usr/bin/wget`): il download del PNG funziona.
- `eips` esiste in **`/usr/sbin/eips`** e **disegna**, purché l'immagine sia **8 bit** e il framework
  resti avviato: `test_l.png` (L 8 bit) e `test.jpg` → `exit=0` e visibili; `test_rgb.png` → `exit=0`
  ma deformata; `test_1.png` e `test_p.png` → `eips: paint_image> cannot open "…":8bit only`. Il
  pannello è `L` 8 bit, quindi il formato giusto. Il vecchio «schermo bianco con exit 0» era un test
  falsato dal framework fermato.
- il `fbink` incluso in KOReader è **MINIMAL**: `[FBInk] Image support is disabled in this FBInk
  build!`, e la stringa `Image support is disabled` è compilata **dentro** `koreader/fbink`
  (offset 278.700 del binario). Non è un errore di sintassi nostro: `fbink -v` stampa
  `FBInk 92e1270 for Kindle [Draw=Yes, Bitmap=Yes, …, Image=No, …]`.
- firmware: `System Software Version: 001-H303_yoshi-354363`, build `Thu May 30 11:05:42 UTC 2019`
  (`/etc/version`); kernel `2.6.31-rt11-lab126`, 256 MB di RAM.
- framebuffer: **600x800, 8 bpp, `grayscale: 1`, formato `Y8`** (`eips -i` e `fbink -v`): è lo
  stesso formato del PNG del pannello, quindi il formato non è mai stato la causa.
- shell: **BusyBox 1.7.2 (2019-05-30)** senza `command -v`, senza `grep -E` e senza `wget -T`;
  `curl`, `file`, `ip`, `ifconfig`, `rtcwake`, `powerd_test` e `od` sono assenti.
- il framework **ridisegna quando KUAL esce**: `eips` disegna, ma l'immagine viene coperta. Un ciclo
  in background la riprende al giro successivo e **sopravvive all'uscita** (verificato: 9 disegni in
  2m17s); pid verificato con `kill -0`, stop immediato con `kill`. Ora il ciclo **scarica**
  `/panel.png` a ogni giro e sostituisce l'immagine solo se il file è davvero un PNG (dimensione +
  firma), così un errore di rete non cancella l'ultimo pannello buono. Il pannello copre KUAL mentre
  è a schermo, quindi l'interfaccia si usa nella pausa fra due disegni. Dopo l'uscita da KUAL la home
  ridisegna menu e minibar per qualche secondo: il ciclo fa **3 disegni ravvicinati (5 s)** di
  warm-up prima della cadenza normale.
- `/etc/init.d/framework stop` libera lo schermo ma porta a **schermo bianco, unità USB non più
  esposta e riavvio** del device, e **falsa i test** di disegno: non è una strada percorribile qui.
- KUAL elenca l'estensione solo se `config.xml` contiene
  `<menus><menu type="json" dynamic="true">menu.json</menu></menus>`.
- il mount USB basta per leggere `/mnt/us` **e** `dashboard.log` anche con il framework avviato:
  prima di aggiungere un esperimento si legge il log, non si ricomincia da capo.
- **risveglio RTC**: `powerd` non ha proprietà RTC (nove nomi rifiutati), `rtc0` (`mxc_rtc`) non ha
  `wakealarm`, `rtc1` (`pmic_rtc`) sì ma conta dall'accensione: si scrive `since_epoch + N` e si
  sospende con `echo mem > /sys/power/state`. La rilettura di `wakealarm` è vuota (driver) ma
  l'allarme è armato: verificato **61 s con uptime continuo** (ripresa, non riavvio).
- `powerd_test`: lo stato si legge con **`-s`**; **`-h` non è help** ma «power button held» e spegne
  lo schermo. `powerd` entra da solo in standby dopo ~600 s di inattività dell'utente (`Active` →
  `Screen Saver` → `Ready to suspend`), e **quello standby non arma l'RTC**: l'unica sveglia resta il
  tasto accensione, ed è così che il pannello è rimasto fermo 70, 40 e 45 minuti il 2026-12-03 (salvaschermo
  a schermo, `dmesg` con `TimeSuspended=4213`/`2678`). `preventScreenSaver=1` fa *ignorare* a `powerd` la
  propria richiesta di sospensione, quindi il ciclo la imposta all'avvio in fire-and-forget; in più
  `arm_fallback` ri-arma l'RTC a 120 s dopo ogni risveglio. `-s` stampa anche la batteria: è il ripiego di
  `battery_percent` quando `/sys/class/power_supply/*/capacity` non c'è.
- **ciclo autonomo**: `cycle` disegna, chiede `/next` al server (cadenza giorno/notte), sospende con
  l'RTC e al risveglio riscarica. Lo stop è lo stesso di `loop` (file STOP + `kill`), quindi uccide
  il processo prima che si addormenti e non lascia il device sospeso. Verificato su 3 giri: risvegli
  a 92/91/91 s, uptime continuo e **Wi-Fi ancora associato** (nessun `wifi_off` necessario). Due
  `cycle 20` completi il 2026-11-15 (15:27–16:05 e 21:34–22:12) con risvegli ~91 s e uptime continuo;
  un terzo tentativo si è invece **interrotto al giro 14 con un riavvio** (`dmesg`: `wdog: Abnormal
  reset detected`, `rtc1 since_epoch` ripartito) con il Kindle attaccato alla USB del PC. I test dei
  cicli vanno fatti con il caricatore e la USB staccata, leggendo il log solo alla fine.
- **venti giri non bastano se il device non chiama il server giusto**: i run del 2026-11-24/25 sono
  arrivati in fondo (`cycle: raggiunto il limite di 20 giri`) con **venti `download fallito`** e
  `sospensione 30 s` perché `HOST=` puntava al PC di sviluppo invece che al server (e anche `/next`
  taceva): hanno provato la sospensione, non il pannello. Da lì il conteggio dei fallimenti nel ciclo e
  il backoff fino a 1800 s.
- **trentuno risvegli di fila senza un download** (2026-12-01): il ciclo girava, sospendeva e si
  risvegliava con uptime continuo, ma dalle 15:54 alle 18:26 (ora del PC) ogni giro registrava
  `download fallito` — **31 di fila**, backoff fino a 1800 s e immagine ferma alle 14:53. Non era il
  server (`/health` e `/panel.png` rispondevano da un altro PC proprio mentre il device falliva) né
  `HOST=` (corretto: `192.168.1.187`). La differenza era nel **tempo**: i download riusciti arrivavano
  6-7 s dopo il risveglio, quelli falliti in 0-3 s. Dopo `echo mem` la radio non è ancora in grado di
  passare traffico e il `wget` del K4 non riprova, quindi il ciclo contava un fallimento e risospendeva
  prima che il Wi-Fi fosse tornato. Ora `update_panel` logga `wifi=$(wifi_state)` nella riga del
  fallimento, aspetta `CONNECTED` (`wait_wifi 15`), riprova e — se serve — chiama `wifi_on` e riprova
  ancora: il fallimento si conta solo se anche il recupero fallisce. Il `check` manuale delle 19:29 è
  riuscito (35.9 KB) ed è la prova che device e rete erano sani: un `check` che passa mentre il ciclo
  fallisce è la firma di questo caso. Il fix ha funzionato (5 recuperi in 45 minuti, con `wifi=PENDING` e
  `wifi=READY`) ma ha scoperto il difetto successivo: alle 20:31 `wifi_on` è rimasto appeso **23 minuti**
  dentro `lipc-get-prop` (nessun timeout), con il device sveglio e nessuna riga nel log fino allo stop
  manuale. Ora ogni chiamata `lipc` passa da `lipc_get`/`lipc_set` con watchdog (3 s in lettura, 10 s in
  scrittura) e l'attesa del Wi-Fi è di 20 s. La sera stessa, però, il ciclo si è fermato di nuovo due
  volte **dentro `wait_wifi`**: buchi di 11m40s e 30m32s fra una `lipc-get-prop` e la successiva, con
  `rc=1` e non `137`. `kill -9` non libera un processo in **D state**, quindi il watchdog non basta: LIPC
  è uscita dal percorso del ciclo. Ora `update_panel` riprova solo con attese crescenti
  (`for attempt in 0 5 15`, tetto ~65 s per giro), lo stato della radio nel log viene da
  `wifi_note()` (sysfs: `operstate`/`carrier`), e `wifi_on` resta una voce di menu. `inventory` registra
  anche `ps`, `operstate`, `/proc/net/wireless` e `ip link` per confermare il D state sul device. Restava
  un buco della stessa famiglia in `next_seconds` → `fetch_url` (34m46s e 18m42s): `wait` su un `wget` in
  D state. Ora **nessun comando viene atteso con `wait`**: figlio + sentinella + polling con tetto, in
  `fetch_url` (`"$2.done"`, 15 s) e in `draw_panel` (`/tmp/draw.done`, 20 s, con riga di log se scade);
  `update_panel` usa un file per tentativo e **aspetta il link** (`wait_link`, 20 s) invece di saltare il
  giro: il salto immediato lasciava sospendere con la radio a metà. Il ciclo
  inoltre campiona la batteria **ogni 10 minuti** (`log_battery`, a tempo e non a numero di giri) con
  livello e `Charging`, così C9 si misura da solo: a ogni giro sarebbe rumore e, con il log troncato a
  2000 righe, accorcerebbe la storia a meno di un giorno.

**Quinta puntata: il blocco rimasto è nella sospensione, non nel fetch.** Con sentinelle e LIPC fuori dal
ciclo i buchi sono spariti (184 sospensioni su 184 finite nel tempo richiesto, zero più lunghe), ma il
2026-12-01 e il 2026-12-02 il ciclo è morto **dentro** `suspend_rtc`: ultima riga `sospensione...` senza
`risvegliato`, poi riavvio (lo dice `rtc1 since_epoch` che riparte da ~319 dopo essere stato a 31609) e
pannello fermo per ore, perché nessuna voce rilancia il ciclo al boot. La correlazione che ha spiegato
tutto: **quando il giro saltava il download (`wlan0=down/0`) la sospensione rientrava dopo 10 s, 26 volte
su 26**; quando il download riusciva, 157 volte su 158 durava il tempo richiesto. Cioè si armava l'allarme
mentre l'AR6003 ricaricava il firmware (`active_calibration`, `otp.bin`, `athwlan.bin`, e l'avviso
`parent mmc0:0001:1 should not be sleeping`), e quel `resume` ogni tanto non torna. Ora `update_panel`
aspetta il link prima di tentare, `suspend_preflight` arma solo in stato noto (con 5 s di quiete) e
`suspend_rtc` scrive `risvegliato dopo Ns (richiesti Ms)` con `sospensione abortita` sotto metà: sono le
due righe che avrebbero risparmiato due giorni di indagine. Restano aperti il criterio di 24 h (zero
`sospensione abortita`, zero download saltati) e la traccia USB: `DONT_HALT_ON_REPAIR` compare 4 s prima
della sospensione fatale, quindi i cicli si provano con il caricatore e la USB staccata.

**Sesta puntata: il sonno che non armavamo noi, cioè `powerd`.** Il 2026-12-03 il pannello si è fermato tre
volte (buchi di 70, 40 e 45 minuti) e ogni volta si è ripreso **premendo una volta il tasto accensione**,
con il salvaschermo a schermo. Non era il ciclo: il processo era vivo e senza righe «anomale» prima del
buco. La prova sta in `dmesg`: `Battery: Resume - TimeSuspended(secs)=4213` e `2678`, cioè il device era
**dormiente** per tutta la durata del buco, e nessuna riga `suspend_rtc` aveva armato quel sonno; dopo il
risveglio `powerd_test -s` dice `Powerd state: Active, Remaining time in this state: 599` con
`prevent_screen_saver:0`. È `powerd`: dopo ~600 s di inattività entra in `Ready to suspend` e sospende
**senza allarme RTC** (l'unica sveglia resta il tasto), e in quello stato il Wi-Fi non passa più traffico —
infatti i tre episodi cominciano tutti con `download fallito ( wlan0=down/0)`, che la quinta puntata
attribuiva solo all'ar6k. Difese: `preventScreenSaver=1` (che fa *ignorare* a `powerd` la propria richiesta:
«Prevent screen saver set. Ignoring power button») impostato dal ciclo in fire-and-forget, l'allarme di
fallback ri-armato a 120 s dopo ogni risveglio, e la riga `sonno non armato dal ciclo` misurata come parete
meno `/proc/uptime`. Criterio di accettazione: 24 h senza `sonno non armato dal ciclo` e senza buchi
maggiori di `wait_s + 200 s`. Verificato il 2026-12-03 con `cycle 3`: `preventScreenSaver=1 -> ok` (la forma
senza `-i` è quella accettata) e tre sospensioni da **91/91/90 s** su 90 richiesti, cioè la proprietà ferma
`powerd` ma **non** il nostro `echo mem`. Il primo tentativo (20:16) era fallito per un bug di `lipc_set` che
non passava il valore a `lipc-set-prop`: `rc=1` senza messaggio sembrava un demone muto.

**Settima puntata: il blocco del 2026-12-19 era l'interfaccia sparita, con la batteria a terra.** Il log
(14.841 righe, dal 15/12) ha due sole anomalie e sono identiche: 15/12 13:55 e 19/12 09:47 `wlan0`
**sparisce** da `/sys/class/net` (`panel: giro senza aggiornamento (radio giu', nessuna-interfaccia)`), il
pre-flight risponde `sospendo comunque` (con `last_update_rc=2` nessun ramo lo fermava) e la sospensione
non torna: 7h30 e 6h25 di silenzio, poi riavvio manuale e home del Kindle — il «menu» che si vede da
fuori. Con `wlan0=down/0` la stessa sospensione è invece rientrata 4 volte su 4. Nel frattempo la batteria
era scesa 78% → 7% → **0%** (dal 17/12 08:23, 213 campioni) senza mai un `carica=Yes`: il device ha girato
due giorni a fondo scala e la radio è morta due minuti dopo un campione a `batteria=0%`. Da lì la guardia
sull'assenza dell'interfaccia, le due soglie di batteria con l'avviso a schermo, e `trim_log` anche dentro
il ciclo.

**Ottava puntata: il 2026-12-29 il ciclo è morto sveglio, e il tasto non rispondeva.** Il log (19.497 righe,
ciclo avviato il 24/12 13:13, 1803 giri) si ferma con `cycle: sospensione 3600 s` alle 01:04:35 e non scrive
più nulla per 13 ore. Mancano `sospensione rinviata`, `sospendo comunque`, ogni `suspend_rtc: base=` e ogni
errore: il ciclo è morto fra quel log e l'armamento dell'allarme, cioè sopra `cat since_epoch`, `echo` su
`wakealarm`, `cat wakealarm` (I²C del PMIC) o la lettura del link — tutte operazioni che possono restare in
**D state**, dove `kill -9` non libera nulla. Il device è rimasto **sveglio** (nessun `echo mem`): pannello
fermo alle 01:04, batteria al 7%, e l'unica uscita è stato tenere premuto il pulsante 20 s, perché
`preventScreenSaver=1` faceva **ignorare il tasto accensione** a `powerd`. Il menu KUAL dell'estensione si
apriva **bianco**: legge `menu.json` da `/mnt/us`, e con il bus in stallo quella lettura non torna. Difese
(vedi invarianti 17 e 18): sentinelle su ogni I/O che può dormire, `link_up` a tre esiti, riga `base=` prima
delle scritture, `preventScreenSaver` a 1 solo nelle attese lunghe, guardiano con `cycle-stuck.png` e pid
conservato quando il processo non muore. Resta un dato **non** misurabile a posteriori: quale delle quattro
operazioni si sia bloccata — lo dirà la riga nuova, e `inventory` → `processi_stato` (`state`, `wchan`) se il
caso ricapita con il device ancora recuperabile.

Conseguenza di progetto: **il ciclo nativo è la visualizzazione predefinita** e il browser è il ripiego
(`/panel.html` con meta refresh, tela 600x800 come il device). La voce **Avvia pannello (ciclo RTC)** è la prima del
menu, **Ferma ciclo** la seconda; sotto stanno le voci diagnostiche (`Verifica server`, `Diagnostica`,
`Inventario`, `Test immagini (eips)`, `Mostra panel.png`), che usano `eips` con immagini **8 bit** senza
fermare il framework. Le voci Wi-Fi e RTC cambiano lo stato del device, e solo su scelta esplicita dal
menu; anche `cycle` sospende a ogni giro, con lo stesso allarme armato prima di addormentare, quindi una
scrittura fallita non lascia il device in standby. Il recupero è USB + `dashboard.log`. Le prove sono
`images` (formati), `loop` (persistenza) e `cycle` (download + disegno + ripresa RTC: 3 giri e due run da
20 giri completi il 2026-11-15). Resta da registrare la batteria prima/dopo di un run **con i download
che riescono**, che è il numero che permette di confrontare due configurazioni. L'autonomia reale però
è già misurata a occhio: a 90 s, con il Wi-Fi associato durante lo standby, la batteria dura **circa
un giorno** (uso reale, matrice C11). Il conto è coerente con ~660 risvegli nella fascia diurna, ognuno
con resume + download + `eips -f -g`: è il motivo per cui la cadenza (5-15 minuti) è l'unica leva che
sposta l'autonomia di un ordine di grandezza, e il prezzo è l'ora nel PNG, che invecchia di quanto si
allunga l'intervallo.

Rapporto con le prove, fase per fase: `docs/kindle4-investigation.md`,
`docs/kindle4-wifi-suspend-investigation.md` e `docs/kindle4-test-matrix.md`.
Strumenti: `kindle/inspect_png.py` (formato/depth/interlace), `kindle/make_test_images.py` (scheda
con timestamp + varianti in `cache/testimages`).

Ancora da confermare: la percentuale prima/dopo di un run controllato (C9), il consumo della pagina
aperta per ore (B4), e se spegnere la radio durante lo standby sposta davvero il conto (W4: `cmState`
prova lo stato, non i mA).

## File → per chi

| File | Destinatario |
|---|---|
| `README.md` | utente: installazione, configurazione, troubleshooting |
| `.clinerules` | chi scrive codice: vincoli e gate di commit |
| `AGENTS.md` | agenti/sviluppatori: architettura, estensioni, mappa dei test |
| `docs/technical-walkthrough.md` | chi studia il progetto: percorso tecnico narrato, con i bug reali |
| `docs/venv.md` | chi sviluppa e chi studia: cosa isola un venv, come crearlo, vantaggi e limiti (percorso didattico; il runtime principale è il container) |
| `docs/docker.md` | chi esegue il pannello: percorso principale, scelte dell'immagine, volumi, comandi, rollback, trappole |
| `docs/kindle4-investigation.md` | chi indaga sul percorso senza browser: architettura, prove di disegno, diagnosi, esperimenti |
| `docs/kindle4-wifi-suspend-investigation.md` | chi indaga su Wi-Fi, sospensione RTC e ciclo autonomo: meccanismi, prove, cosa resta da misurare |
| `docs/kindle4-test-matrix.md` | chi verifica sul device: caso, stato, prova, limitazione per ogni fase (download, rendering, Wi-Fi, RTC, ciclo) |
| `docs/preview.png` + `docs/make_preview.py` | chi scrive il README: anteprima versionata, rigenerata offline con dati inventati (`preview.png` invece è quella personale, ignorata da git) |
| `config.example.toml` | utente: modello di configurazione commentato |
| `tests/` | sviluppatori: comportamento atteso, da aggiornare con le modifiche |
| `kindle/` | deploy: estensione KUAL + script host (`deploy.ps1`, `serve.ps1`, `autostart.ps1`) e diagnostica (`inspect_png.py`, `make_test_images.py`, `make_battery_panel.py`) |
