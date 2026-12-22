$p = 'scratch/tools/commit_msg_stage_c.txt'
$b = [System.IO.File]::ReadAllBytes($p)
if ($b.Length -ge 3 -and $b[0] -eq 0xEF -and $b[1] -eq 0xBB -and $b[2] -eq 0xBF) {
  $b = $b[3..($b.Length - 1)]
  'stripped BOM'
}
$t = [System.Text.Encoding]::UTF8.GetString($b) -replace "`r`n", "`n"
$enc = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText((Join-Path (Get-Location).Path $p), $t, $enc)
$chk = [System.IO.File]::ReadAllBytes($p)
$cr = 0
foreach ($x in $chk) { if ($x -eq 13) { $cr++ } }
'bytes={0} first3={1},{2},{3} CR_count={4}' -f $chk.Length, $chk[0], $chk[1], $chk[2], $cr
