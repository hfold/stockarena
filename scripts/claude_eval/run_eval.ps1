# run_eval.ps1 - VALUTAZIONI PIANIFICATE dei portafogli CLAUDE (25/12/2026, chiesto dall'utente).
#
# Lanciato dall'Utilita' di pianificazione di Windows dal lunedi' al sabato alle 7:00 (dal 01/01/2027, vedi register_task.ps1), in una
# COPIA SEPARATA del repo (non nella cartella di lavoro):
#   1. git pull del codice (repo pubblico) e dei dati (repo privato in store/, dal 26/12; data/ e' un collegamento a
#      store/data, vedi scripts/setup_store.ps1)
#   2. evaluations todo --open: se non c'e' niente da valutare in tempo, finisce (costo zero)
#   3. Claude Code senza finestra (claude -p con prompt.md) scrive le valutazioni con `evaluations add`;
#      puo' usare solo lettura file, scrittura e i due script di valutazione (--allowedTools)
#   4. LO SCRIPT, non Claude: commit e push del SOLO data/claude_evaluations.json nel repo dei dati (publish_store,
#      riprova dopo un pull se il push e' respinto); credenziali di Git Credential Manager gia' salvate su questo PC
#   5. verdetti su Telegram (evaluations notify); avviso se restano titoli non valutati o qualcosa fallisce
#   6. (31/12, chiesto dall'utente) messaggio su Telegram anche quando va tutto bene, e un battito (inizio/fine) alla
#      funzione del bot: stale-watch su Netlify avvisa se il giro non parte o non finisce. Dal 01/01/2027 un solo giro
#      al giorno (lun-sab 7:00, register_task.ps1): il messaggio arriva dopo quello, qualunque ora sia
#   7. (01/01/2027, chiesto dall'utente) PRIMA delle valutazioni: brief, voti degli 8-K e verifica dei buyback con
#      Claude al posto di Groq/Gemini (src.orchestrate.pc_llm), pubblicati nel repo dei dati; poi il giro "export" su
#      GitHub rifa' pagine e portafogli. Serve GITHUB_KEY (key.env) per avviarlo; i suoi errori arrivano su Telegram
# Log in <copia>\..\stock_arena_eval_logs\.
# Il PC resta sveglio finche' il giro non finisce (25/12: svegliato alle 8:02 dall'attivita', si era riaddormentato
# durante il git pull ed era ripartito solo alle 13:39, quando l'utente l'ha aperto).

param(
    [string]$Repo = "$env:USERPROFILE\Personal\stock_arena_eval",
    [string]$KeySource = "$env:USERPROFILE\Personal\stocks trading\key.env",
    [int]$MaxTurns = 200
)

$ErrorActionPreference = "Continue"
$logDir = Join-Path (Split-Path $Repo -Parent) "stock_arena_eval_logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$stamp = Get-Date -Format "yyyy-MM-dd_HHmm"
Start-Transcript -Path (Join-Path $logDir "$stamp.log") | Out-Null
$since = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")

# niente sospensione durante il giro: ES_CONTINUOUS | ES_SYSTEM_REQUIRED, tolto nel finally
Add-Type -Namespace StockArena -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint esFlags);'
[void][StockArena.Power]::SetThreadExecutionState([uint32]"0x80000001")

function Send-Alert([string]$text) {
    python -c "import sys; from src.notify.telegram_notify import alert_admins; alert_admins(sys.argv[1])" $text
}
function Send-Beat([string]$status) {
    python -c "import sys; from src.notify.telegram_notify import eval_beat; eval_beat(*sys.argv[1:4])" $status $slot $today
}
$slot = if ((Get-Date).Hour -ge 12) { "pm" } else { "am" }
$today = Get-Date -Format "yyyy-MM-dd"
$outcome = "fail"      # ok solo se il giro arriva in fondo; i fallimenti hanno gia' il loro avviso
$summary = ""

try {
    Set-Location $Repo
    $env:PYTHONIOENCODING = "utf-8"
    $env:PYTHONPATH = "."
    # chiavi Telegram e GitHub e contatto per EDGAR (8-K) dal key.env della cartella di lavoro (non si copia il file,
    # non si stampano)
    if (Test-Path $KeySource) {
        foreach ($name in @("TELEGRAM_KEY", "GITHUB_KEY", "EDGAR_UA")) {
            $line = Select-String -Path $KeySource -Pattern "^\s*$name\s*=" | Select-Object -First 1
            if ($line) { Set-Item -Path "env:$name" -Value ($line.Line -split "=", 2)[1].Trim().Trim('"') }
        }
    }

    Send-Beat "started"
    git pull --rebase --autostash
    if ($LASTEXITCODE -ne 0) { Send-Alert "Claude evaluations: git pull failed in the evaluation copy, nothing evaluated."; exit 1 }
    # 30/12: se la copia non ha ancora i dati in store\ (es. creata prima della divisione codice/dati del 26/12), li
    # collega da sola invece di fermarsi: il 29/12 il giro e' fallito proprio per questo
    if (-not (Test-Path "store\.git")) {
        Write-Output "store\ mancante: lancio setup_store.ps1"
        powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Repo "scripts\setup_store.ps1")
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path "store\.git")) { Send-Alert "Claude evaluations: store\ missing and setup_store.ps1 failed in the evaluation copy, nothing evaluated."; exit 1 }
    }
    git -C store pull --rebase --autostash
    if ($LASTEXITCODE -ne 0) { Send-Alert "Claude evaluations: git pull of the data repo failed in the evaluation copy, nothing evaluated."; exit 1 }

    # 7. news e comunicati con Claude (brief, 8-K, buyback): gli errori li manda pc_llm stesso su Telegram
    $newsFile = Join-Path $logDir "${stamp}_news.json"
    python -m src.orchestrate.pc_llm --summary $newsFile
    $news = "news: not run"
    if (Test-Path $newsFile) {
        $n = Get-Content $newsFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $news = "news: " + $(if (@($n.done).Count) { (@($n.done) -join ", ") } else { "nothing new" }) +
                $(if (@($n.errors).Count) { ", $(@($n.errors).Count) errors (see the alert)" } else { "" }) + " in $($n.seconds)s"
    }

    $todo = python -m src.research.evaluations todo --open --json | ConvertFrom-Json
    if (-not $todo -or @($todo).Count -eq 0) { Write-Output "niente da valutare"; $outcome = "ok"; $summary = "$news; nothing to evaluate"; exit 0 }
    Write-Output ("da valutare: " + (@($todo) | ForEach-Object { "$($_.source) $($_.ticker) $($_.signal_date)" }) -join ", ")

    # claude.exe: quello installato (sul PATH) o il piu' recente dentro l'estensione di VS Code
    $claude = (Get-Command claude -ErrorAction SilentlyContinue).Source
    if (-not $claude) {
        $claude = Get-ChildItem "$env:USERPROFILE\.vscode\extensions\anthropic.claude-code-*\resources\native-binary\claude.exe" -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName
    }
    if (-not $claude) { Send-Alert "Claude evaluations: claude.exe not found, nothing evaluated."; exit 1 }

    New-Item -ItemType Directory -Force (Join-Path $Repo "eval_tmp") | Out-Null
    $prompt = Get-Content (Join-Path $Repo "scripts\claude_eval\prompt.md") -Raw -Encoding UTF8
    $tools = @("Read", "Grep", "Glob", "Write",
               "Bash(python -m src.research.evaluations:*)", "Bash(python -m src.research.signal_card:*)")
    & $claude -p $prompt --allowedTools $tools --max-turns $MaxTurns --output-format text
    Write-Output "claude: uscita $LASTEXITCODE"

    # commit e push del SOLO file delle valutazioni, nel repo dei dati
    $changed = git -C store status --porcelain -- data/claude_evaluations.json
    if ($changed) {
        $msg = "data: valutazioni di Claude $(Get-Date -Format yyyy-MM-dd)`n`nCo-Authored-By: Claude <noreply@anthropic.com>"
        python -m src.orchestrate.publish_store --only data/claude_evaluations.json -m $msg
        if ($LASTEXITCODE -ne 0) { Send-Alert "Claude evaluations: push failed, the evaluations are only on this PC (they will not count if the open passes)." }
    }

    python -m src.research.evaluations notify --since $since
    $left = python -m src.research.evaluations todo --open --json | ConvertFrom-Json
    if ($left -and @($left).Count -gt 0) {
        Send-Alert ("Claude evaluations: still to evaluate " + ((@($left) | ForEach-Object { "$($_.ticker) ($($_.source))" }) -join ", ") + " - slots stay empty if not rated before the open.")
        $summary = "$news; $(@($todo).Count - @($left).Count) of $(@($todo).Count) evaluated, $(@($left).Count) still open (see the alert)"
    } else {
        $summary = "$news; $(@($todo).Count) evaluated (verdicts in the messages above)"
    }
    $outcome = "ok"
}
catch {
    Send-Alert ("Claude evaluations: the scheduled run failed (" + $_.Exception.Message + ").")
    exit 1
}
finally {
    Send-Beat $outcome
    if ($outcome -eq "ok") {
        Send-Alert ([string][char]0x2705 + " <b>Claude on the PC</b>, run of $(Get-Date -Format HH:mm): OK, $summary.")
    }
    [void][StockArena.Power]::SetThreadExecutionState([uint32]"0x80000000")
    Stop-Transcript | Out-Null
}
