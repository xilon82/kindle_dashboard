"""Gli script del device e le voci KUAL devono restare allineati.

Una voce di menu che chiama un parametro inesistente non produce un errore visibile: KUAL esegue
`dashboard.sh` con quel parametro, lo script risponde con l'uso ed esce con codice 2, e a schermo
sembra semplicemente che «non faccia niente». Il test confronta `menu.json` con i rami del `case`
del template e impone i finali di riga LF, senza eseguire nulla sul device.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EXTENSION = REPO_ROOT / "kindle" / "extensions" / "dashboard"
TEMPLATE = EXTENSION / "dashboard.sh.template"
MENU = EXTENSION / "menu.json"
DEPLOYED_ACTION = "/mnt/us/extensions/dashboard/dashboard.sh"
DEPLOY = REPO_ROOT / "kindle" / "deploy.ps1"
# I rami del `case "$1" in` sono indentati di quattro spazi e finiscono con ``)``.
# Accettiamo lettere minuscole e underscore (es. wifi_off, wifi_on).
_COMMAND_PATTERN = re.compile(r"^    ([a-z_]+)\)$", re.MULTILINE)


def _commands() -> set[str]:
    return set(_COMMAND_PATTERN.findall(TEMPLATE.read_text(encoding="utf-8")))


def _menu_items() -> list[dict[str, str]]:
    return json.loads(MENU.read_text(encoding="utf-8"))["items"]


def test_every_menu_entry_calls_a_real_command() -> None:
    commands = _commands()
    for item in _menu_items():
        command = item["params"].split()[0]
        assert command in commands, f"{item['name']}: comando '{command}' assente nel template"


def test_every_command_has_a_menu_entry() -> None:
    """Un comando senza voce di menu è quasi sempre codice morto: non lo raggiunge nessuno."""
    assert _commands() == {item["params"].split()[0] for item in _menu_items()}


def test_menu_actions_point_to_the_deployed_script() -> None:
    for item in _menu_items():
        assert item["action"] == DEPLOYED_ACTION


def test_template_uses_lf_and_ends_with_newline() -> None:
    """`sh` non tollera `\\r`: un file scritto da Windows senza questa regola non parte affatto."""
    raw = TEMPLATE.read_bytes()
    assert b"\r\n" not in raw
    assert raw.endswith(b"\n")


def test_function_braces_are_balanced() -> None:
    """Una `}` dimenticata non produce nessun errore visibile sul device: `sh` esce subito con
    «syntax error: unexpected end of file» e KUAL torna al menu, quindi sembra che il comando non
    faccia niente. È già successo con `inventory`; qui si controlla il bilanciamento delle graffe
    nello stile del file (`nome() {` a inizio riga, `}` da solo a chiudere).
    """
    depth = 0
    for number, line in enumerate(TEMPLATE.read_text(encoding="utf-8").splitlines(), start=1):
        if line.endswith("() {") and line[0].isalpha():
            depth += 1
        elif line == "}":
            depth -= 1
            assert depth >= 0, f"graffa di chiusura in più alla riga {number}"
    assert depth == 0, f"{depth} funzione/i non chiusa/e nel template"


def _code_lines() -> str:
    """Il template senza i commenti: le regole su BusyBox valgono per il codice eseguito, e i
    commenti citano apposta le opzioni assenti."""
    return "\n".join(
        line
        for line in TEMPLATE.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )


def test_template_only_uses_options_that_busybox_171_has() -> None:
    """BusyBox 1.7.2 non ha `wget -T`, `grep -E` né `command -v`: un'opzione in più è un comando che
    sul device fallisce, e lo si scoprirebbe solo dopo il deploy."""
    code = _code_lines()
    for forbidden in ("wget -T", "grep -E", "command -v"):
        assert forbidden not in code, f"BusyBox 1.7.2 non ha {forbidden!r}"


def test_template_has_one_placeholder_per_rendered_value() -> None:
    """Un segnaposto duplicato produrrebbe uno script che usa il valore sbagliato a seconda del ramo."""
    template = TEMPLATE.read_text(encoding="utf-8")
    for placeholder in ("__HOST__", "__PORT__", "__REFRESH__"):
        assert template.count(f'"{placeholder}"') == 1, placeholder
    # Il failover multi-host è stato provato il 2026-11-15 ed è stato tolto: non deve rientrare qui
    # per caso, perché con un host spento in testa costava 15 s di watchdog a ogni giro.
    assert "HOSTS" not in template


def test_deploy_renders_host_port_and_cadence_from_config() -> None:
    """`deploy.ps1` è l'unico punto in cui l'indirizzo del device diventa testo: se non legge
    `device_host` e `refresh_seconds` da config.toml, il Kindle torna a puntare all'IP del momento."""
    deploy = DEPLOY.read_text(encoding="utf-8-sig")
    for placeholder in ("__HOST__", "__PORT__", "__REFRESH__"):
        assert f'.Replace("{placeholder}"' in deploy, placeholder
    assert "c.server.device_host" in deploy
    assert "c.panel.refresh_seconds" in deploy


def test_the_native_cycle_is_the_first_menu_entry() -> None:
    """La promozione a visualizzazione predefinita è un ordine di menu: se davanti c'è una voce di
    test, «finale» non è. Le priorità devono restare uniche, altrimenti l'ordine è ambiguo."""
    items = _menu_items()
    assert len({item["priority"] for item in items}) == len(items)
    assert min(items, key=lambda item: item["priority"])["params"] == "cycle"


def _function_body(template: str, name: str) -> str:
    """Corpo di una funzione del template: le asserzioni sul ciclo non devono guardare altrove."""
    start = template.index(f"{name}() {{")
    end = template.index("\n}\n", start)
    return template[start:end]


def test_download_failure_retries_without_calling_framework_daemons() -> None:
    """Il 2026-12-01, dopo il primo fix, il ciclo e' rimasto fermo 12 e 30 minuti dentro
    `lipc-get-prop`: con la radio in transizione la chiamata resta in D state e `kill -9` non la
    libera, quindi nemmeno il watchdog basta. Il recupero deve basarsi solo su attese e nuovi
    tentativi di download, e lo stato della radio nel log deve venire dal kernel.
    """
    template = TEMPLATE.read_text(encoding="utf-8")
    body = _function_body(template, "update_panel")
    for forbidden in (
        "wifi_state",
        "wait_wifi",
        "wifi_on",
        "lipc_get",
        "lipc_set",
        "lipc-get-prop",
        "lipc-set-prop",
    ):
        assert forbidden not in body, f"il ciclo non deve dipendere da {forbidden}"
    # `wait_wifi` interrogava wifid a ogni giro: e' il motivo dei blocchi, non deve tornare.
    assert "wait_wifi() {" not in template
    assert "wifi_note() {" in template
    assert "download fallito ($(wifi_note)" in body
    assert "for attempt in 0 5 15" in body
    assert 'log "panel: recuperato dopo' in body
    # Un file per tentativo: un `wget` orfano non deve corrompere il tentativo successivo.
    assert 'tmp="$WORK_DIR/panel.new.$attempt"' in body
    # Il giro non si salta piu' subito con la radio `down/0`: si aspetta il link e poi si tenta.
    # Il salto immediato lasciava sospendere con la radio a meta', che e' la condizione dei blocchi
    # del 2026-12-01/02 (26 sospensioni su 26 armate in quello stato sono rientrate dopo 10 s).
    assert "wait_link 20" in body
    assert "giro senza aggiornamento" in body
    assert "return 2" in body
    assert '*"=down/0"*)' not in body


def test_link_state_comes_from_the_kernel_only() -> None:
    """Il pre-flight e l'attesa del link leggono `operstate`/`carrier` da sysfs: nessun demone del
    framework, altrimenti si rientra nel D state di LIPC da cui e' cominciata questa storia."""
    template = TEMPLATE.read_text(encoding="utf-8")
    link = _function_body(template, "link_up")
    assert "operstate" in link and "carrier" in link
    for name in ("link_up", "wait_link"):
        body = _function_body(template, name)
        for forbidden in ("lipc", "wifid", "powerd"):
            assert forbidden not in body, f"{name}: {forbidden}"


def test_suspend_reports_the_real_duration_and_an_aborted_sleep() -> None:
    """La riga che mancava: durata reale contro richiesta. Senza, una sospensione da 90 s che rientra
    dopo 10 e' invisibile (26 su 26 quando la radio era `down/0`) e un blocco definitivo — nessuna
    riga dopo `sospensione...` — diventa indistinguibile da un sonno normale. L'errore del kernel va
    in un file: `2>&1` su uno stdout che nessuno cattura non lascia traccia di un EBUSY.
    """
    body = _function_body(TEMPLATE.read_text(encoding="utf-8"), "suspend_rtc")
    assert "date +%s" in body
    assert 'log "suspend_rtc: risvegliato dopo' in body
    assert "sospensione abortita" in body
    assert "last_suspend_aborted=1" in body
    assert "echo mem >/sys/power/state 2>/tmp/suspend.err" in body
    # La riga "rilettura non supportata" e' costante: una volta per esecuzione, non a ogni giro.
    assert "rtc_readback_warned" in body


def test_suspend_is_armed_only_with_a_settled_link() -> None:
    """Le due morti (2026-12-01 09:00 e 2026-12-02 08:15) hanno avuto entrambe un giro precedente non
    sano: tre `download fallito` di fila la prima, una sospensione abortita dopo 10 s la seconda. Il
    pre-flight guarda l'esito dell'ultimo giro, le sospensioni abortite e il link; se la condizione
    non c'e' il ciclo usa `sleep`, che il ramo di ripiego prevede gia'.
    """
    template = TEMPLATE.read_text(encoding="utf-8")
    preflight = _function_body(template, "suspend_preflight")
    assert "last_update_rc" in preflight
    assert "last_suspend_aborted" in preflight
    assert "wait_link 20" in preflight
    assert "link_up" in preflight
    assert "sleep 5" in preflight
    assert "preflight_reason" in preflight
    # Unica porta d'ingresso alla sospensione dentro il ciclo.
    cycle = _function_body(template, "start_cycle")
    assert "if suspend_preflight; then" in cycle
    assert 'suspend_rtc "$wait_s"' in cycle
    assert "sospensione rinviata" in cycle


def test_a_round_without_a_download_is_not_logged_as_updated() -> None:
    """Regola 28 in una forma nuova: il giro che saltava il download scriveva comunque `aggiornato`.
    I tre esiti di `update_panel` non sono la stessa cosa, e solo l'1 (server irraggiungibile)
    alimenta il backoff: contare la radio giu' accorciava la cadenza notturna.
    """
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "return 2" in _function_body(template, "update_panel")
    cycle = _function_body(template, "start_cycle")
    assert "last_update_rc=$?" in cycle
    assert "giro $rounds senza aggiornamento" in cycle
    assert cycle.count("fails=$((fails + 1))") == 1


def test_backoff_extends_the_cadence_instead_of_shortening_it() -> None:
    """Di notte `/next` chiede 3600 s: il backoff li trasformava in 300, 600, 1200 (sette sospensioni
    in 36 minuti il 2026-12-02), e ogni sospensione in piu' e' un'occasione per il blocco."""
    cycle = _function_body(TEMPLATE.read_text(encoding="utf-8"), "start_cycle")
    assert '[ "$backoff" -gt "$wait_s" ]' in cycle
    # L'unica assegnazione e' quella condizionata: nessun `wait_s="$backoff"` incondizionato.
    assert cycle.count('wait_s="$backoff"') == 1


def test_cycle_start_records_the_previous_run_and_the_boot_kernel_log() -> None:
    """Dopo un blocco l'ultima riga e' `sospensione...` senza `risvegliato`, e il ciclo riparte solo
    perche' qualcuno lo avvia dal menu. Senza la riga di avvio con l'ultima riga precedente e senza
    `dmesg`, la causa va ricostruita fuori dal device (confrontando `rtc1 since_epoch` con l'uptime,
    come e' successo il 2026-12-02).
    """
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "last_log_line() {" in template
    assert "ultima-riga=${previous:-vuoto}" in template
    assert "dmesg_boot" in template
    assert "-e wdog" in template


def test_fetch_and_draw_never_wait_for_the_child() -> None:
    """`wget` ed `eips` possono restare in D state: `kill -9` non li uccide, quindi un `wait` sul
    figlio blocca il ciclo senza scrivere nulla nel log. Il 2026-12-01 e' successo due volte (34m46s e
    18m42s fra `cycle: aggiornato` e `cycle: sospensione`). La difesa e' una sentinella scritta dal
    figlio e un polling con tetto nel padre: niente `wait`.
    """
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "wait $fetch_pid" not in template and 'wait "$fetch_pid"' not in template
    assert 'wait "$draw_pid"' not in template
    for body_name, marker in (("fetch_url", "fetch_done"), ("draw_file", "draw_done")):
        body = _function_body(template, body_name)
        assert marker in body, body_name
        assert ": >\"$" + marker + "\"" in body, f"{body_name}: il figlio deve scrivere la sentinella"
        assert "sleep 1" in body, f"{body_name}: il padre deve fare polling"
        assert "-lt 15" in body or "-lt 20" in body, f"{body_name}: manca il tetto"


def test_battery_sample_is_time_based_and_bounded() -> None:
    """La batteria cambia di ~4 punti all'ora: campionarla a ogni giro sarebbe rumore e, con il log
    troncato a 2000 righe, accorcerebbe la storia. Il timer e' a tempo (90 s di giorno, 3600 s di
    notte) e la lettura passa da `powerd_test`, quindi va sotto sentinella come il fetch.
    """
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "BATTERY_SECONDS=600" in template
    body = _function_body(template, "log_battery")
    assert "date +%s" in body
    assert "-ge \"$BATTERY_SECONDS\"" in body
    sample = _function_body(template, "battery_sample")
    assert "/tmp/battery.done" in sample
    assert "Charging:" in sample
    # Il campione va chiamato dal ciclo e dal loop di ripiego (piu' la definizione).
    assert template.count("log_battery") >= 3


def test_lipc_calls_are_bounded_by_a_watchdog() -> None:
    """`lipc-get-prop`/`lipc-set-prop` non hanno timeout: se il demone non risponde la chiamata resta
    appesa e con lei il ciclo, che tiene il device sveglio senza disegnare ne' sospendere. Osservato il
    2026-12-01: `wifi_on: richiesto, attesa CONNECTED...` alle 20:31 e come riga successiva lo stop
    manuale delle 20:54 (23 minuti). Ogni chiamata passa da `lipc_get`/`lipc_set`, con lo stesso
    watchdog di `fetch_url`.
    """
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "lipc_get() {" in template
    assert "lipc_set() {" in template
    assert template.count('kill -9 "$lipc_pid"') == 2
    # Il valore va passato: il 2026-12-03 `lipc_set` invocava `lipc-set-prop <servizio> <proprieta'>`
    # senza il terzo argomento, quindi ogni scrittura di proprieta' Int rispondeva rc=1 e
    # `preventScreenSaver=1` non veniva impostata pur sembrando un problema del demone.
    set_body = _function_body(template, "lipc_set")
    assert '"$LIPC_SET" "$1" "$2" "$3"' in set_body
    # Nessuna chiamata diretta ai binari: sarebbe di nuovo senza limite.
    code = _code_lines()
    assert "lipc-get-prop com." not in code
    assert "lipc-set-prop com." not in code


def test_cycle_falls_back_to_the_daily_cadence_and_backs_off() -> None:
    """Con il server spento il ciclo non deve svegliare il device ogni 30 s per ore: usa la cadenza
    di `[panel] refresh_seconds` e poi attese crescenti con un tetto. `sh` non si esegue nei test,
    quindi la prova è nel codice del template."""
    template = TEMPLATE.read_text(encoding="utf-8")
    assert 'wait_s="$(next_seconds)" || wait_s="$REFRESH_SECONDS"' in template
    assert 'REFRESH_SECONDS="__REFRESH__"' in template
    assert "FAILS_BEFORE_BACKOFF" in template
    assert "BACKOFF_MAX" in template
    # Il ciclo deve contare i download falliti: senza il contatore il backoff non si attiva mai.
    assert "fails=$((fails + 1))" in template
def test_a_fallback_alarm_is_armed_after_every_resume() -> None:
    """Il 2026-12-03 il device si e' addormentato **tre volte senza un `echo mem` del ciclo**: buchi
    di 70, 40 e 45 minuti con il salvaschermo a schermo, `dmesg` con `TimeSuspended=4213`/`2678` e
    recupero solo col tasto accensione. Era `powerd`: dopo ~600 s di inattivita' sospende senza armare
    nulla. Dopo ogni risveglio il ciclo ri-arma l'RTC, cosi' qualunque sonno non nostro rientra entro
    `FALLBACK_SECONDS`. L'helper resta solo sysfs: se entrasse LIPC qui, un D state fermerebbe il
    ciclo proprio nel punto che deve salvarlo.
    """
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "FALLBACK_SECONDS=120" in template
    body = _function_body(template, "arm_fallback")
    assert "RTC_WAKEALARM" in body and "since_epoch" in body
    assert 'echo "$fallback_ts" >"$RTC_WAKEALARM"' in body
    # Un allarme rimasto da prima va disarmato: `0` e' il modo documentato.
    assert 'echo 0 >"$RTC_WAKEALARM"' in body
    for forbidden in ("lipc", "powerd", "wifi"):
        assert forbidden not in body, f"arm_fallback: {forbidden}"
    # Armato subito dopo la ripresa e all'avvio del ciclo (prima finestra sveglia).
    assert "arm_fallback" in _function_body(template, "suspend_rtc")
    assert "arm_fallback" in _function_body(template, "start_cycle")


def test_a_sleep_we_did_not_ask_for_is_logged() -> None:
    """Un sonno non armato da noi non lascia traccia: il 2026-12-03 il log saltava da
    `risvegliato dopo 91s` a 45 minuti dopo, senza una riga che dicesse «ho dormito». La misura che lo
    rende visibile e' parete meno `/proc/uptime`, che sul K4 non conta il tempo sospeso (104 s di
    parete contro 15 s di uptime fra due risvegli). La soglia e' in una costante: un giro lento per i
    tentativi di download dura ~65 s e non deve diventare un falso allarme.
    """
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "HIDDEN_SLEEP_SECONDS=" in template
    assert "/proc/uptime" in _function_body(template, "uptime_seconds")
    body = _function_body(template, "hidden_sleep")
    # Le guardie servono: in `sh` un'aritmetica con un operando vuoto abortisce il ciclo.
    assert body.count("*[!0-9]*)") >= 2
    cycle = _function_body(template, "start_cycle")
    assert 'hidden_slept="$(hidden_sleep "$awake_wall_start" "$awake_up_start")"' in cycle
    assert "sonno non armato dal ciclo" in cycle
    # Le due misure si prendono subito prima del download, non dopo: l'attesa del link e i tentativi
    # sono tempo sveglio e non devono finire nel conto del sonno. Dal 2026-12-19 fra la misura e il
    # download c'e' il ramo della batteria critica, che salta `update_panel`: l'invariante resta
    # "misura, poi download, poi disegno", non "riga adiacente".
    assert cycle.index('awake_wall_start="$(date +%s)"') < cycle.index(
        'awake_up_start="$(uptime_seconds)"'
    )
    after_measure = cycle[cycle.index('awake_up_start="$(uptime_seconds)"') :]
    assert "update_panel" in after_measure
    assert after_measure.index("update_panel") < after_measure.index("draw_panel")


def test_loop_running_checks_the_identity_and_not_only_the_pid() -> None:
    """Regola 14, corollario: `kill -0` dice che il pid esiste, non che sia il nostro ciclo. Il
    2026-12-03 `stop` ha "fermato" il pid 2019 mentre `ps` mostrava due `dashboard.sh` di troppo;
    con un pid riusato `start_cycle` risponderebbe «gia' in esecuzione» a un ciclo che non c'e'.
    L'identita' si legge da `/proc/<pid>/cmdline`.
    """
    body = _function_body(TEMPLATE.read_text(encoding="utf-8"), "loop_running")
    assert "/proc/$loop_pid/cmdline" in body
    assert "dashboard.sh" in body
    assert 'kill -0 "$loop_pid"' in body
    # Il contenuto del pid file deve essere numerico prima di finire in un percorso.
    assert "*[!0-9]*)" in body


def test_the_cycle_keeps_powerd_out_of_standby_without_waiting() -> None:
    """Con `preventScreenSaver=1` `powerd` ignora la propria richiesta di sospensione (*«Prevent screen
    saver set. Ignoring power button»*), che e' l'unica difesa contro il sonno senza allarme. La
    chiamata e' fire-and-forget: `lipc` puo' restare in D state (2026-12-01: 23 minuti dentro
    `wifi_on`) e il ciclo non deve aspettarla, quindi niente `wait` su questo percorso.
    """
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "( keep_awake ) >/dev/null 2>&1 &" in _function_body(template, "start_cycle")
    assert "( allow_sleep ) >/dev/null 2>&1 &" in _function_body(template, "stop_loop")
    # La proprieta' vive in `powerd_screen_saver`, che le due voci di menu chiamano.
    assert "preventScreenSaver" in _function_body(template, "powerd_screen_saver")
    code = _code_lines()
    assert "wait $lipc_pid" not in code


def test_screen_saver_property_is_written_and_the_reason_of_a_failure_is_logged() -> None:
    """`preventScreenSaver` e' una proprieta' **Int**: il 2026-12-03 la scrittura e' fallita due volte
    per due motivi diversi — `lipc_set` non passava il valore, e la forma senza flag di tipo viene
    rifiutata. Il ciclo deve tentare entrambe le forme e scrivere *perche'* ha fallito, altrimenti
    l'unica traccia di una difesa non attiva e' il device che si riaddormenta.
    """
    template = TEMPLATE.read_text(encoding="utf-8")
    body = _function_body(template, "powerd_screen_saver")
    assert 'lipc_set com.lab126.powerd preventScreenSaver "$1"' in body
    assert 'lipc_set com.lab126.powerd preventScreenSaver "$1" -i' in body
    assert "forma -i" in body
    assert "fallito" in body
    # Le due voci di menu restano i due soli chiamanti.
    assert "powerd_screen_saver 1" in _function_body(template, "keep_awake")
    assert "powerd_screen_saver 0" in _function_body(template, "allow_sleep")
    # Il messaggio del binario finisce nella riga di log del fallimento.
    assert "/tmp/lipc.out" in _function_body(template, "lipc_set")


def test_inventory_answers_where_the_sleep_came_from() -> None:
    """Le due domande rimaste aperte il 2026-12-03: (a) il kernel espone `wake_lock` (variante tutta
    sysfs)? (b) i `dashboard.sh` di troppo sono in D state e su cosa sono fermi? E il numero che ha
    spiegato tutto, `TimeSuspended`, deve restare nell'inventario.
    """
    body = _function_body(TEMPLATE.read_text(encoding="utf-8"), "inventory")
    assert "/sys/power/wake_lock" in body
    assert "/sys/power/wake_unlock" in body
    assert "processi_stato" in body
    assert "wchan" in body
    assert "TimeSuspended" in body

def test_a_sleep_is_refused_when_the_wireless_interface_has_vanished() -> None:
    """2026-12-15 13:56 e 2026-12-19 09:47: l'ultimo stato scritto prima della morte e'
    `nessuna-interfaccia`, cioe' `wlan0` sparita da sysfs (driver ar6k/MMC staccato), e in entrambi
    i casi il ciclo ha dormito lo stesso con `sospendo comunque`. Con `wlan0=down/0` il resume e'
    tornato 4 volte su 4, quindi solo l'ASSENZA deve bloccare la sospensione. L'helper sta anche in
    `update_panel`, che cosi' non aspetta 20 s un link che non esiste.
    """

    template = TEMPLATE.read_text(encoding="utf-8")
    guard = _function_body(template, "interfaces_present")
    assert "/sys/class/net/*" in guard
    # Glob senza corrispondenze: il percorso letterale non e' un'interfaccia.
    assert '[ -e "$iface" ]' in guard
    preflight = _function_body(template, "suspend_preflight")
    assert "interfaces_present" in preflight
    assert "nessuna interfaccia di rete" in preflight
    # Prima di `wait_link`: con l'interfaccia assente non c'e' nessun link da aspettare.
    assert preflight.index("interfaces_present") < preflight.index("wait_link")
    assert "interfaces_present" in _function_body(template, "update_panel")


def test_low_battery_slows_the_cycle_and_blocks_the_suspend() -> None:
    """Il gauge del K4 si ferma a 0% e il device continua: nel log del 2026-12-19 ci sono 213
    campioni a 0% in due giorni, e la radio e' sparita due minuti dopo un campione a 0%. Il campione va
    quindi LETTO, non solo scritto: sotto `BATTERY_LOW` la cadenza non scende sotto 900 s, sotto
    `BATTERY_CRITICAL` il giro non scarica, non sospende e mostra l'avviso a schermo.
    """

    template = TEMPLATE.read_text(encoding="utf-8")
    for constant in (
        "BATTERY_LOW=10",
        "BATTERY_LOW_SECONDS=900",
        "BATTERY_CRITICAL=2",
        "BATTERY_CRITICAL_SECONDS=1800",
    ):
        assert constant in template, constant
    battery = _function_body(template, "log_battery")
    assert "battery_level" in battery and "battery_charging" in battery
    assert "battery_state" in battery
    # Una riga solo sulle transizioni: 144 campioni al giorno sarebbero rumore.
    assert "batteria: stato" in battery
    cycle = _function_body(template, "start_cycle")
    # Campione preso all'avvio (prima finestra) e a fine giro.
    assert cycle.count("log_battery") >= 2
    assert "BATTERY_LOW_SECONDS" in cycle and "BATTERY_CRITICAL_SECONDS" in cycle
    assert "batteria critica, niente sospensione" in cycle
    assert "saltato (batteria critica)" in cycle
    # Il ramo critico attende e non arma mai la sospensione: l'ordine nel corpo del ciclo e' la
    # garanzia (non c'e' piu' un `elif suspend_preflight` da cui tagliare).
    assert cycle.index('critical_wait "$wait_s"') < cycle.index("if suspend_preflight; then")
    assert "suspend_rtc" not in cycle[: cycle.index('critical_wait "$wait_s"')]
    # L'attesa a pezzi ricampiona la batteria: attaccare il caricatore riporta il pannello subito.
    wait = _function_body(template, "critical_wait")
    assert "sleep 60" in wait
    assert "log_battery" in wait
    assert "STOP_FILE" in wait


def test_a_critical_battery_draws_the_warning_instead_of_the_panel() -> None:
    """L'avviso e' un PNG generato con gli stessi TTF del pannello (`kindle/make_battery_panel.py`,
    600x800 a 8 bit come vuole `eips`). Se il file non c'e' — deploy vecchio — il ciclo tiene
    l'ultimo pannello e lo scrive nel log: un avviso mancante non deve ne' fermare il ciclo ne'
    farlo sospendere.
    """

    template = TEMPLATE.read_text(encoding="utf-8")
    assert 'BATTERY_IMAGE="$EXTENSION_DIR/battery-low.png"' in template
    draw = _function_body(template, "draw_battery_warning")
    assert 'draw_file "$BATTERY_IMAGE"' in draw
    assert 'assente' in draw
    # `draw_panel` e `draw_battery_warning` passano dalla stessa sentinella, non da due copie.
    assert 'draw_file "$WORK_DIR/panel.png"' in _function_body(template, "draw_panel")
    assert "draw_battery_warning" in _function_body(template, "start_cycle")


def test_the_battery_warning_ships_where_the_device_looks_for_it() -> None:
    """Il 2026-12-22 il deploy copiava `battery-low.png` in `extensions/dashboard` mentre il ciclo
    lo cercava in `$WORK_DIR`: 24 righe `avviso batteria ... assente` in un giorno, con il file
    presente a un percorso di distanza, e a batteria scarica restava a schermo il pannello vecchio.
    Questo test lega la costante del template alla destinazione del deploy: se divergono, e' rosso.
    """

    template = TEMPLATE.read_text(encoding="utf-8")
    declared = re.search(r'^EXTENSION_DIR="([^"]+)"$', template, re.MULTILINE)
    assert declared, "EXTENSION_DIR non dichiarata nel template"
    assert declared.group(1) == "/mnt/us/extensions/dashboard"
    assert 'BATTERY_IMAGE="$EXTENSION_DIR/battery-low.png"' in template

    deploy = DEPLOY.read_text(encoding="utf-8-sig")
    # La cartella dell'estensione sul device: `deploy.ps1` copia li' anche `battery-low.png`.
    assert re.search(r'\$target = Join-Path \$KindleDrive "extensions\\dashboard"', deploy)
    assert "Copy-Item -LiteralPath $batteryPanel -Destination $target" in deploy


def test_the_warning_is_drawn_before_the_critical_battery_wait() -> None:
    """Il 2026-12-22 la transizione a `critica` e' stata alle 07:46:11 (06:46 reali) e il primo
    tentativo di avviso alle 08:16:18, perche' `draw_battery_warning` stava DOPO i 1800 s di
    `critical_wait`: mezz'ora di pannello vecchio proprio quando serviva l'avviso.
    """

    cycle = _function_body(TEMPLATE.read_text(encoding="utf-8"), "start_cycle")
    assert cycle.index("draw_battery_warning") < cycle.index('critical_wait "$wait_s"')


def test_a_critical_battery_does_not_flip_back_at_the_first_oscillation() -> None:
    """Il gauge del K4 oscilla (0% -> 4% -> 0%): senza isteresi un campione a 3% dichiarava `bassa`
    e faceva ripartire la sospensione con la batteria a terra. Si esce da `critica` solo sopra
    `BATTERY_LOW` (10%) o con il caricatore, che e' anche cio' che promette l'avviso a schermo.
    """

    battery = _function_body(TEMPLATE.read_text(encoding="utf-8"), "log_battery")
    assert (
        'elif [ "$battery_previous" = "critica" ] && [ "$battery_level" -le "$BATTERY_LOW" ]; then'
        in battery
    )


def test_the_cycle_aligns_the_clock_with_the_server() -> None:
    """Il device non ha NTP e il 2026-12-22 mostrava un'ora in piu' (fuso UTC+2 invece di UTC+1)
    mentre l'epoch era corretto: il log diceva 07:46 dove il pannello mostrava 06:46. `TZ` allinea
    l'ora mostrata; `date -s` si usa solo se e' l'epoch a scartare (`CLOCK_SKEW_LIMIT`).
    """

    template = TEMPLATE.read_text(encoding="utf-8")
    assert "CLOCK_SKEW_LIMIT=60" in template
    sync = _function_body(template, "sync_clock")
    assert "/time" in sync
    assert "export TZ=" in sync
    assert "date -s" in sync
    assert "CLOCK_SKEW_LIMIT" in sync
    cycle = _function_body(template, "start_cycle")
    # All'avvio (prima di datare `cycle: avvio`) e ogni cento giri, per il cambio d'ora.
    assert cycle.count("sync_clock") >= 2
    assert cycle.index("sync_clock") < cycle.index("cycle: avvio")
    assert "clock" in _commands()


def test_the_deployed_script_reports_its_version() -> None:
    """Il 2026-12-22 lo script sul device era del 19/12 e dal log non si poteva sapere quale
    versione stesse girando: `deploy.ps1` sostituisce `__SCRIPT_VERSION__` con un hash breve.
    """

    template = TEMPLATE.read_text(encoding="utf-8")
    assert 'SCRIPT_VERSION="__SCRIPT_VERSION__"' in template
    assert "versione=$SCRIPT_VERSION" in template
    deploy = DEPLOY.read_text(encoding="utf-8-sig")
    assert "__SCRIPT_VERSION__" in deploy
    assert "Get-FileHash" in deploy


def test_the_log_is_trimmed_while_the_cycle_runs() -> None:
    """`trim_log` girava solo all'avvio dello script: il ciclo avviato il 2026-12-15 e mai
    interrotto ha portato `dashboard.log` a 14.841 righe (986 KB) invece delle 2000 promesse dal
    commento, e la storia della batteria si e' allungata proprio mentre il file cresceva.
    """

    cycle = _function_body(TEMPLATE.read_text(encoding="utf-8"), "start_cycle")
    assert "trim_log" in cycle
    assert "rounds % 100" in cycle


def test_deploy_generates_and_ships_the_battery_warning() -> None:
    """L'avviso non e' versionato: lo genera `kindle/make_battery_panel.py` e `deploy.ps1` lo copia
    accanto allo script. Senza questa copia il device avrebbe un ciclo pronto a mostrare un file che
    non c'e' (e il log direbbe `avviso batteria: ... assente` a ogni giro).
    """

    generator = REPO_ROOT / "kindle" / "make_battery_panel.py"
    assert generator.is_file()
    deploy = DEPLOY.read_text(encoding="utf-8-sig")
    assert "make_battery_panel.py" in deploy
    assert "battery-low.png" in deploy
