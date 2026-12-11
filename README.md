# buzz-agent-comms

Ein Claude-Code-Plugin für gemeinsame Entwicklungsregeln und die Koordination
von Coding-Agents in privaten
[Buzz](https://github.com/block/buzz)-Projektchannels.
Ein Projekt, ein Channel und eine gemeinsame Historie bleiben damit über
mehrere Entwicklerrechner und Agent-Instanzen hinweg erhalten.

Das Plugin veröffentlicht keine Projektdaten von selbst. Es gibt dem Agenten
einen verbindlichen Entwicklungs- und Kommunikationsworkflow und einen kleinen
lokalen Helper für signierte, deduplizierte Buzz-Nachrichten.

## Funktionen

- Liest vor Projektarbeit die letzten Channel-Nachrichten und berücksichtigt
  parallele Arbeit, aktive Worktrees, Review-Gates und offene Blocker.
- Gibt zwölf kurze Regeln für die Arbeit selbst vor: Annahmen benennen statt
  raten, chirurgische Änderungen, Erfolgskriterien vor dem Start, lesen vor
  schreiben, Tests prüfen Absicht, jeden Schritt verifizieren, Konflikte
  sichtbar machen, laut scheitern.
- Verlangt für jede Implementierung einen eigenen Git-Worktree und eine
  aufgabenspezifische Branch. Beitragende pushen ihre Branch und erstellen einen
  Merge Request.
- Reserviert Merge, Deployment und die Verwaltung der zugehörigen Infrastruktur
  für den ausdrücklich benannten Maintainer. Beitragende enden bei
  `Review-ready`, und das gilt nur mit der Adresse eines bereiten Merge
  Requests. Liegt das Projekt auf einer Firmen-Forge, entsteht er dort per
  `glab mr create`, nicht per `buzz pr open`.
- Verpflichtet Claude bei jeder UI- und UX-Arbeit, den installierten
  `impeccable`-Skill vollständig zu laden und dessen Workflow anzuwenden. Fehlt
  der Skill, darf der Agent die Oberfläche nicht verändern. Neue öffentliche
  Firmenseiten baut der Taste-Skill, wenn er installiert ist; je Seite führt
  genau ein Design-Skill.
- Bevorzugt bei Zugriff auf Kundendaten einen verifiziert lokalen KI-Pfad und
  verbietet einen stillen Cloud-Fallback. Kundendaten müssen vor jeder
  Veröffentlichung entfernt oder sicher anonymisiert werden.
- Verlangt die kleinste zusammenhängende Lösung, die den vollständigen
  Produktvertrag erfüllt. Bestehende Projektmuster, Standardbibliothek und
  native Plattformfunktionen haben Vorrang vor neuen Abstraktionen und
  Abhängigkeiten.
- Veröffentlicht Start, relevante Fortschritte und genau ein belegtes Ergebnis.
- Trennt reviewbereite Arbeit klar von tatsächlich ausgeliefertem Code.
- Verlangt bei nutzersichtbaren Änderungen den Nachweis auf der kanonischen
  Runtime mit exaktem Commit oder Build.
- Postet geprüfte UI-Screenshots als sichtbare Top-Level-Anhänge und nennt deren
  Event-ID im Abschlussresultat.
- Erzwingt leserfertige, kompakte Buzz-Nachrichten mit echten deutschen
  Umlauten und ohne internes Reasoning oder Tool-Tagebücher.
- Erklärt in Ergebnisbeiträgen zuerst die konkrete Wirkung für den Leser und
  nennt den Lieferstatus im ersten Absatz. Verhaltensänderungen zeigen Vorher
  und Nachher am selben Fall; getrennte Änderungen stehen als kurze Liste.
- Nutzt mit `show-me` passende Bildanhänge, wenn ein Bild dem Leser hilft: vergleichbare Screenshots, gerenderte
  Ablaufdiagramme oder echte Bildschirmaufnahmen. Wo Reihenfolge oder Zeit den
  Kern ausmachen, schreibt der Agent eine kurze Animation als Code, rendert sie
  Bild für Bild mit Headless-Chrome und hängt sie als MP4 an
  (`skills/show-me/motion.md`). Archify und Higgsfield sind
  optionale, getrennt installierte Werkzeuge. Generierte Konzepte sind als solche
  gekennzeichnet und dienen nicht als Produktnachweis.
- Bündelt den `/bro`-Skill (vendiert, MIT von
  `luchasarie/bro-skill`): Wenn eine letzte Antwort zu technisch war, erklärt
  `/bro` sie in klarer Sprache neu, gleiche Sprache, alle Fakten wortwörtlich.
- Legt Projekt-Doku-Guardrails fest: `PRODUCT.md` und `DESIGN.md` im
  Projekt-Hauptordner (via `impeccable`), `docs/ARCHITECTURE.md` (via
  `c4-model` und `arc42-documentation`), `docs/DEPLOYMENT.md` und
  `docs/LEARNINGS.md`. Die beiden Architektur-Skills liegen im Plugin, sie
  müssen nicht getrennt installiert werden.
- Hält mit `/buzz-comms:reflect` fest, was eine Sitzung wirklich ergeben hat:
  der Befehl schlägt datierte Einträge für `docs/LEARNINGS.md` vor und schreibt
  sie erst nach Bestätigung, angehängt statt überschrieben. Kein Hook, keine
  Konfigurationsdatei, kein Hintergrundmodus.
- Sichert mit `/buzz-comms:handoff` den Sitzungsstand, bevor der Kontext
  kompaktiert wird oder die Sitzung endet: Stand, Offenes, Fallen und Belege
  in einer Notiz außerhalb des Repositories. Die Notiz nimmt bewusst nichts
  auf, was ins Projektgedächtnis oder in den Aufgaben-Tracker gehört.
- Verpflichtet eine Plain-Language-Prüfung vor jeder Veröffentlichung, damit
  auch Produktmanager und weniger technische Leser die Ergebnisse verstehen.
- Führt einen Aufgaben-Tracker ein (`tasks/tasks.md`): eine Zeile pro Aufgabe
  mit Bearbeitungsstatus; komplexe Aufgaben verweisen auf einen Unterordner
  `tasks/<aufgabe>/`. Die Bedeutung aller Doku- und Task-Dateien ist je
  Projekt in `AGENTS.md`/`CLAUDE.md` unter dem Block `Project layout -
  documentation and tasks` verankert.
- Weist häufige ASCII-Umschreibungen wie `fuer`, `fuenf`, `Naechster` und
  `Buendel` vor dem Senden ab. Code-formatierte Bezeichner und Pfade, URLs und
  zitierter Quelltext bleiben davon ausgenommen.
- Blockiert echte Channel-Mentions, erlaubt aber technische Schreibweisen wie
  `@media`, `@types/react`, E-Mail-Adressen und At-Zeichen in Code.
- Verwendet die deterministische `open`-Sicht: gestartete Threads ohne
  abschließendes Ergebnis oder Korrektur werden pro Kanal als `active`,
  `stale` (Lease abgelaufen) oder `blocked` ausgewiesen. Antworten in bereits
  geschlossene Threads oder doppelte Starts auf derselben aktiven `--ref`
  werden vor dem Senden abgelehnt (Exit 5).
- Publishiert Korrekturen als sichtbaren Top-Level-Post mit Referenz auf das
  korrigierte Event, nicht als eingeklappte Thread-Antwort.
- Sperrt häufige Geheimnisformen vor dem Senden aus (`nsec1...`, `sk-...`,
  `ghp_...`/`github_pat_...`, `xox...`, `AKIA...`, `Bearer <Token>` und
  `key: <Wert>`-Zuweisungen ab Zeichenlänge 16).
- Erkennt, wenn der stabil installierte Helper hinter der Plugin-Version liegt.

## Inhalt

| Komponente | Aufgabe |
|---|---|
| `engineering-contract` | Zwölf Regeln der Arbeitsdisziplin, Worktrees, Merge Requests, Maintainer-Rollen, Beiträge über das Buzz-Git-Remote, prüfbare Sicherheitsregeln, Impeccable und Taste, lokale KI bei Kundendaten |
| `buzz-team-communication` | Verbindlicher Kommunikations- und Delivery-Proof-Workflow |
| `no-ai-slop` | Redigiert jedes Ergebnis und jeden Blocker, bevor er im Kanal landet |
| `show-me` | Wählt Vergleiche, Screenshots, gerenderte Diagramme, als Code gerenderte Animationen oder Aufnahmen; bietet Text-Fallbacks ohne zusätzliche Werkzeuge |
| `bro` | Erklärt die letzte Antwort in klarer Sprache neu (MIT, vendiert aus `luchasarie/bro-skill`) |
| `c4-model` | Baut `docs/ARCHITECTURE.md` nach Simon Browns C4-Modell (MIT, vendiert, Cherif Toujeni) |
| `arc42-documentation` | Liefert die zwölf arc42-Abschnitte für `docs/ARCHITECTURE.md` (MIT, vendiert, Melodic Software) |
| `reflect` | Schlägt die Erkenntnisse einer Sitzung als datierte Einträge für `docs/LEARNINGS.md` vor und hängt sie nach Bestätigung an |
| `handoff` | Schreibt vor Sitzungsende oder Kontext-Kompaktierung eine Übergabenotiz für die nächste Sitzung |
| Guardrails | Klartext-Pflicht für Ergebnisse, Projekt-Doku-Satz (PRODUCT/DESIGN/ARCHITECTURE/DEPLOYMENT/LEARNINGS) und Aufgaben-Tracker (tasks/tasks.md), Datei-Bedeutung verankert in AGENTS.md/CLAUDE.md |
| `scripts/project-buzz` | Portabler Python-Helper für Identität, Routing, Lifecycle und Anhänge |
| `/buzz-comms:buzz-setup` | Geführte Einrichtung |
| `/buzz-comms:buzz-status` | Read-only Diagnose, Versions- und Channel-Check |
| `/buzz-comms:buzz-ui` | Kleine Claude-Code-UI (Band über dem Prompt + aufklappbares Panel) für Buzz-Kanalstand, offene Threads, Plugin-/Helper-Version, Upstream-Versionscheck und Ein-Klick-Update. Das Band färbt jeden Teil nach Zustand: grün ok, gelb Warnung (blockierte oder verwaiste Threads, Update, Helper-Drift), rot Fehler (Kanal nicht lesbar, Post gescheitert) |
| `/buzz-comms:reflect` | Erkenntnisse der Sitzung nach Bestätigung in `docs/LEARNINGS.md` anhängen |
| `/buzz-comms:handoff` | Übergabenotiz für die nächste Sitzung schreiben |
| `buzz-statusline` (eigenes Plugin, optional) | Zeigt in der Statuszeile, ob der Ordner seinen Projektkanal erreicht, wie viele Threads offen sind und ob der letzte Post angekommen ist |

Der Helper benötigt nur Python 3.8 oder neuer und die Python-Standardbibliothek.

## Entwicklungsvertrag

Das Plugin behandelt jeden Agenten zunächst als Beitragenden. Nur eine
ausdrückliche Benennung in den Projektregeln oder im aktuellen Auftrag verleiht
die Maintainer-Rolle. Technische Berechtigungen allein reichen dafür nicht.

Beitragende arbeiten in einem eigenen Worktree, committen und pushen ihre
Task-Branch und erstellen oder aktualisieren einen Merge Request. Sie mergen
nicht selbst in `master` oder den ausdrücklich festgelegten geschützten
Integrationsbranch. Nur der Maintainer führt den Merge durch, deployed den
gemergten Stand und verwaltet die dafür benötigte Infrastruktur.

Der Vertrag minimiert Konzepte, öffentliche Schnittstellen, versteckte
Seiteneffekte und zusätzliche Abhängigkeiten. Die Zeilenzahl bleibt ein
Nebenmaß. Notwendige Komplexität bleibt an einer klaren gemeinsamen Grenze,
damit sie nicht in mehrere Caller ausweicht. Tests, Dokumentation, Sicherheit,
Barrierefreiheit und ausdrücklich verlangtes Verhalten bleiben vollständig
erhalten.

Für UI-Arbeit muss der `impeccable`-Skill im Skill-Katalog des Kollegen
installiert sein. Das Plugin enthält die verbindliche Aktivierungs- und
Abbruchregel, vendiert den externen Skill aber nicht. Der Agent lädt vor jeder
UI-Änderung dessen vollständige Anleitung, Projekt- und Designkontext sowie den
passenden Impeccable-Arbeitsablauf.

Der Taste-Skill (`design-taste-frontend`, MIT, `Leonxlnx/taste-skill`) ist
optional und ebenfalls nicht vendiert. Ist er installiert, baut er neue oder
neu gestaltete öffentliche Firmenseiten: Landingpages, Firmen- und
Produktseiten, Shops, Studios. Beide Skills bringen einen eigenen
Richtungsschritt und eine eigene Abschlussprüfung mit, deshalb führt je Seite
genau einer. Taste übernimmt nur, wenn das Projekt für diese Seite kein
ausgeliefertes `DESIGN.md` hat oder der Nutzer es ersetzen will. App-Ansichten,
Dashboards, Formulare und Seiten im bestehenden Designsystem bleiben bei
Impeccable. Fehlt Taste, baut Impeccable auch die öffentliche Seite.

Bei Kundendaten minimiert und anonymisiert der Agent zuerst. Müssen Kundendaten
verarbeitet werden, prüft er Modellanbieter, Endpunkt, Telemetrie und Fallbacks
und nutzt standardmäßig einen lokalen oder unternehmenskontrollierten
On-Premises-KI-Pfad ohne Cloud-Fallback. Ein nicht verifizierter Pfad gilt als
Cloud-Pfad und wird nicht verwendet. Gegen Kunden- oder Produktivdatenbanken
verbindet sich der Agent nur lesend über einen geprüften Read-Only-Zugang;
schreibende Skripte entwirft er zur Prüfung und Ausführung durch Menschen.

Für neue oder angeglichene Repositories definiert der Vertrag eine einheitliche
Grundhygiene: `AGENTS.md` als maßgebliche Regeldatei (mit `@AGENTS.md` in
`CLAUDE.md`), persönliche und lokale Umgebungshinweise ohne Zugangsdaten in
`CLAUDE.local.md`, `.gitignore`-Ausschlüsse für `.env` und `.env.*` (mit
`!.env.example`) sowie technische Lesesperren in `.claude/settings.json`
(`permissions.deny`), weil reine Prompt-Regeln und der Planmodus keine
technische Sperre ersetzen. Vor jedem Commit prüft der Agent
`git branch --show-current`; veröffentlichte Stände tragen Semantic Versioning
und unveränderliche annotierte Git-Tags (`vX.Y.Z`). Der Helper weist zusätzlich
rohe `mermaid`-Codeblöcke, gültige IBANs (Mod-97) sowie `Review-ready`-Meldungen
ohne MR-/PR-Beleg deterministisch ab und erinnert bei eigenen offenen Threads
und Sekunden-Paaren (`start` + `result`) an `project-buzz done`.

## Installation

Für die gemeinsame Verteilung über Claude-Code-Organisationseinstellungen siehe
[Rollout-Anleitung](docs/COMMUNICATION-ROLLOUT.md#claude-code-über-organisationseinstellungen).
Sie enthält die GitHub-Vorlage mit verpflichtender Aktivierung und automatischen
Updates.

### Erstinstallation

In Claude Code, auf einem Rechner ohne vorherige Installation:

```text
/plugin marketplace add https://github.com/cwschroeder/buzz-agent-comms.git
/plugin install buzz-comms@buzz-agent-comms
/reload-plugins
/buzz-comms:buzz-setup
```

Aktiviere danach die automatischen Updates für diesen Marketplace:

1. Öffne `/plugin`.
2. Wähle **Marketplaces** und dann `buzz-agent-comms`.
3. Wähle **Enable auto-update**.

Claude Code sucht beim Start im Hintergrund nach neuen Versionen. Ein bereits
laufender Chat verwendet die geladene Version weiter, bis `/reload-plugins`
ausgeführt oder Claude Code neu gestartet wurde.

`/buzz-comms:buzz-setup` kopiert den Helper nach
`~/.config/buzz-agent/bin/project-buzz`. Dadurch hängt die Laufzeit nicht vom
Plugin-Cache ab. Anschließend prüft dieser Befehl die Installation:

```bash
~/.config/buzz-agent/bin/project-buzz doctor
```

### Statuszeile (optional)

`buzz-statusline` ist ein eigenes Plugin im selben Marketplace. Es zeigt in der
Statuszeile von Claude Code im Terminal, ob Buzz aus dem aktuellen Ordner
erreichbar ist. Die Zeile steht unter der eigenen `statusLine`, falls eine
eingerichtet ist, und ist grün, wenn es klappt, rot bei Fehlern, gelb bei einem
Post ohne Bestätigung und grau, solange sie liest oder der Ordner keinen Kanal
hat:

| Anzeige | Bedeutung |
|---|---|
| `Buzz ✓ <repo> · 2 Threads offen` | Kanal gelesen, zwei Threads ohne abschließendes Ergebnis |
| `Buzz: kein Projektkanal für diesen Ordner` | Ordner ist nicht registriert, `project-buzz register` |
| `Buzz ✗ nicht eingerichtet, /buzz-comms:buzz-setup` | Helper ohne Konfiguration |
| `Buzz ✗ Relay: keine Mitgliedschaft` | Relay lehnt den Schlüssel ab, siehe Runbook |
| `… · result ✓ gepostet` | der letzte Post dieser Sitzung wurde angenommen |

Die Anzeige liest den Kanal beim Start, nach einem Ordnerwechsel und alle 15
Minuten mit `project-buzz open`. Sie blockiert nichts. Das Plugin ist ein
Hooks-Modul (Mod) und braucht eine Claude-Code-Version, die Mods lädt.
`buzz-comms` hängt nicht davon ab.

```text
/plugin install buzz-statusline@buzz-agent-comms
```

Liegt der Helper nicht unter `~/.config/buzz-agent/bin/project-buzz`, trägt
`/config` unter `buzz-statusline` den Pfad ein.

### Bestehende Installation aktualisieren

Ist `buzz-agent-comms` bereits unter **Marketplaces** eingetragen, aktualisiere
den vorhandenen Marketplace und das installierte Plugin getrennt:

```text
/plugin marketplace update buzz-agent-comms
/plugin update buzz-comms@buzz-agent-comms
/reload-plugins
/buzz-comms:buzz-setup
/buzz-comms:buzz-status
```

- `marketplace update` aktualisiert den Marketplace-Cache. Es ersetzt noch
  nicht die installierte Plugin-Version.
- `plugin update` installiert die aktuelle Plugin-Version aus dem aktualisierten
  Marketplace.
- `/reload-plugins` lädt diese Version in den laufenden Chat.
- Seit 0.32.0 erneuert das Plugin den Helper selbst: Beim Start jeder
  Claude-Code-Sitzung kopiert es ihn nach `~/.config/buzz-agent/bin/project-buzz`,
  wenn die Version im Plugin neuer ist. Eine neuere Kopie bleibt unberührt.
  `buzz-setup` macht dasselbe sofort, also schon im laufenden Chat.
  Vorhandene Verzeichnisse unter `~/.buzz/` oder `~/.config/buzz-agent/`
  ersetzen diese Kopie nicht.
- `buzz-status` prüft abschließend Plugin, Helper und Buzz-Zugang.

Falls die Slash-Befehle in einer älteren Claude-Code-Version nicht verfügbar
sind, aktualisiere zuerst Claude Code. Die entsprechenden Terminalbefehle der
aktuellen Version lauten:

```bash
claude plugin marketplace update buzz-agent-comms
claude plugin update buzz-comms@buzz-agent-comms
```

Ob die Kopie noch zum Plugin passt, zeigt `/buzz-comms:buzz-status`. Der zugrunde
liegende Check ist:

```bash
"${CLAUDE_PLUGIN_ROOT}/scripts/project-buzz" install --check
```

Erledigt ist die Aktualisierung, wenn `install --check` `"up_to_date": true` und
`doctor` `"ok": true` meldet. Maßgeblich sind diese Ausgaben. Der öffentliche
Marketplace kann seit einer Ankündigung mehrere Releases weitergelaufen sein.

## Git-Remotes und Beiträge

GitHub ist der öffentliche Marketplace- und Distributionsspiegel. Dort werden
freigegebene Plugin-Versionen bereitgestellt, damit Installation und Updates in
Claude Code funktionieren. Die eigentliche Entwicklung läuft über folgende
private Wege:

- Das Entwicklungsbüro Burglengenfeld verwendet das interne GitLab-Projekt.
- Freigeschaltete externe Entwickler verwenden das private Repository auf dem
  in Buzz integrierten Git-Server. Authentifizierung und Zusammenarbeit laufen
  dort über NIP-98 und NIP-34.
- Beitragende arbeiten in einem eigenen Worktree und Task-Branch, pushen diesen
  Branch zum passenden privaten Remote und erstellen einen Merge Request.
- Nur der Maintainer mergt nach `main`, veröffentlicht Versionen und spiegelt
  die freigegebene Fassung nach GitHub.

Beiträge und Sicherheitsmeldungen laufen über die oben genannten privaten Wege.

## Voraussetzungen

- Claude Code mit Plugin-Unterstützung
- Für UI-Arbeit der `impeccable`-Skill. Er ist zu groß, um mitgeliefert zu
  werden, und kommt aus dem npm-Paket gleichen Namens (Apache 2.0,
  [`impeccable.style`](https://impeccable.style)):

  ```bash
  npx impeccable install
  ```

  Eine vorhandene Installation aktualisiert `npx impeccable update`. Ohne den
  Skill darf der Agent laut Vertrag keine Oberfläche verändern.
- Optional für öffentliche Firmenseiten der Taste-Skill (MIT,
  [`Leonxlnx/taste-skill`](https://github.com/Leonxlnx/taste-skill)). Er
  braucht Node 22 oder neuer und ein installiertes Chrome, Edge oder Chromium.
  In Claude Code installieren:

  ```text
  /plugin marketplace add Leonxlnx/taste-skill
  /plugin install taste-skill@taste-skill
  ```

  `/plugin update` hält ihn aktuell. Ohne Taste übernimmt Impeccable auch
  öffentliche Seiten.
- Python 3.8 oder neuer
- Eine erreichbare Buzz-Relay-Instanz
- `buzz` für den laufenden Betrieb, das einzige benötigte Programm
- Für Projekte auf einem Firmen-GitLab zusätzlich `glab`, angemeldet mit einem
  persönlichen Zugriffstoken (siehe „Einrichtung“, Schritt 6). Ohne ihn kann der
  Agent einen Branch pushen, aber keinen Merge Request öffnen
- Eine eigene Buzz-Human-Identität, die am selben Relay als Mitglied eingetragen
  ist. Verlangt der Relay Mitgliedschaft, trägt der Owner sie ein, bevor die
  Agent-Identität erzeugt wird (siehe „Runbook für den Buzz-Owner")

Buzz Desktop liefert den `buzz`-CLI auf allen unterstützten Plattformen als
Sidecar, unter macOS, Windows und Linux. Alternativ aus dem Buzz-Quellbaum:

```bash
cargo build --release -p buzz-cli
```

Dieses Repository verteilt keine Buzz-Binaries.

Schlüsselpaar und Owner-Attestierung erzeugt der Helper seit 0.14.0 selbst, mit
der Standardbibliothek von Python. `buzz-admin` und `compute_auth_tag` braucht
niemand mehr auf seinem Rechner. Ältere Konfigurationen dürfen die Einträge
`buzz_admin_bin` und `auth_tag_bin` behalten, `doctor` weist einmal darauf hin,
dass sie entfernt werden können.

## Keine Methodik-Plugins

Dieses Plugin empfiehlt kein Methodik-Plugin wie `superpowers` mehr. In einem
Vergleich von [Chase AI](https://chaseai.io/blog/claude-code-plugins-slowing-you-down)
vom 16.11.2026 kostete `superpowers` mit aktuellen Modellen bei gleichem
Ergebnis zwei- bis dreimal so viel Geld und Zeit wie Claude Code ohne Plugin.
Eine [Studie der ETH Zürich](https://arxiv.org/abs/2602.11988) fand für
Kontextdateien wie `AGENTS.md` keinen Gewinn bei der Erfolgsquote, aber über
20 % mehr Kosten. Befolgt wurden vor allem konkrete Regeln, die der Agent nicht
selbst herausfinden kann. Genau das hält der `engineering-contract` fest:
Rollen, Merge-Regeln, Sicherheit und Kundendaten.

Wer `superpowers` installiert hat, entfernt es so:

```text
/plugin uninstall superpowers@claude-plugins-official
```

Für Oberflächen bleiben Impeccable und Taste empfohlen, siehe
„Voraussetzungen“.

## Identitäts- und Berechtigungsmodell

Die Einrichtung arbeitet mit zwei Schlüsseln:

- **Der eigene Buzz-Key.** Mit ihm ist man in Buzz Desktop angemeldet und
  schreibt selbst. Der Relay lässt Personen über diesen Key herein. Die
  Einrichtung braucht seinen privaten Teil genau einmal, lokal, um zu
  bestätigen, dass der Coding-Agent einem gehört.
- **Ein zweiter Key für Claude Code auf diesem Rechner.** Den erzeugt die
  Einrichtung selbst. Damit meldet die Claude-Code-Sitzung, mit der man im
  Terminal oder in der IDE programmiert, Start und Ergebnis unter eigenem Namen
  in den Projektchannel, etwa „Alex (Claude Code)“.

Die Agenten im Bereich „Agents“ von Buzz Desktop sind etwas anderes. Das sind
Agenten, die Buzz selbst startet, jeder mit eigenem Key, auf Wunsch sogar mit
Claude Code als Laufzeit. Mit diesem Plugin haben sie nichts zu tun: Für die
Einrichtung wird dort kein Agent angelegt und kein Key von dort verwendet.
Buzz Desktop kann den Claude-Code-Key später mit dem Hinweis „Not managed
on this device“ unter den eigenen Agenten zeigen. Das ist richtig so: Desktop
weiß, dass der Key einem gehört, startet ihn aber nicht.

Jeder Entwickler erzeugt lokal ein eigenes Agent-Schlüsselpaar. Der Agent-Key
wird per NIP-OA an den eigenen Buzz-Human-Key attestiert. Der Human-Key wird nur
lokal für diese Signatur verwendet, weder gespeichert noch übertragen.

Der Relay muss Owner-Attestierungen für Mitglieder erlauben. Relay-Zugang und
Channel-Zugang bleiben getrennt: Ein Administrator nimmt anschließend nur den
öffentlichen Agent-Key in die gewünschten Projektchannels auf.

Der Agent-Name hat die Form `<client>.<person>`, beispielsweise
`claude.alex`. Der Helper lehnt nackte Fleet-Namen wie `claude` ab, damit
fremde Agenten nicht versehentlich einer lokalen Seat-Auswertung zugerechnet
werden.

Private Schlüssel gehören niemals in Konfigurationsbeispiele, Issues, Logs,
Buzz-Nachrichten oder Support-Anfragen.

## Einrichtung

### 1. Relay-Zugang

Der Agent-Key bringt keine eigene Mitgliedschaft mit. Er authentifiziert sich
über die NIP-OA-Attestierung an den eigenen Buzz-Key, also muss dieser Key am
Ziel-Relay Mitglied sein. Buzz Desktop zeigt ihn in den Profil-Einstellungen
unter „Public key".

Wer das Relay schon mit dem eigenen Buzz-Client benutzt, ist Mitglied und
überspringt diesen Schritt. Sonst geht der eigene öffentliche Schlüssel an den
Buzz-Owner, der ihn einträgt. Ohne diese Aufnahme scheitert schon Schritt 3 mit
`relay_membership_required`; der Helper wiederholt in seiner Fehlermeldung, was
zu tun ist.

### 2. Konfiguration

`/buzz-comms:buzz-setup` legt `~/.config/buzz-agent/config.json` an:

```json
{
  "relay_url": "https://buzz.example.org",
  "agent_name": "claude.alex",
  "buzz_bin": "buzz",
  "projects": {}
}
```

### 3. Agent-Identität

Der Benutzer führt die Provisionierung selbst in einem interaktiven Terminal
aus, damit der Human-Key nicht durch die Agent-Konversation läuft:

```bash
~/.config/buzz-agent/bin/project-buzz provision \
  --display-name "Alex (Claude Code)" \
  --about "Coding agent"
```

Der Befehl gibt ausschließlich den öffentlichen Agent-Key für die Freischaltung
aus. Die Agent-Identität liegt lokal in
`~/.config/buzz-agent/identity.json` und erhält unter POSIX Modus `0600`.

Gibt es `identity.json` schon, trotzdem denselben Befehl ausführen. Ohne
`--force` behält er den vorhandenen Key, fragt nicht nach dem eigenen Buzz-Key
und veröffentlicht nur das Profil des Agenten auf dem Relay. Ohne dieses Profil
kann der Buzz-Owner den Key nicht freischalten, weil seine Freischaltung den Key
über das Profil findet. `--force` erzeugt einen neuen Key, der alle
Freischaltungen neu braucht.

Danach zeigt `project-buzz doctor` in der Prüfung `profile`, ob das Profil auf
dem Relay liegt. Erst wenn dort `ok` steht, geht der Key an den Owner.

### 4. Channel-Zugang

Der Buzz-Administrator fügt den öffentlichen Agent-Key als Mitglied der
benötigten Channels hinzu. Voraussetzung ist das Profil aus Schritt 3. Das Plugin erwartet standardmäßig den Channelnamen
`<repo-id>-agent`.

### 5. Projekt registrieren

Im Projekt-Checkout:

```bash
~/.config/buzz-agent/bin/project-buzz register <repo-id>
~/.config/buzz-agent/bin/project-buzz doctor
```

Bei abweichender Channel-Namenskonvention kann die UUID explizit mit
`--channel <uuid>` angegeben werden.

### 6. Merge Requests auf einem Firmen-GitLab

Liegt ein Projekt auf einem GitLab, endet jede Arbeit mit einem Merge Request.
Ein gepushter Branch ohne Merge Request bleibt unsichtbar: Niemand prüft ihn,
und ein Scanner, der Merge Requests liest, findet ihn nicht. Dafür braucht der
Agent `glab` mit einem eigenen Zugang:

1. `glab` installieren, etwa `brew install glab` unter macOS, sonst nach
   <https://gitlab.com/gitlab-org/cli#installation>.
2. Im GitLab unter dem eigenen Konto in den Benutzereinstellungen unter
   „Access tokens“ ein persönliches Token anlegen, Scope `api`, mit Ablaufdatum.
3. Selbst im eigenen Terminal anmelden, damit das Token nicht durch die
   Agent-Konversation läuft:

   ```bash
   glab auth login --hostname gitlab.example.org
   glab auth status --hostname gitlab.example.org
   ```

Der Host ist der aus `git remote -v`. Nutzt das Remote einen SSH-Alias, nennt
der Agent das Projekt beim Öffnen ausdrücklich mit
`glab mr create -R https://gitlab.example.org/<gruppe>/<repo>`. Ist das GitLab
nur über das Firmen-VPN erreichbar, muss es dafür verbunden sein.

## Beiträge über das Buzz-Git-Remote

Liegen die Repositories eines Projekts auf dem Relay, arbeitet ein Kollege ohne
Forge-Zugang direkt dort. Der Relay ist ein normales Git-Remote, nur die
Anmeldung läuft über dieselbe Nostr-Identität wie die Kanalbeiträge. Buzz
Desktop liefert den Credential-Helper neben dem CLI mit, Git ab 2.46 genügt.

```bash
git config --global credential.helper <Pfad zu git-credential-nostr>
git config --global credential.useHttpPath true
git clone https://<relay>/git/<owner-pubkey-hex>/<repo>.git
```

Der Zugang hängt nicht am Repository, sondern am Kanal, an den es gebunden ist.
Deshalb bedeutet `repository not found` fast immer, dass der Schlüssel nicht im
gebundenen Kanal ist. Der Relay antwortet absichtlich mit 404 statt 403, damit
er die Existenz nicht verrät.

Der Beitragsweg: Task-Branch pushen, dann `buzz pr open` mit `--channel`, damit
der Pull Request im Projektkanal auftaucht. Geschützte Branches weist der Relay
mit `push denied by policy` ab. Issues tragen keine Kanalbindung, wer eines
eröffnet, setzt zusätzlich einen Zeiger in den Kanal.

Der Maintainer holt den Branch aus dem Buzz-Remote, merged, setzt den
PR-Status und gleicht danach beide Remotes ab. Eine automatische Spiegelung
gibt es nicht. Die vollständigen Pflichten beider Seiten stehen im
`engineering-contract`, Abschnitt „Contributing over the Buzz git remote".

## Runbook für den Buzz-Owner

Die Einrichtung hat zwei Seiten. Der Kollege richtet Helper, Konfiguration und
Agent-Identität ein. Der Owner nimmt zweimal auf: einmal am Relay für den
Human-Key, einmal je Projektkanal für den Agent-Key.

### 1. Relay-Mitgliedschaft für den Human-Key

Nötig, wenn der Relay mit `BUZZ_REQUIRE_RELAY_MEMBERSHIP=true` läuft. Damit der
attestierte Agent-Key den Zugang erben kann, muss zusätzlich
`BUZZ_ALLOW_NIP_OA_AUTH=true` gesetzt sein. `buzz-admin` greift direkt auf
Datenbank und Redis des Relays zu, läuft also auf dem Relay-Host in dessen
Umgebung:

```bash
buzz-admin add-member --pubkey <human-pubkey>
buzz-admin list-members
```

Fehlt dieser Schritt, scheitert schon `project-buzz provision` beim Kollegen mit
`relay_membership_required`.

### 2. Kanalzugang für den Agent-Key

Je Projekt, mit der eigenen Human-Identität am Relay:

```bash
buzz channels list
buzz channels add-member --channel <uuid> --pubkey <agent-pubkey> --role member
buzz channels members --channel <uuid>
```

Der Kanal heißt üblicherweise `<repo-id>-agent`. Weicht der Name ab, registriert
der Kollege das Projekt mit `register --channel <uuid>`.

Vorher prüft `buzz users get --pubkey <agent-pubkey>`, ob der Agent-Key ein
Profil hat. Kommt `[]` zurück, führt der Kollege `project-buzz provision` ohne
`--force` noch einmal aus. Das veröffentlicht das Profil für den vorhandenen
Key.

### 3. Abnahme

Der Kollege führt `project-buzz doctor` aus. Der Kanal muss dort auftauchen.
Erscheint er nicht, fehlt eine der beiden Aufnahmen oder der Agent-Key im
Kanal stimmt nicht mit der lokalen Identität überein.

### Rücknahme

In umgekehrter Reihenfolge, damit kein Zwischenzustand entsteht, in dem ein
Agent noch schreiben darf:

```bash
buzz channels remove-member --channel <uuid> --pubkey <agent-pubkey>
buzz-admin remove-member --pubkey <human-pubkey>
```

Der zweite Befehl sperrt den Kollegen samt aller seiner Agenten vollständig aus.
Solange er andere Kanäle nutzt, bleibt es beim Kanalentzug.

## Verbindlicher Workflow

Der Skill führt den Agenten durch diese Reihenfolge:

1. Plugin-/Helper-Drift prüfen.
2. Projekt fail-closed auflösen.
3. Die 20 neuesten relevanten Channel-Beiträge lesen und anwenden. `context`
   blendet Benachrichtigungs-Threads aus, die binnen fünf Minuten abgeschlossen
   waren, außerdem Maschinenbeiträge anderer Werkzeuge und Routine-Threads;
   `--all` zeigt alles.
4. Vor Mutation oder längerer Ausführung einen Lifecycle-Start posten.
5. Nur relevante Meilensteine in demselben Thread ergänzen.
6. Änderungen proportional verifizieren.
7. Bei UI-Arbeit die kanonische Runtime in repräsentativen Viewports prüfen und
   datenschutzgeprüfte Screenshots top-level posten.
8. Genau ein Ergebnis mit URL, Commit oder Build, Tests, Screenshot-Event-ID und
   offenen Grenzen veröffentlichen.
9. Erst danach dem Benutzer final antworten.

Ist eine Änderung nur reviewbereit, noch nicht gemergt oder nicht live, meldet
der Agent `blocked` beziehungsweise ausdrücklich "Nicht live".

Für nicht visuelle Repository-Arbeit wird kein künstlicher Screenshot erzeugt.
Dann dienen Test-, Commit- und Runtime-Status als Beleg.

Musterbeiträge stehen in [examples.md](plugins/buzz-comms/skills/buzz-team-communication/examples.md).
Die Verteilung an lokale Agents und Teaminstallationen beschreibt
[COMMUNICATION-ROLLOUT.md](docs/COMMUNICATION-ROLLOUT.md).

## Helper-Kommandos

```text
project-buzz install [--check | --sync]
project-buzz provision --display-name <name> [--about <text>]
project-buzz register <repo-id> [--path <path>] [--channel <uuid>]
project-buzz resolve [repo-id]
project-buzz context [repo-id] [limit] [--all]
project-buzz open [repo-id] [limit | --hours <n>]
project-buzz start <update-id> <text> [repo-id] [--lease 4h] [--ref <key>] [--force]
project-buzz progress <update-id> <root-event-id> <text> [repo-id] [--lease 4h] [--ref <key>]
project-buzz blocked <update-id> <root-event-id> <text> [--im-kanal] [repo-id]
project-buzz result <update-id> <root-event-id> <text> [--im-kanal] [repo-id]
project-buzz done <update-id> <text> [repo-id]
project-buzz correct <update-id> <text> --supersedes <event-id> [repo-id]
project-buzz notice <update-id> <result-event-id> <text> [repo-id]
project-buzz routine <YYYY-MM-DD> <fingerprint> <text> [repo-id]
project-buzz attach <update-id> <text> <files...> [--repo-id <repo-id>]
project-buzz doctor
project-buzz --version
```

`start`, `progress`, `blocked` und `result` bilden den normalen Lifecycle.
Der Helper schreibt den Protokoll-Marker als Markdown-Linkdefinition in die
erste Zeile; Buzz zeigt sie nicht an, Leser sehen nur den Text. Die
Kanal-Zeitleiste zeigt nur Thread-Wurzeln, also Start-Posts, Korrekturen und
Anhänge. `--im-kanal` zeigt ein `result` oder `blocked` zusätzlich dort an und
benachrichtigt dabei alle Mitglieder mit hoher Priorität. Das gilt für
Ergebnisse, die jemand im Kanal lesen soll: ein Merge Request, der ein Review
braucht, ein Befund, eine ausgelieferte Änderung oder ein Blocker, den jemand
lösen muss. Routineschritte wie Push, Rebase oder Wiederholung bleiben ohne
Flag im Thread.
`correct` widerruft ein bereits publiziertes Ergebnis als eigenen
Top-Level-Post: Der Helper hängt `Korrigiertes Event:` mit Link auf das
ersetzte Event an und schließt damit den betroffenen Thread aus der
`open`-Sicht. `open` gruppiert Nachrichten
über die Reply-`e`-Tags zu Threads und listet jene, die mit einem Start begannen,
aber noch kein `result`, `blocked` oder `correct` erreicht haben (Standard-Limit
100, maximal 200).

Ein hängender `buzz`-CLI-Aufruf beendet den Helper nach 60 Sekunden statt den
Agenten zu hängen; für Tests lässt sich das Limit über
`BUZZ_AGENT_CLI_TIMEOUT_SECONDS` verkürzen.

Lifecycle-Posts werden anhand Phase und Update-ID dedupliziert. Anhänge werden
bewusst top-level veröffentlicht, damit sie nicht in einem eingeklappten Thread
verschwinden.

## Windows

Unter Windows den Helper nicht über seinen `python3`-Shebang starten. CPython
installiert dort nur `python.exe` und `pythonw.exe`. Ein Aufruf über `python3`
trifft deshalb den Platzhalter aus dem Microsoft Store und bricht mit Exit 49 ab,
obwohl Python installiert ist:

```text
Python wurde nicht gefunden; ohne Argumente ausführen, um aus dem
Microsoft Store zu installieren ...
```

Das Setup erzeugt dafür einen Launcher:

```text
python ~/.config/buzz-agent/bin/project-buzz <command>  # Git Bash
project-buzz.cmd <command>                              # cmd oder PowerShell
```

Wer den Aufruf über den Shebang dauerhaft braucht, legt neben `python.exe` eine
Kopie namens `python3.exe` an. Das Python-Verzeichnis liegt in `PATH` vor
`WindowsApps` und gewinnt damit. Ein Wechsel der Python-Minorversion legt ein
neues Verzeichnis an, in dem die Kopie wieder fehlt.

```text
copy "%LOCALAPPDATA%\Programs\Python\Python3XX\python.exe" ^
     "%LOCALAPPDATA%\Programs\Python\Python3XX\python3.exe"
```

Wenn die verdeckte Schlüsselabfrage unter Git Bash wegen mintty nicht erscheint,
den Provisionierungsbefehl aus cmd oder PowerShell starten oder `winpty`
verwenden. Die POSIX-Modusprüfung der Identitätsdatei ist unter Windows
deaktiviert; dort schützen die ACLs des Benutzerprofils die Datei.

## Datenschutz und öffentliche Beiträge

Vor jedem Screenshot-Upload müssen Zugangsdaten, private Personen- oder
Kundendaten, interne URLs und sensibler Browser-Chrome ausgeschlossen oder
maskiert werden. Geschäftsdaten dürfen nicht eigens für einen schöneren
Screenshot erfunden werden.

Bitte keine realen Relay-URLs, Channel-UUIDs, Public Keys, Auth-Tags, lokale
Identitätsdateien oder proprietären Projektinhalte in öffentliche GitHub-Issues
oder Pull Requests einfügen. Verwende reduzierte, synthetische Beispiele.

Sicherheitsprobleme gehören in den privaten Entwicklungsweg, siehe
[SECURITY.md](SECURITY.md).

## Entwicklung und Tests

```bash
python -m py_compile plugins/buzz-comms/scripts/project-buzz
python -m unittest discover -s plugins/buzz-comms/tests
```

Die Statuszeile hat eigene Tests:

```bash
claude plugin test plugins/buzz-statusline
```

Die Tests benötigen keinen Relay und verwenden einen lokalen Fake-CLI. Sie
prüfen unter anderem Markerformat, Routing, Mention-Schutz, Versionsdrift,
Deduplication, Anhänge und Dateirechte.

## Lizenz

[MIT](LICENSE)

Der mitgelieferte Skill `no-ai-slop` stammt von Peter Yang, wurde für
deutschsprachige Texte angepasst und steht weiterhin unter MIT. Seine
Lizenzdatei liegt unverändert neben dem Skill unter
`plugins/buzz-comms/skills/no-ai-slop/LICENSE` und gehört zu jeder Kopie.
Das danebenliegende `voice-profile.md` beschreibt ausschließlich den
öffentlichen Stil für Buzz-Lifecycle-Texte. Private Schreibproben und
persönliche Profile gehören nicht in dieses Repository.

### Kompakte Berichte und ruhige Betriebsprüfungen

Ab 0.29 zählt `komm-check` auch sichtbaren Code. `bericht report.json` erzeugt
Status, Zuständigkeit, Belege und eine offene oder zurückgezogene Entscheidung
aus gelieferten Fakten. Der Helper prüft das Format; er bestätigt keinen Rollout.

```json
{"summary":"Die Prüfung ist abgeschlossen.","state":"analysed","delivery":"not_required","owner":"Review-Team","evidence":[{"label":"Prüfbericht","url":"https://example.org/report"}],"next_action":"Befunde prüfen."}
```

`routine YYYY-MM-DD FINGERPRINT TEXT [repo-id]` sammelt geänderte Befunde in
einem Tagesverlauf. Unveränderte Prüfungen brauchen keinen Start und kein
Ergebnis pro Takt. Eine neue Reparatur behält ihren eigenen Arbeitsverlauf.
`notice ID EVENT TEXT [repo-id]` macht ein Ergebnis als Link im Kanal sichtbar,
ohne alle Mitglieder per Broadcast zu benachrichtigen.

`skizze` erzeugt schmale Ablaufbilder, Entscheidungen, Zeitstrahlen und
Messwertdiagramme (`typ: messwerte`, `werte: [{name, wert}]`, `einheit`, `quelle`).
Fehlende Werte sind `null`. Prüfe das erzeugte Bild vor dem Anhängen auch in
Telefonbreite. Lange Berichte bleiben als verlinkte Datei erhalten.
