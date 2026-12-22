$files = @(
  'PROGRESS.md',
  'app/workflow/v2/context.py',
  'app/workflow/v2/nodes.py',
  'docs/tech-debt.md',
  'scripts/regress.py',
  'scripts/run_ladder.py',
  'tests/conftest.py',
  'tests/integration/test_failure_evidence_split.py',
  'app/regression/evidence_history.py',
  'tests/integration/test_failure_evidence_concurrency.py',
  'tests/unit/test_debug_context_multi_suite.py',
  'tests/unit/test_regression_evidence_history.py'
)
foreach ($f in $files) {
  $bytes = [System.IO.File]::ReadAllBytes((Join-Path (Get-Location) $f))
  $crlf = 0
  $lfOnly = 0
  for ($i = 0; $i -lt $bytes.Length; $i++) {
    if ($bytes[$i] -eq 10) {
      if ($i -gt 0 -and $bytes[$i - 1] -eq 13) { $crlf++ } else { $lfOnly++ }
    }
  }
  $tailSpace = 0
  $text = [System.Text.Encoding]::UTF8.GetString($bytes) -split "`r?`n"
  foreach ($line in $text) {
    if ($line -match '[ \t]+$') { $tailSpace++ }
  }
  '{0,-52} crlf={1,-6} lfOnly={2,-6} linesWithTrailingSpace={3}' -f $f, $crlf, $lfOnly, $tailSpace
}
