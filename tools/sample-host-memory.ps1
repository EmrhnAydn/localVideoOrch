# Emit Windows system-wide memory samples for a native render benchmark.
[CmdletBinding()]
param(
    [ValidateRange(1, 3600)]
    [int]$IntervalSeconds = 1,
    [ValidateRange(0, 2147483647)]
    [int]$Samples = 0
)

$ErrorActionPreference = 'Stop'
$os = Get-CimInstance Win32_OperatingSystem
$totalBytes = [long]$os.TotalVisibleMemorySize * 1KB
for ($sample = 1; $Samples -eq 0 -or $sample -le $Samples; $sample++) {
    $memory = Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory
    [pscustomobject]@{
        utc = [DateTime]::UtcNow.ToString('o')
        total_physical_bytes = $totalBytes
        available_physical_bytes = $memory.AvailableBytes
        used_physical_bytes = $totalBytes - $memory.AvailableBytes
        committed_bytes = $memory.CommittedBytes
        pages_in_per_second = $memory.PagesInputPersec
        pages_out_per_second = $memory.PagesOutputPersec
    }
    if ($sample -ne $Samples) {
        Start-Sleep -Seconds $IntervalSeconds
    }
}
