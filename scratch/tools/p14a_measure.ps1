$ErrorActionPreference = 'SilentlyContinue'
$root = 'C:\Users\aw\IdeaProjects\chipdesign-agent'
foreach ($d in @('scratch','out','runs','artifacts','web\dist','.ruff_cache','.pytest_cache')) {
  $p = Join-Path $root $d
  if (Test-Path $p) {
    $files = Get-ChildItem -LiteralPath $p -Recurse -File -Force
    $bytes = ($files | Measure-Object -Property Length -Sum).Sum
    '{0,-16} {1,9:N2} MiB  {2,7} files' -f $d, ($bytes/1MB), $files.Count
  }
}
'--- scratch 顶层前 15 ---'
$rows = Get-ChildItem -LiteralPath (Join-Path $root 'scratch') -Force | ForEach-Object {
  if ($_.PSIsContainer) {
    $f = Get-ChildItem -LiteralPath $_.FullName -Recurse -File -Force
    [pscustomobject]@{ Name = $_.Name + '/'; Bytes = ($f | Measure-Object -Property Length -Sum).Sum; Count = @($f).Count }
  } else {
    [pscustomobject]@{ Name = $_.Name; Bytes = $_.Length; Count = 1 }
  }
}
$rows | Sort-Object Bytes -Descending | Select-Object -First 15 |
  ForEach-Object { '{0,9:N2} MiB {1,7} files  {2}' -f ($_.Bytes/1MB), $_.Count, $_.Name }
'--- run-* / chrome-* 计数 ---'
'run-*    : ' + @(Get-ChildItem -LiteralPath (Join-Path $root 'scratch') -Directory -Filter 'run-*').Count
'chrome-* : ' + @(Get-ChildItem -LiteralPath (Join-Path $root 'scratch') -Directory -Filter 'chrome-*').Count
'sim_build: ' + @(Get-ChildItem -LiteralPath $root -Recurse -Directory -Filter 'sim_build' -Force).Count
