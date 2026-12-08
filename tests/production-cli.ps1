$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$entry = Join-Path $root 'scripts/Activate-Production.ps1'
$fixture = Join-Path $root ('.preview/cli-test-' + [Guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $fixture
$global:CasaresCliTest = @{
    root = $root; snapshot = (Join-Path $fixture 'snapshot.json'); sha = 'a' * 40; run = '111'; retries = 0
}
$build = @'
from pathlib import Path
import sys
root = Path.cwd()
sys.path.insert(0, str(root))

from edition import read_json, seed_state, public_edition, write_json
from scripts.production import public_hash
sources = read_json(root / "data/sources.json")
seed = read_json(root / "data/seed.json")
edition = public_edition(sources, seed_state(sources, seed), seed["date"], None)
digest = public_hash(edition)
edition['deployment'] = dict(commit=sys.argv[2], digest=digest, publishedAt='2026-12-04T15:30:00Z', hasLive=True)
write_json(Path(sys.argv[1]), edition)
print(digest)
'@
$builder = Join-Path $fixture 'build_snapshot.py'
Set-Content -Encoding UTF8 -LiteralPath $builder -Value $build
Push-Location $root
try { $output = @(python $builder $global:CasaresCliTest.snapshot $global:CasaresCliTest.sha) }
finally { Pop-Location }
if ($LASTEXITCODE -ne 0 -or $output.Count -ne 1 -or $output[0] -cnotmatch '^[a-f0-9]{64}$') {
    throw 'Failed to build the Pages fixture.'
}
$digest = $output[0]

function gh {
    $fixture = $global:CasaresCliTest
    $global:LASTEXITCODE = 0
    if ($args[0] -eq 'run' -and $args[1] -eq 'view' -and $args[-1] -eq '--log' -and $args[-2] -eq '222') {
        if ($fixture.unreadable) { throw 'Fixture log is unavailable' }
        $fixture.log
        return
    }
    if ($args[0] -ne 'api') { throw "Forbidden test operation: gh $args" }
    switch -Wildcard ($args[-1]) {
        'user' { '{"login":"LGblissed","id":123456}' }
        'repos/LGblissed/casares-news-revival' { '{"full_name":"LGblissed/casares-news-revival","default_branch":"main","permissions":{"admin":true}}' }
        '*/pages' { '{"build_type":"workflow"}' }
        '*/git/ref/heads/main' { @{ object = @{ sha = $fixture.sha } } | ConvertTo-Json -Compress }
        '*/git/ref/heads/casares-state' { @{ object = @{ sha = 'c' * 40 } } | ConvertTo-Json -Compress }
        '*/contents?ref=*' { '[{"path":"state.json"}]' }
        '*/actions/variables' { '{"variables":[{"name":"CASARES_LIVE","value":"true"}]}' }
        '*/actions/workflows/pages.yml/runs?event=schedule*' {
            @{ workflow_runs = @(@{ id = 111; status = 'completed'; run_attempt = 1; conclusion = 'failure'
                head_sha = $fixture.scheduleSha; head_branch = 'main'; event = 'schedule'; created_at = '2026-12-04T17:13:00Z'
                html_url = 'https://github.com/LGblissed/casares-news-revival/actions/runs/111' }) } | ConvertTo-Json -Depth 5 -Compress
        }
        '*/actions/workflows/pages.yml' { '{"state":"active"}' }
        '*/actions/workflows/ci.yml/runs?event=push*' {
            @{ workflow_runs = @(@{ status = 'completed'; conclusion = 'success'; head_sha = $fixture.sha
                updated_at = '2026-12-04T17:00:00Z' }) } | ConvertTo-Json -Depth 5 -Compress
        }
        '*/actions/runs/111' {
            if ($fixture.transient) {
                $fixture.transient = $false
                $global:LASTEXITCODE = 1
                'gh: HTTP 503 temporary service outage'
                return
            }
            @{ id = 111; run_attempt = 1; status = 'completed'; conclusion = $fixture.conclusion
                head_branch = 'main'; head_sha = $fixture.runSha; event = 'workflow_dispatch'
                path = '.github/workflows/pages.yml' } | ConvertTo-Json -Compress
        }
        '*/actions/runs/111/attempts/1/jobs' { @{ jobs = $fixture.jobs } | ConvertTo-Json -Depth 5 -Compress }
        default { throw "Unconfigured test endpoint: $($args[-1])" }
    }
}

function Invoke-WebRequest {
    param($Uri, $TimeoutSec, [switch]$UseBasicParsing, $Headers, $OutFile)
    if ($Uri -eq 'https://lgblissed.github.io/casares-news-revival/') {
        return @{ StatusCode = 200; Content = '<title>Casares News</title>' }
    }
    if ($Uri -eq 'https://lgblissed.github.io/casares-news-revival/news.json' -and $OutFile) {
        Copy-Item -LiteralPath $global:CasaresCliTest.snapshot -Destination $OutFile
        return
    }
    throw "Forbidden HTTP request: $Uri"
}

function Start-Sleep {
    param($Seconds)
    if ($Seconds -notin @(2, 4)) { throw "Unexpected test wait: $Seconds" }
    $global:CasaresCliTest.retries++
}

function Test-Cycle($name, $publication, $health, $workflow, $failedJob, $verified, $errorPattern,
                    [switch]$WrongDigest, [switch]$AlternateEventSha, [switch]$WrongEffectiveSha, [switch]$Transient,
                    [switch]$MissingOutcome) {
    $state = $global:CasaresCliTest
    $state.conclusion = $workflow
    $state.runSha = if ($AlternateEventSha) { 'b' * 40 } else { $state.sha }
    $state.transient = [bool]$Transient
    $state.jobs = @(
        @{ id = 222; name = 'prepare'; conclusion = $(if ($failedJob -eq 'prepare') {'failure'} else {'success'}) },
        @{ id = 333; name = 'deploy'; conclusion = $(if ($failedJob -eq 'deploy') {'failure'} else {'skipped'}) },
        @{ id = 444; name = 'attention'; conclusion = $(if ($failedJob -eq 'attention') {'failure'} else {'skipped'}) }
    )
    if ($failedJob -in @('public-smoke', 'finalize-release')) {
        $state.jobs[1].conclusion = 'success'
        $state.jobs[1].steps = @(@{ name = 'Verify public page and edition'; conclusion = 'success' })
        $state.jobs += @(
            @{ id = 555; name = 'public-smoke'; conclusion = $(if ($failedJob -eq 'public-smoke') {'failure'} else {'success'}) },
            @{ id = 666; name = 'finalize-release'; conclusion = $(if ($failedJob -eq 'public-smoke') {'skipped'} else {'failure'}) }
        )
    }
    $outcome = @{ commit = $(if ($WrongEffectiveSha) {'b' * 40} else {$state.sha}); digest = $(if ($WrongDigest) {'d' * 64} else {$digest});
        publication = $publication; acquisition = $health; degradedSources = @('ruta5') }
    $state.log = if ($MissingOutcome) { 'fixture: the durable checkpoint could not be saved' }
                 else { 'Casares outcome: ' + ($outcome | ConvertTo-Json -Compress) }
    $errorText = ''
    $output = [System.Collections.Generic.List[string]]::new()
    try { & $entry -CheckRun $state.run 3>&1 6>&1 | ForEach-Object { $output.Add([string]$_) } }
    catch { $errorText = $_.Exception.Message }
    $path = ($output | Where-Object { $_ -like 'Results: *' } | Select-Object -Last 1) -replace '^Results: ', ''
    $receipt = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
    if ([bool]$receipt.publication -ne $verified -or $receipt.commit -ne $state.sha -or
        ($errorPattern -and $errorText -notmatch $errorPattern) -or (!$errorPattern -and $errorText)) {
        throw "$name failed: $errorText. Receipt: $path"
    }
    if ($verified -and ($receipt.publication.scope -ne 'json-only' -or $receipt.live.eventHeadSha -ne $state.runSha -or
        $receipt.live.effectiveCommit -ne $state.sha)) {
        throw "$name did not preserve the JSON scope and both revision identities. Receipt: $path"
    }
    if ($health -eq 'degraded' -and $verified -and
        ($receipt.live.degradedSources -notcontains 'ruta5' -or ($output -join ' ') -notmatch 'Acquisition degraded: ruta5')) {
        throw "$name lost the source alert. Receipt: $path"
    }
    Write-Host "Passed $name ($($receipt.phase))."
}

Test-Cycle 'Verified no-op' verified healthy success none $true '' -Transient
Test-Cycle 'Isolated Ruta5 alert' verified degraded failure attention $true ''
Test-Cycle 'Persistent degradation after first alert' verified degraded success none $true ''
Test-Cycle 'General acquisition failure' verified failed failure prepare $true 'General acquisition failed'
Test-Cycle 'Real deploy failure' required healthy failure deploy $false 'deployment or verification failed'
Test-Cycle 'Public browser verification fails' required healthy failure public-smoke $true 'Chromium smoke ended with failure'
Test-Cycle 'Durable confirmation fails after public verification' required healthy failure finalize-release $true 'Durable confirmation ended with failure'
Test-Cycle 'No deploy and verification unavailable' unverified degraded failure prepare $false 'did not verify'
Test-Cycle 'Failed preparation before outcome' unverified failed failure prepare $false 'did not supply' -MissingOutcome
Test-Cycle 'Pages digest differs' verified degraded success none $false 'Pages served SHA' -WrongDigest
Test-Cycle 'Different event SHA with verified effective code' verified healthy success none $true '' -AlternateEventSha
Test-Cycle 'Preparation using a different effective SHA' verified healthy success none $false 'valid expected SHA' -WrongEffectiveSha
Test-Cycle 'Deferred sources preserve verified JSON' verified deferred success none $true ''

$global:CasaresCliTest.jobs = @(
    @{ id = 222; name = 'prepare'; conclusion = 'success'; steps = @(
        @{ name = 'Collect, persist and compare public editions'; conclusion = 'success' }) },
    @{ id = 333; name = 'deploy'; conclusion = 'skipped' },
    @{ id = 444; name = 'attention'; conclusion = 'failure' }
)
function Test-Schedule($name, $expected, $records = @(), [switch]$Unreadable) {
    $state = $global:CasaresCliTest
    $state.scheduleSha = 'b' * 40
    $state.log = @($records | ForEach-Object { 'CASARES_OBSERVATION ' + ($_ | ConvertTo-Json -Compress) })
    $state.unreadable = [bool]$Unreadable
    $log = @(& $entry -CheckSchedule 3>&1 6>&1)
    $path = ($log | ForEach-Object { [string]$_ } | Where-Object { $_ -like 'Results: *' } |
        Select-Object -Last 1) -replace '^Results: ', ''
    $receipt = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
    if ($receipt.schedule.conclusion -ne $expected -or $receipt.schedule.collectorJob -ne 222 -or
        $receipt.schedule.eventHeadSha -ne $state.scheduleSha -or
        (($expected -eq 'success-with-source-alert') -and $receipt.schedule.activity.effectiveCommit -ne $state.sha)) {
        throw "$name failed. Receipt: $path"
    }
    Write-Host "Passed $name."
}

function New-ScheduleRecord($kind, $requests = 0, $commit = $global:CasaresCliTest.sha, $attempt = '1') {
    @{ version = 1; trigger = 'schedule'; run = '111'; attempt = $attempt; commit = $commit;
        kind = $kind; source = 'ruta5'; requests = $requests }
}

Test-Schedule 'Scheduled requests with monitoring alert' 'success-with-source-alert' @((New-ScheduleRecord 'source-poll' 2))
Test-Schedule 'Scheduled deferrals are not requests' 'deferred' @((New-ScheduleRecord 'source-deferred'))
Test-Schedule 'Different effective revision is unverified' 'collection-unverified' @((New-ScheduleRecord 'source-poll' 2 ('c' * 40)))
Test-Schedule 'Different attempt is unverified' 'collection-unverified' @((New-ScheduleRecord 'source-poll' 2 $global:CasaresCliTest.sha '2'))
Test-Schedule 'Missing log is unverified' 'collection-unverified' -Unreadable
$global:CasaresCliTest.jobs[1].conclusion = 'failure'
$global:CasaresCliTest.jobs[2].conclusion = 'skipped'
Test-Schedule 'Deploy failure preserves acquisition evidence' 'requests-observed-with-workflow-failure' @((New-ScheduleRecord 'source-poll' 2))
if ($global:CasaresCliTest.retries -ne 1) { throw 'Expected exactly one transient GitHub read retry.' }
