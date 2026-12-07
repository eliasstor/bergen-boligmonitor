# Bergen Boligmonitor

Et komplett Python-program som overvåker **Bergens leiemarked** og henter **offentlig statistikk om kommunal boligkø og boligtjenester** for Bergen kommune.

## Hva programmet gjør

1. **Løpende overvåking av leiemarkedet i Bergen**
   - Henter aktive utleieboliger fra **Finn.no** og **Hybel.no**.
   - Klassifiserer annonser automatisk til Bergens 8 bydeler (*Bergenhus, Årstad, Fana, Fyllingsdalen, Laksevåg, Åsane, Ytrebygda, Arna*).
   - Lagrer alt i en lokal **SQLite-database** (`data/bergen_boligmonitor.db`) og sporer nye annonser, fjernede annonser, prisendringer (prisdropp) og daglig markedsutvikling over tid.

2. **Offentlig statistikk fra SSB (åpent API, ingen nøkkel kreves)**
   - **Boligkø / venteliste** (`tabell 13142`): Nye husstander på venteliste til kommunal bolig per målgruppe (2015–siste år).
   - **Søknader og avslag** (`tabell 12012`): Antall søknader, nye søknader og avslagsprosent.
   - **Tildelinger** (`tabell 13140`): Husstander tildelt kommunalt disponert bolig.
   - **Kommunale boliger** (`tabell 12008`): Totalt antall kommunalt disponerte boliger, eide/innleide og dekning per 1 000 innbyggere.
   - **Midlertidig botilbud og natthjem** (`tabell 12015`): Husstander i midlertidige botilbud (totalt, over 3 mnd, med barn og unge).
   - **Husbanken** (`tabell 13277`): Statlig bostøtte (antall husstander og snittbeløp per mnd) samt kommunale startlån.
   - **Leiemarkedsundersøkelsen** (`tabell 09895` og `09897`): Offisiell leieprisutvikling 2012–siste år fordelt på antall rom samt *Bergenhus* vs. *øvrige bydeler*.

3. **Interaktivt web-dashboard, eksport og varsling**
   - Web-dashboard med grafer, filtre, søk, prishistorikk og CSV/JSON-nedlasting (`FastAPI`).
   - Kan eksportere en **frittstående HTML-rapport** (`reports/dashboard.html`) som kan åpnes rett i nettleseren uten server.
   - Støtter valgfrie varsler på **Discord**, **Telegram** eller **e-post** når nye boliger matcher dine kriterier.

---

## Kom i gang på egen PC / Mac

> Datainnsamlingen (`collect`), oppsummeringen (`summary`) og rapporteksporten (`export`) bruker **kun Pythons standardbibliotek** (Python 3.10+). For å kjøre det lokale web-dashboardet (`serve`) installerer du kun `fastapi` og `uvicorn`.

```bash
# 1. Installer avhengigheter for web-dashboardet
pip install -r requirements.txt

# 2. Hent dagens annonser + alle SSB-tall til databasen
python3 run.py collect --export-dir reports

# 3. Se nøkkeltall rett i terminalen
python3 run.py summary

# 4. Start det interaktive web-dashboardet
python3 run.py serve
```

Åpne deretter `http://127.0.0.1:8000` i nettleseren din.

---

## Egne søkefiltre og varsling

Kopier eksempelfilen og tilpass dine kriterier og varslingskanaler:

```bash
cp config.example.json config.json
```

Rediger `config.json` (eller bruk miljøvariablene `DISCORD_WEBHOOK_URL`, `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`, eller `SMTP_*` / `EMAIL_*`), og kjør med `--notify`:

```bash
python3 run.py collect --notify --export-dir reports
```

---

## Automatisk daglig kjøring

### Alternativ A: GitHub Actions (gratis i skyen – ferdig oppsatt)
Workflow-filen [`.github/workflows/daily_monitor.yml`](.github/workflows/daily_monitor.yml) er klar til bruk:
1. Opprett et privat GitHub-repo og push denne mappen dit.
2. Under **Settings → Secrets and variables → Actions** kan du (valgfritt) legge inn f.eks. `DISCORD_WEBHOOK_URL` eller `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`.
3. Workflowen kjører automatisk hver morgen kl. **07:30 CET** (`30 6 * * *` UTC), oppdaterer `data/bergen_boligmonitor.db`, bygger `reports/dashboard.html`, `reports/bergen_leiemarked.csv` og `reports/bergen_boligmonitor.json`, og sender varsel ved nye treff.

### Alternativ B: Mac / Linux (`cron`)
Kjør `crontab -e` og legg inn (f.eks. hver dag kl. 08:00):

```cron
0 8 * * * cd /sti/til/bergen-boligmonitor && /usr/bin/python3 run.py collect --notify --export-dir reports >> monitor.log 2>&1
```

### Alternativ C: Windows (Oppgaveplanlegging / Task Scheduler)
1. Åpne **Oppgaveplanlegging** (*Task Scheduler*) → **Opprett enkel oppgave**.
2. Velg **Daglig** kl. `08:00`.
3. Handling: **Start et program**:
   - Program/skript: `python`
   - Argumenter: `run.py collect --notify --export-dir reports`
   - Start i: `C:\sti\til\bergen-boligmonitor`

---

## Kjøre tester

```bash
python3 -m unittest discover -s tests -v
```
