# MxAgile einrichten — Kurzweg

Diese Anleitung gilt für ein **vorhandenes Mendix-Projekt**. Das Framework-Repository ist eine separate Distribution; kopiere nicht dessen gesamten Inhalt oder Git-Historie in deine App.

## 1. Voraussetzungen prüfen

- PowerShell **7+** (`pwsh`), Git sowie Python mit pip.
- Ein Projektstamm mit genau einer Mendix-`.mpr`.
- Für spätere KI-Arbeit ein geeigneter KI-Host; für MCP-Arbeit eine funktionierende, projektgebundene Verbindung.
- Vor Änderungen vorhandene Arbeit sichern und den Git-Status prüfen. Git-Historie nicht löschen.

## 2. Öffentliches Setup verwenden

Im Terminal der MxAgile-Distribution ausführen; Beispielpfad ersetzen:

```powershell
pwsh -NoProfile -File .\mxagile-setup.ps1 -ProjectRoot "D:\Mendix\MeineApp"
```

Installation und Core-Update werden erkannt. Alternative Git-/Local-Distributionen und optionale Company Layers beschreibt [Installation und Update](docs/installation.md).

Lies das vollständige Ergebnis. Erfolgreich installierte Framework-Dateien beweisen noch keine Projektkompatibilität oder funktionierende MCP-Verbindung. Bei `HOST_CONFIG_CONFLICT` keine MCP-Datei löschen oder überschreiben: Eigentum und gewünschte Einrichtung erst klären. Fehlende Python-Abhängigkeiten mit dem ausgewählten Python anhand der installierten Requirements beheben, wie in der Detailanleitung beschrieben.

## 3. Projekt und KI-Sitzung öffnen

Öffne dein **installiertes Mendix-Projekt** im KI-Host und starte eine frische Sitzung. Bitte zunächst:

```text
Prüfe die MxAgile-Installation und den Projektzustand read-only.
Zeige mir die Voraussetzungen und den nächsten sicheren Schritt.
```

Projektspezifische Anweisungen gehören in `AGENT.md`; Kundenunterlagen und Mockups in `input-resources\`. Core, Company Layer und Generated-Dateien nicht per pauschalem Suche-und-Ersetze anpassen. Das Setup übernimmt Installer-/Generator-Schritte; separates `mxcli init` mit anschließender manueller `CLAUDE.md`-Reparatur ist **nicht** der normale MxAgile-Setupweg.

## 4. DevBoard starten

Im Stamm des installierten Mendix-Projekts:

```powershell
python -B .\.mxagile\tools\serve_project_board.py --project-root . --port 0 --open
```

Der Server gibt seine lokale URL aus. Bei ausbleibendem Browserstart diese URL selbst öffnen. Terminal offen lassen, mit **Strg+C** beenden. Das Board liest Projektinformationen; es startet nicht die Mendix-App und erteilt keine Freigaben.

## Weiter

- [README: Gesamtbild, erster Auftrag, Werkzeuge und Artefaktkarte](README.md)
- [Installation: Quellen, Updates, Ownership und Fehlerhilfe](docs/installation.md)
- [DevBoard: Voraussetzungen, Bedienung und Grenzen](docs/devboard.md)

**Legacy-Hinweis:** Die frühere Anleitung zum Kopieren des Templates, globalen Ersetzen von Platzhaltern und manuellen Zusammenfügen von Plattformdateien ist durch den kanonischen Setup-/Projektionsweg ersetzt. Company-Layer-spezifische Konfiguration erfolgt nach dessen eigener Anleitung, nicht durch Bearbeiten des allgemeinen Core.


