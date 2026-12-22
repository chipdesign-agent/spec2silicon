$ErrorActionPreference = 'Stop'
$rules = @(
  @('127.0.0.1','8100','172.21.199.107','18100'),
  @('127.0.0.1','8101','172.21.199.107','18101')
)
foreach ($rule in $rules) {
  & netsh interface portproxy add v4tov4 listenaddress=$rule[0] listenport=$rule[1] connectaddress=$rule[2] connectport=$rule[3]
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
& netsh interface portproxy show v4tov4
exit $LASTEXITCODE
