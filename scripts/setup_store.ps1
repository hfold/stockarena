# setup_store.ps1 - COLLEGA I DATI PRIVATI a una copia del codice (26/12/2026).
#
# Il codice e' nel repo pubblico, i dati (storico, portafogli, valutazioni, JSON del sito) in un repo privato.
# Questo script, lanciato dalla cartella del codice:
#   1. scarica il repo dei dati in store\ (se non c'e' gia')
#   2. crea i collegamenti data\ -> store\data e memory\ -> store\memory (junction di Windows: non servono
#      privilegi di amministratore; il codice continua a leggere e scrivere data\ come prima)
#   3. copia in web\ i JSON del sito presi da store\web (le pagine HTML restano quelle del codice)
# Poi i dati si salvano con:  python -m src.orchestrate.publish_store
#
# Uso:  powershell -ExecutionPolicy Bypass -File scripts\setup_store.ps1 [-DataRepo https://github.com/<utente>/<repo-dati>.git]

param(
    [string]$DataRepo = "https://github.com/hfold/stock_arena.git"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path "store\.git")) {
    git clone $DataRepo store
    if ($LASTEXITCODE -ne 0) { throw "git clone del repo dei dati non riuscito" }
}

foreach ($name in @("data", "memory")) {
    $item = Get-Item $name -ErrorAction SilentlyContinue
    if ($item -and $item.LinkType -eq "Junction") { Write-Output "$name gia' collegato"; continue }
    if ($item) { throw "$name\ esiste gia' come cartella vera: spostane il contenuto in store\$name e cancellala, poi rilancia" }
    New-Item -ItemType Junction -Path $name -Target (Join-Path $root "store\$name") | Out-Null
    Write-Output "$name -> store\$name"
}

# JSON del sito: da store\web a web\ senza sovrascrivere le pagine del codice
Get-ChildItem "store\web" -Recurse -File | ForEach-Object {
    $rel = $_.FullName.Substring((Join-Path $root "store\web").Length + 1)
    $dst = Join-Path $root "web\$rel"
    if (-not (Test-Path $dst)) {
        New-Item -ItemType Directory -Force (Split-Path $dst -Parent) | Out-Null
        Copy-Item $_.FullName $dst
    }
}
Write-Output "pronto: data\ e memory\ collegati, JSON del sito copiati in web\"
