# Monitor voltaggi in tempo reale via HWiNFO64 (Shared Memory).
# Requisito: HWiNFO64 aperto in modalita' "Sensors" + Settings > "Shared Memory Support" attivo.
# Uso:  powershell -ExecutionPolicy Bypass -File voltaggi_live.ps1 [-Intervallo 0.5] [-Tutti]
param([double]$Intervallo = 1.0, [switch]$Tutti)

Add-Type -AssemblyName System.Core
$logFile = Join-Path $PSScriptRoot "voltaggi_anomalie.log"

function Read-HWiNFO {
    try { $mmf = [System.IO.MemoryMappedFiles.MemoryMappedFile]::OpenExisting("Global\HWiNFO_SENSORS_SM2") }
    catch { return $null }
    $v = $mmf.CreateViewAccessor(0, 0, [System.IO.MemoryMappedFiles.MemoryMappedFileAccess]::Read)
    $sig = $v.ReadUInt32(0)
    if ($sig -eq 0xDEAD) { $v.Dispose(); $mmf.Dispose(); return "inactive" }
    $rOff = $v.ReadUInt32(32); $rSize = $v.ReadUInt32(36); $rNum = $v.ReadUInt32(40)
    $out = @()
    for ($i = 0; $i -lt $rNum; $i++) {
        $b = $rOff + $i * $rSize
        if ($v.ReadUInt32($b) -ne 2) { continue }   # 2 = voltaggio
        $buf = New-Object byte[] 128
        $v.ReadArray($b + 12, $buf, 0, 128) | Out-Null
        $label = [Text.Encoding]::Default.GetString($buf).Split([char]0)[0]
        $out += [pscustomobject]@{ Nome = $label; Valore = $v.ReadDouble($b + 284) }
    }
    $v.Dispose(); $mmf.Dispose()
    return $out
}

# Rail principali con tolleranza ATX (+-5%)
function Get-Nominal($nome) {
    if ($nome -match '(?i)\+?12\s*V')  { return 12.0 }
    if ($nome -match '(?i)\+?5\s*V' -and $nome -notmatch 'SB|VCC|DDR') { return 5.0 }
    if ($nome -match '(?i)3\.3\s*V|3V3') { return 3.3 }
    return $null
}

$min = @{}; $max = @{}
$t0 = Get-Date
Write-Host "Ctrl+C per uscire. Anomalie salvate in $logFile" -ForegroundColor DarkGray

while ($true) {
    $dati = Read-HWiNFO
    Clear-Host
    if ($null -eq $dati)         { Write-Host "HWiNFO non in esecuzione o Shared Memory disattivata." -ForegroundColor Red; Start-Sleep 2; continue }
    if ($dati -eq "inactive")    { Write-Host "HWiNFO in pausa: riapri la finestra Sensors." -ForegroundColor Yellow; Start-Sleep 2; continue }

    Write-Host ("VOLTAGGI LIVE  -  attivo da {0:hh\:mm\:ss}" -f ((Get-Date) - $t0)) -ForegroundColor Cyan
    Write-Host ("{0,-28}{1,9}{2,9}{3,9}{4,8}" -f "Sensore", "Attuale", "Min", "Max", "Dev%")
    foreach ($d in $dati) {
        $n = $d.Nome; $val = $d.Valore
        $nom = Get-Nominal $n
        if (-not $nom -and -not $Tutti) { continue }
        if (-not $min.ContainsKey($n)) { $min[$n] = $val; $max[$n] = $val }
        if ($val -lt $min[$n]) { $min[$n] = $val }
        if ($val -gt $max[$n]) { $max[$n] = $val }
        $dev = ""; $col = "White"
        if ($nom) {
            $p = ($val - $nom) / $nom * 100
            $dev = "{0:+0.0;-0.0}" -f $p
            if ([math]::Abs($p) -gt 5) {
                $col = "Red"
                Add-Content $logFile ("{0:yyyy-MM-dd HH:mm:ss.fff}  {1}  {2:0.000} V ({3}%)" -f (Get-Date), $n, $val, $dev)
            } elseif ([math]::Abs($p) -gt 3) { $col = "Yellow" } else { $col = "Green" }
        }
        Write-Host ("{0,-28}{1,9:0.000}{2,9:0.000}{3,9:0.000}{4,8}" -f $n, $val, $min[$n], $max[$n], $dev) -ForegroundColor $col
    }
    Start-Sleep -Milliseconds ([int]($Intervallo * 1000))
}
