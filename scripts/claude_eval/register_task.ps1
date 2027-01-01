# register_task.ps1 - registra l'attivita' "StockArena Claude evaluations" nell'Utilita' di pianificazione di Windows
# (25/12/2026): run_eval.ps1 dal lunedi' al venerdi' alle 8:00 e alle 13:00 (ora del PC), solo con l'utente collegato.
# 01/01/2027: UN SOLO giro, dal lunedi' al SABATO alle 7:00 (il sabato per brief e voti degli 8-K della seduta del
# venerdi', Claude sul PC, pc_llm, che aspetta il giro principale di GitHub se e' ancora in corso).
# Tolto quello delle 13: se il PC e' spento alle 7, parte alla riaccensione.
# Le feste di borsa non servono: senza candidati in tempo lo script finisce subito.
#
#   powershell -ExecutionPolicy Bypass -File scripts\claude_eval\register_task.ps1            # registra / aggiorna
#   powershell -ExecutionPolicy Bypass -File scripts\claude_eval\register_task.ps1 -Remove    # toglie
#   Start-ScheduledTask -TaskName "StockArena Claude evaluations"                             # prova subito

param(
    [string]$Repo = "$env:USERPROFILE\Personal\stock_arena_eval",
    [switch]$Remove
)

$name = "StockArena Claude evaluations"
if ($Remove) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    Write-Output "tolta: $name"
    exit 0
}
$script = Join-Path $Repo "scripts\claude_eval\run_eval.ps1"
if (-not (Test-Path $script)) { throw "manca ${script}: prima la copia del repo (git clone) con questi file" }

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" -Repo `"$Repo`"" -WorkingDirectory $Repo
$days = @("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
$triggers = @(
    (New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At "07:00")
)
# StartWhenAvailable: se il PC era spento o in sospensione all'ora giusta, parte appena torna disponibile
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
    -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $settings -Principal $principal `
    -Description "Valutazioni di Claude dei portafogli CLAUDE di stock_arena (scripts/claude_eval/run_eval.ps1)" -Force | Out-Null
Write-Output "registrata: $name (lun-sab 7:00), copia del repo: $Repo"
