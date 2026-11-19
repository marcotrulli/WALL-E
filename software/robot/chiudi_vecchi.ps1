# Chiude le copie di WALL-E rimaste aperte (assistente, simulatori, app, monitor, prove) prima di riavviare tutto.
$nomi = 'assistente_robot|assistente\.py|walle_display|esp32_sim|scheda_sim|walle_pc|monitor_pc|isola_clic|registra_clic|prova_robot|potenza_pi'
$n = 0
Get-CimInstance Win32_Process -Filter "name='python.exe' or name='pythonw.exe'" |
    Where-Object { $_.CommandLine -match $nomi } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $n++ }
if ($n -gt 0) { Write-Host "chiusi $n programmi vecchi" ; Start-Sleep -Seconds 2 }
