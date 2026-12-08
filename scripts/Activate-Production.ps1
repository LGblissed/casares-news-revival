[CmdletBinding(DefaultParameterSetName='Publish')]
param(
    [Parameter(Mandatory, ParameterSetName='Schedule')][switch]$CheckSchedule,
    [Parameter(Mandatory, ParameterSetName='Run')][ValidatePattern('^[0-9]+$')][string]$CheckRun,
    [Parameter(Mandatory, ParameterSetName='Prepare')][switch]$PrepareOnly
)

$ErrorActionPreference = 'Stop'
$repo = 'LGblissed/casares-news-revival'
$repoUrl = "https://github.com/$repo"
$web = 'https://lgblissed.github.io/casares-news-revival/'
$baseline = '754af43f174648f17a6026a0d1c7b6d2a5463f4f'
$reviewedRevision = '855d5a27e3b9f6681ce2b4cdde0fd020d11a3ab8'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$job = Join-Path $root ('.preview/production-' + [Guid]::NewGuid().ToString('N'))
$checkout = Join-Path $job 'checkout'
$result = [ordered]@{ mode = $PSCmdlet.ParameterSetName; baseline = $baseline; commit = $null; phase = 'setup';
    resultPath = (Join-Path $job 'result.json'); publication = $null;
    ci = $null; live = $null; schedule = $null; checkpoint = $null; web = $null; error = $null }

function Run([string]$program, [string[]]$arguments) {
    & $program @arguments
    if ($LASTEXITCODE -ne 0) { throw "$program $($arguments[0]) failed ($LASTEXITCODE)." }
}

function Api([string]$path) {
    # Capture native gh stderr on Windows PowerShell before deciding whether a read can be retried.
    $ErrorActionPreference = 'Continue'
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        $response = & gh api --hostname github.com $path 2>&1
        if ($LASTEXITCODE -eq 0) { return ($response | ConvertFrom-Json) }
        $detail = $response -join "`n"
        if ($attempt -eq 3 -or $detail -notmatch 'HTTP (502|503|504)\b|timed out|temporary failure|connection reset') {
            throw "GitHub status request failed for $path. $detail"
        }
        Start-Sleep -Seconds (2 * $attempt)
    }
}

function Save-Result {
    $result | ConvertTo-Json -Depth 8 | Set-Content -Encoding UTF8 -LiteralPath $result.resultPath
}

function Set-Phase([string]$phase) {
    $result.phase = $phase
    Save-Result
    Write-Host "Phase: $phase. SHA: $($result.commit). Receipt: $($result.resultPath)"
}

function Find-Run([string]$workflow, [string]$event, [int]$minutes, [string]$createdAfter = '') {
    $until = [DateTimeOffset]::UtcNow.AddMinutes($minutes)
    $query = @('run', 'list', '--repo', $repo, '--workflow', $workflow, '--event', $event, '--branch', 'main',
        '--json', 'databaseId,headSha,url,displayTitle,createdAt', '--limit', '40')
    $query += @('--commit', $result.commit)
    do {
        $runs = (Run gh $query) | ConvertFrom-Json
        $match = $runs | Where-Object {
            $_.headSha -eq $result.commit -and
            (!$createdAfter -or [DateTimeOffset]::Parse($_.createdAt) -ge [DateTimeOffset]::Parse($createdAfter)) -and
            ($event -ne 'workflow_dispatch' -or $_.displayTitle -eq 'Casares News (live)')
        } | Select-Object -First 1
        if ($match) { return $match.databaseId }
        Start-Sleep -Seconds 12
    } while ([DateTimeOffset]::UtcNow -lt $until)
    throw "No $event run appeared within $minutes minutes."
}

function Wait-Run([string]$key, [string]$id, [switch]$ReturnFailure) {
    $result[$key] = [ordered]@{ id = $id; url = "$repoUrl/actions/runs/$id"; conclusion = 'pending' }
    Save-Result
    Write-Host "$key $($result[$key].url)"
    $until = [DateTimeOffset]::UtcNow.AddMinutes(28)
    do {
        $run = Api "repos/$repo/actions/runs/$id"
        if ($key -eq 'ci' -and $run.head_sha -ne $result.commit) { throw 'CI is running a different commit.' }
        if ($run.status -eq 'completed') {
            $result[$key].conclusion = $run.conclusion
            Save-Result
            if ($run.conclusion -ne 'success' -and !$ReturnFailure) { throw "$key finished with $($run.conclusion)." }
            return $run
        }
        Start-Sleep -Seconds 10
    } while ([DateTimeOffset]::UtcNow -lt $until)
    throw "$key is still running after 28 minutes."
}

function Read-LiveOutcome($run) {
    $jobs = @((Api "repos/$repo/actions/runs/$($run.id)/attempts/$($run.run_attempt)/jobs").jobs)
    $collector = $jobs | Where-Object { $_.name -eq 'prepare' } | Select-Object -First 1
    $deploy = $jobs | Where-Object { $_.name -eq 'deploy' } | Select-Object -First 1
    $smoke = $jobs | Where-Object { $_.name -eq 'public-smoke' } | Select-Object -First 1
    $finalize = $jobs | Where-Object { $_.name -eq 'finalize-release' } | Select-Object -First 1
    $result.live.eventHeadSha = $run.head_sha
    $result.live.jobs = @($jobs | ForEach-Object { @{ id = $_.id; name = $_.name; conclusion = $_.conclusion; url = $_.html_url } })
    Save-Result
    if (!$collector -or !$collector.id) { throw "No preparation job in $($result.live.url). Inspect the workflow trigger and job status." }
    Write-Host "Collection job: $($collector.id). $($collector.html_url)"
    $outcome = $null
    $incidents = @()
    foreach ($line in (Run gh @('run', 'view', '--repo', $repo, '--job', [string]$collector.id, '--log'))) {
        if ($line -match 'Casares outcome: (\{.*\})\s*$') {
            $outcome = $Matches[1] | ConvertFrom-Json
        } elseif (!$outcome -and $line -cmatch 'Commit: `([a-f0-9]{40})`\. Public hash: `([a-f0-9]{64})`\. Publish required: (True|False)\.') {
            $outcome = [pscustomobject]@{
                commit = $Matches[1]; digest = $Matches[2]
                publication = if ($Matches[3] -eq 'True') { 'required' } else { 'verified' }
                acquisition = 'unknown'; degradedSources = @()
            }
        } elseif ($line -cmatch 'New persistent incidents: ([a-z0-9-]+(?:, [a-z0-9-]+)*)\.') {
            $incidents = @($Matches[1] -split ', ')
        }
    }
    if (!$outcome -or $outcome.commit -cne $result.commit -or $outcome.digest -cnotmatch '^[a-f0-9]{64}$' -or
        $outcome.publication -notin @('required', 'verified', 'unverified') -or
        $outcome.acquisition -notin @('healthy', 'degraded', 'failed', 'deferred', 'not-requested', 'unknown')) {
        throw 'The preparation job did not supply a valid expected SHA, digest and outcome. Inspect collection, build and checkpoint persistence.'
    }
    $degraded = @($outcome.degradedSources + $incidents | Where-Object { $_ -cmatch '^[a-z0-9-]+$' } | Sort-Object -Unique)
    $result.live.acquisition = if ($outcome.acquisition -eq 'healthy' -and $degraded.Count) { 'degraded' } else { $outcome.acquisition }
    $result.live.degradedSources = $degraded
    $result.live.publicationDecision = $outcome.publication
    $result.live.expectedDigest = $outcome.digest
    $result.live.effectiveCommit = $outcome.commit
    $result.live.prepareArtifactVerification = $outcome.artifactVerification
    Save-Result

    if ($degraded.Count) {
        Write-Warning "Acquisition degraded: $($degraded -join ', '). $($result.live.url)"
    }
    if ($outcome.publication -eq 'required' -and ($deploy.conclusion -ne 'success' -or
        !($deploy.steps | Where-Object { $_.name -eq 'Verify public page and edition' -and $_.conclusion -eq 'success' }))) {
        Set-Phase 'publication'
        throw "Pages deployment or verification failed for the expected edition. Inspect deploy job $($deploy.id) in $($result.live.url)."
    }
    if ($outcome.publication -eq 'unverified') {
        Set-Phase 'publication'
        throw 'The workflow did not verify an expected public edition. Inspect the portal probe and checkpoint.'
    }
    Check-Production $outcome.digest
    if ($outcome.publication -eq 'required') {
        if ($smoke -and $smoke.conclusion -ne 'success') {
            Set-Phase 'public-smoke'
            throw "The release passed the Pages byte check, but public Chromium smoke ended with $($smoke.conclusion). Inspect job $($smoke.id)."
        }
        if ($finalize -and $finalize.conclusion -ne 'success') {
            Set-Phase 'confirmation'
            throw "The release passed the Pages byte check and public smoke. Durable confirmation ended with $($finalize.conclusion). Inspect job $($finalize.id)."
        }
    }
    if ($result.live.acquisition -eq 'failed') {
        Set-Phase 'collection'
        throw 'General acquisition failed. Pages verification above describes the retained public edition.'
    }
    $failedJobs = @($jobs | Where-Object { $_.conclusion -notin @('success', 'skipped') })
    $alertOnly = $run.conclusion -eq 'failure' -and $failedJobs.Count -eq 1 -and
        $failedJobs[0].name -eq 'attention' -and $failedJobs[0].conclusion -eq 'failure'
    if ($collector.conclusion -ne 'success' -or ($run.conclusion -ne 'success' -and !$alertOnly)) {
        Set-Phase 'collection'
        throw "Workflow ended with $($run.conclusion). Inspect the job results in $($result.live.url)."
    }
    $result.live.kind = if ($alertOnly) { 'monitoring-alert' } else { 'completed' }
}

function Get-RecentPress($snapshot) {
    $press = @('casares-hoy', 'casares-online', 'casares-multimedios', 'portal-el-toro', 'ruta5')
    $localOffset = [TimeSpan]::FromHours(-3)
    $cutoff = [DateTimeOffset]::UtcNow.ToOffset($localOffset).Date.AddDays(-6)
    foreach ($item in $snapshot.articles) {
        if ($item.source -notin $press -or $item.via -eq $item.url) { continue }
        $published = [string]$item.published
        if ($item.published -is [datetime]) {
            $day = ([DateTimeOffset]$item.published).ToOffset($localOffset).Date
        } elseif ($published -match '^\d{4}-\d{2}-\d{2}$') {
            $day = [datetime]::ParseExact($published, 'yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture)
        } else {
            $day = ([DateTimeOffset]::Parse($published)).ToOffset($localOffset).Date
        }
        if ($day -ge $cutoff) { $item }
    }
}

function Read-Pages([string]$uri, [string]$destination = '') {
    $parameters = @{ Uri = $uri; TimeoutSec = 15; UseBasicParsing = $true; Headers = @{ 'Cache-Control' = 'no-cache' } }
    if ($destination) { $parameters.OutFile = $destination }
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        try { return (Invoke-WebRequest @parameters) }
        catch {
            if ($attempt -eq 3 -or $_.Exception.Message -notmatch '\b(502|503|504)\b|timed out|connection reset') { throw }
            Start-Sleep -Seconds (2 * $attempt)
        }
    }
}

function Check-Production([string]$expectedDigest = '') {
    Set-Phase 'publication'
    $page = Read-Pages $web
    if ($page.StatusCode -ne 200 -or $page.Content -notmatch 'Casares News') {
        throw "The public URL did not serve the expected portal. $web"
    }
    $snapshotPath = Join-Path $job 'public-news.json'
    $null = Read-Pages "${web}news.json" $snapshotPath
    if ((Get-Item -LiteralPath $snapshotPath).Length -gt 2MB) { throw 'The public edition exceeded 2 MiB.' }
    $snapshot = [IO.File]::ReadAllText($snapshotPath) | ConvertFrom-Json
    $digest = if ($expectedDigest) { $expectedDigest } else { $snapshot.deployment.digest }
    if ($digest -cnotmatch '^[a-f0-9]{64}$' -or $snapshot.deployment.commit -cne $result.commit -or
        $snapshot.deployment.digest -cne $digest) {
        throw "Pages served SHA $($snapshot.deployment.commit) and digest $($snapshot.deployment.digest); expected SHA $($result.commit) and digest $digest."
    }
    Run python @((Join-Path $root 'scripts/production.py'), 'verify', '--snapshot', $snapshotPath,
        '--commit', $result.commit, '--digest', $digest)
    $result.publication = [ordered]@{ conclusion = 'verified'; scope = 'json-only'; commit = $result.commit;
        digest = $digest; digestEvidence = $(if ($expectedDigest) { 'expected' } else { 'served' }); url = $web }
    $result.web = $web
    Save-Result
    Write-Host "Pages JSON verified: $($result.commit) at $web"
    foreach ($publisher in (@(Get-RecentPress $snapshot) | Group-Object { $_.source })) {
        Write-Host "Public articles acquired in the last seven local days: $($publisher.Name) ($($publisher.Count))."
    }
}

function Read-ScheduledActivity($run, $collector) {
    $activity = [ordered]@{ effectiveCommit = $null; pollsWithRequests = 0; deferredWithRequests = 0; deferredSources = 0; reason = $null }
    try {
        $lines = @(Run gh @('run', 'view', '--repo', $repo, '--job', [string]$collector.id, '--log'))
    } catch {
        $activity.reason = 'The preparation job finished, but its acquisition log could not be read.'
        return $activity
    }
    $records = @(foreach ($line in $lines) {
        if ($line -notmatch 'CASARES_OBSERVATION ({.*})s*$') { continue }
        try { $record = $Matches[1] | ConvertFrom-Json }
        catch { continue }
        if ($record.version -eq 1 -and $record.trigger -eq 'schedule' -and
            $record.run -ceq [string]$run.id -and $record.attempt -ceq [string]$run.run_attempt -and
            $record.commit -cmatch '^[a-f0-9]{40}$' -and
            $record.kind -in @('cycle-start', 'cycle-prepared', 'source-poll', 'source-deferred')) {
            $record
        }
    })
    $commits = @($records.commit | Sort-Object -Unique)
    if ($commits.Count -ne 1) {
        $activity.reason = 'The log did not identify one effective collection revision for this run attempt.'
        return $activity
    }
    $activity.effectiveCommit = $commits[0]
    if ($activity.effectiveCommit -cne $result.commit) {
        $activity.reason = "Preparation used effective SHA $($activity.effectiveCommit) instead of $($result.commit)."
        return $activity
    }
    $activity.pollsWithRequests = @($records | Where-Object {
        $_.kind -eq 'source-poll' -and ($_.requests -is [int] -or $_.requests -is [long]) -and $_.requests -gt 0
    }).Count
    $activity.deferredSources = @($records | Where-Object { $_.kind -eq 'source-deferred' -and $_.source -is [string] -and $_.source } |
        Select-Object -ExpandProperty source -Unique).Count
    $activity.deferredWithRequests = @($records | Where-Object {
        $_.kind -eq 'source-deferred' -and ($_.requests -is [int] -or $_.requests -is [long]) -and $_.requests -gt 0
    }).Count
    if ($activity.pollsWithRequests -eq 0) {
        $activity.reason = if ($activity.deferredWithRequests) { 'Publisher policy requests were observed before feed deferral.' }
            elseif ($activity.deferredSources) { 'Source deferrals were observed without publisher requests.' }
            else { 'No publisher requests were evidenced in the preparation log.' }
    }
    return $activity
}

function Check-ScheduledRun([DateTimeOffset]$afterCi) {
    $workflowPath = "repos/$repo/actions/workflows/pages.yml"
    $workflow = Api $workflowPath
    $variables = Api "repos/$repo/actions/variables"
    $liveEnabled = [bool]($variables.variables | Where-Object { $_.name -eq 'CASARES_LIVE' -and $_.value -ceq 'true' })
    $runs = (Api "${workflowPath}/runs?event=schedule&per_page=20").workflow_runs
    $latest = $runs | Select-Object -First 1
    $result.schedule = [ordered]@{
        url = $null; conclusion = 'pending'; reason = $null; workflowState = $workflow.state;
        liveEnabled = $liveEnabled; afterCi = $afterCi.ToUniversalTime().ToString('o'); latest = $null
    }
    if ($latest) {
        $result.schedule.latest = [ordered]@{ url = $latest.html_url; eventHeadSha = $latest.head_sha; at = $latest.created_at }
    }
    if ($workflow.state -ne 'active' -or !$liveEnabled) {
        $result.schedule.conclusion = 'disabled'
        $result.schedule.reason = if ($workflow.state -ne 'active') { "Pages workflow state: $($workflow.state)." }
            else { 'CASARES_LIVE is not set to true.' }
        Write-Host "Automatic collection: disabled. $($result.schedule.reason)"
        return
    }
    foreach ($run in $runs) {
        if ($run.head_branch -ne 'main' -or $run.event -ne 'schedule' -or
            [DateTimeOffset]$run.created_at -lt $afterCi) { continue }
        if (!$result.schedule.url) {
            $result.schedule.url = $run.html_url
            $result.schedule.workflowConclusion = $run.conclusion
            $result.schedule.conclusion = if ($run.status -eq 'completed') { $run.conclusion } else { $run.status }
            if ($result.schedule.conclusion -eq 'success') { $result.schedule.conclusion = 'collection-unverified' }
        }
        if ($run.status -ne 'completed' -or $run.conclusion -notin @('success', 'failure')) { break }
        $jobs = (Api "repos/$repo/actions/runs/$($run.id)/attempts/$($run.run_attempt)/jobs").jobs
        $collector = $jobs | Where-Object {
            $_.name -eq 'prepare' -and $_.conclusion -eq 'success' -and
            ($_.steps | Where-Object { $_.name -eq 'Collect, persist and compare public editions' -and $_.conclusion -eq 'success' })
        } | Select-Object -First 1
        $failedJobs = @($jobs | Where-Object { $_.conclusion -notin @('success', 'skipped') })
        $alertOnly = $run.conclusion -eq 'failure' -and $failedJobs.Count -eq 1 -and
            $failedJobs[0].name -eq 'attention' -and $failedJobs[0].conclusion -eq 'failure'
        if ($collector) {
            $result.schedule.url = $run.html_url
            $result.schedule.id = $run.id
            $result.schedule.eventHeadSha = $run.head_sha
            $result.schedule.collectorJob = $collector.id
            $result.schedule.activity = Read-ScheduledActivity $run $collector
            if ($result.schedule.activity.pollsWithRequests -gt 0) {
                $result.schedule.conclusion = if ($alertOnly) { 'success-with-source-alert' }
                    elseif ($run.conclusion -ne 'success') { 'requests-observed-with-workflow-failure' }
                    else { 'success' }
                if ($alertOnly) { Write-Warning "Scheduled publisher requests accompanied a monitoring alert. $($run.html_url)" }
                Write-Host "Scheduled publisher requests observed: $($run.html_url)"
            } else {
                $result.schedule.conclusion = if ($result.schedule.activity.deferredSources -gt 0) { 'deferred' } else { 'collection-unverified' }
                $result.schedule.reason = $result.schedule.activity.reason
                Write-Host "Automatic collection: $($result.schedule.conclusion). $($result.schedule.reason) $($run.html_url)"
            }
            return
        }
        break
    }
    if ($result.schedule.url) {
        if ($result.schedule.conclusion -eq 'collection-unverified') {
            $result.schedule.reason = 'The workflow finished, but the collection step did not complete successfully.'
        }
        Write-Host "Scheduled run: $($result.schedule.conclusion). $($result.schedule.url)"
        if ($result.schedule.reason) { Write-Host $result.schedule.reason }
        return
    }
    if (!$latest) {
        $result.schedule.reason = 'GitHub has not recorded a scheduled run for Pages.'
    } elseif ($latest.head_branch -ne 'main') {
        $result.schedule.reason = "The latest scheduled run used a different branch. $($latest.html_url)"
    } else {
        $result.schedule.reason = "The latest scheduled run was created before CI verified this revision. $($latest.html_url)"
    }
    Write-Host "Automatic collection: pending. $($result.schedule.reason)"
    Write-Host "Pages workflow is active and CASARES_LIVE is true. Looking for runs after $($result.schedule.afterCi) (UTC)."
}

function Check-Checkpoint {
    $checkpoint = (Api "repos/$repo/git/ref/heads/casares-state").object.sha
    if ($checkpoint -notmatch '^[a-f0-9]{40}$') { throw 'GitHub did not confirm the production checkpoint.' }
    $files = @(Api "repos/$repo/contents?ref=$checkpoint")
    if ($files.Count -ne 1 -or $files[0].path -ne 'state.json') {
        throw 'The production checkpoint should contain only state.json.'
    }
    $result.checkpoint = $checkpoint
}

try {
    $null = New-Item -ItemType Directory -Path $job
    Set-Phase 'setup'
    $null = Get-Command gh
    $null = Get-Command python
    if (!$PrepareOnly) { $null = Get-Command node }
    if (!$CheckSchedule -and !$CheckRun) { $null = Get-Command git }
    if (($env:GH_HOST -and $env:GH_HOST -ne 'github.com') -or $env:GIT_DIR -or $env:GIT_WORK_TREE -or $env:GIT_INDEX_FILE) {
        throw 'Use personal PowerShell without repository or host overrides.'
    }
    $user = Api 'user'
    $target = Api "repos/$repo"
    $pages = Api "repos/$repo/pages"
    if ($user.login -ne 'LGblissed' -or !$target.permissions.admin -or $target.full_name -ne $repo -or
        $target.default_branch -ne 'main' -or $target.private -or $target.archived -or $target.disabled -or $pages.build_type -ne 'workflow') {
        throw 'The expected existing public repository, Pages workflow and LGblissed session are required.'
    }
    if ($CheckSchedule -or $CheckRun) {
        $result.commit = (Api "repos/$repo/git/ref/heads/main").object.sha
        if ($result.commit -notmatch '^[a-f0-9]{40}$') { throw 'Cannot identify the current main revision.' }
        if ($CheckRun) {
            $result.live = [ordered]@{ id = $CheckRun; url = "$repoUrl/actions/runs/$CheckRun"; conclusion = 'unverified' }
            Set-Phase 'collection'
            $run = Api "repos/$repo/actions/runs/$CheckRun"
            if ($run.head_branch -ne 'main' -or
                $run.path -ne '.github/workflows/pages.yml' -or $run.event -notin @('workflow_dispatch', 'workflow_run', 'schedule')) {
                throw "Run $CheckRun does not belong to the Pages workflow on main. Select its matching run."
            }
            $run = Wait-Run 'live' $CheckRun -ReturnFailure
            Read-LiveOutcome $run
            return
        }
        Set-Phase 'ci'
        $runs = Api "repos/$repo/actions/workflows/ci.yml/runs?event=push&branch=main&head_sha=$($result.commit)&per_page=1"
        $ci = $runs.workflow_runs | Select-Object -First 1
        if (!$ci -or $ci.head_sha -ne $result.commit) { Write-Host 'CI for the current main revision is pending.'; return }
        $result.ci = [ordered]@{ url = $ci.html_url; conclusion = $ci.conclusion }
        if ($ci.status -ne 'completed') { Write-Host "CI on main is $($ci.status)."; return }
        if ($ci.conclusion -ne 'success') { throw "CI finished with $($ci.conclusion). See $($ci.html_url)." }
        Check-Production
        Set-Phase 'checkpoint'
        Check-Checkpoint
        Set-Phase 'schedule'
        Check-ScheduledRun ([DateTimeOffset]$ci.updated_at)
        return
    }
    Set-Phase 'prepare'
    Run git @('clone', '--single-branch', '--branch', 'main', '--no-tags', '-c', 'core.autocrlf=false', "$repoUrl.git", $checkout)
    $result.commit = Run git @('-C', $checkout, 'rev-parse', 'HEAD')
    Run git @('-C', $checkout, 'merge-base', '--is-ancestor', $baseline, 'HEAD')
    $patchBase = if ((Run git @('-C', $checkout, 'log', '--format=%H', 'HEAD')) -contains $reviewedRevision) {
        $reviewedRevision
    } else { $baseline }
    $result.patchBase = $patchBase
    $paths = @('scripts/Activate-Production.ps1', 'scripts/production.py', 'scripts/replay_acquisition.py', 'edition.py', 'scripts/territorial.py',
        'scripts/observation_log.py', 'scripts/observe_acquisition.py', 'data/sources.json',
        'data/territory.json', 'docs/EXPERIENCIA.md', 'docs/errorlog.md', 'docs/SOURCE-REGISTRY.md',
        'docs/ACQUISITION-REVIEW.md', 'docs/ENGINE-CONSOLIDATION.md', 'docs/ACQUISITION-OBSERVATION.md',
        'docs/acquisition-observation-template.json', '.github/workflows/ci.yml', 'tests/test_acquisition.py',
        'tests/test_production.py', 'tests/test_territorial.py', 'tests/test_consolidation.py', 'tests/production-cli.ps1',
        'tests/fixtures/acquisition-observation-example.json',
        'tests/fixtures/acquisition-observation-log.txt',
        'tests/fixtures/ruta5-list.html', 'tests/fixtures/ruta5-empty.html', 'tests/fixtures/ruta5-changed.html',
        'tests/fixtures/ruta5-8173.html', 'tests/fixtures/ruta5-nonlocal.html', 'tests/fixtures/acquisition-review.json')
    $changed = @()
    $ciAfter = ''
    foreach ($path in $paths) {
        $source = Join-Path $root $path
        $destination = Join-Path $checkout $path
        if (!(Test-Path -LiteralPath $source -PathType Leaf)) { throw "Missing local release file: $path." }
        $remoteHash = if (Test-Path -LiteralPath $destination -PathType Leaf) { (Get-FileHash -LiteralPath $destination).Hash }
        if ((Get-FileHash -LiteralPath $source).Hash -eq $remoteHash) { continue }
        if (Run git @('-C', $checkout, 'diff', '--name-only', $patchBase, 'HEAD', '--', $path)) {
            throw "A different edit to $path is already on main."
        }
        Copy-Item -LiteralPath $source -Destination $destination
        $changed += $path
    }
    if ($changed.Count -gt 0) {
        & (Join-Path $checkout 'scripts/Publish-Preview.ps1') -AuditOnly
        $hooks = Join-Path $job 'no-hooks'
        $null = New-Item -ItemType Directory -Path $hooks
        $email = "$($user.id)+LGblissed@users.noreply.github.com"
        Run git (@('-C', $checkout, '-c', 'core.autocrlf=false', 'add', '--') + $changed)
        $staged = @(Run git @('-C', $checkout, 'diff', '--cached', '--name-only'))
        if (Compare-Object $staged $changed -CaseSensitive) { throw 'Unexpected staged paths.' }
        Run git @('-C', $checkout, '-c', "core.hooksPath=$hooks", '-c', 'user.name=LGblissed',
            '-c', "user.email=$email", 'commit', '--no-gpg-sign', '-m', 'Consolidate acquisition and production observation')
        if (!$PrepareOnly) {
            $result.commit = Run git @('-C', $checkout, 'rev-parse', 'HEAD')
            Set-Phase 'push'
            $ciAfter = [DateTimeOffset]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
            Run git @('-C', $checkout, '-c', "core.hooksPath=$hooks", '-c', 'push.followTags=false',
                '-c', 'credential.https://github.com.helper=', '-c', 'credential.https://github.com.helper=!gh auth git-credential',
                'push', "$repoUrl.git", 'HEAD:refs/heads/main')
        }
    }
    $result.commit = Run git @('-C', $checkout, 'rev-parse', 'HEAD')
    Save-Result
    if ($PrepareOnly) {
        Write-Host "Prepared $($result.commit) locally in $checkout."
        return
    }
    Set-Phase 'ci'
    $ciId = Find-Run 'ci.yml' 'push' 5 $ciAfter
    $ciRun = Wait-Run 'ci' $ciId
    if ((Api "repos/$repo/git/ref/heads/main").object.sha -ne $result.commit) {
        throw 'Main changed during CI. Run again against the verified commit.'
    }
    $variables = Api "repos/$repo/actions/variables"
    $activating = !($variables.variables | Where-Object { $_.name -eq 'CASARES_LIVE' -and $_.value -eq 'true' })
    if ($activating) {
        Run gh @('variable', 'set', 'CASARES_LIVE', '--body', 'true', '--repo', $repo)
    }
    if ($activating) {
        Set-Phase 'collection'
        $url = (Run gh @('workflow', 'run', 'pages.yml', '--repo', $repo, '--ref', 'main', '-f', 'mode=live')) -join "`n"
        if ($url -notmatch '/actions/runs/(\d+)') {
            throw 'GitHub accepted the LIVE trigger without a run ID. Inspect Actions and use -CheckRun with its exact ID.'
        }
        $liveRun = Wait-Run 'live' $Matches[1] -ReturnFailure
        Read-LiveOutcome $liveRun
    } elseif ($changed.Count -gt 0) {
        Set-Phase 'collection'
        $pagesId = Find-Run 'pages.yml' 'workflow_run' 5 $ciRun.updated_at
        $pagesRun = Wait-Run 'live' $pagesId -ReturnFailure
        Read-LiveOutcome $pagesRun
    } else {
        Check-Production
    }
    Set-Phase 'checkpoint'
    Check-Checkpoint
    Set-Phase 'schedule'
    Check-ScheduledRun ([DateTimeOffset]$ciRun.updated_at)
} catch {
    $result.error = ($_.Exception.Message -split '\r?\n')[0]
    $runLink = if ($result.live) { $result.live.url } elseif ($result.ci) { $result.ci.url }
    Write-Warning "Stopped in $($result.phase). SHA: $($result.commit). Run: $runLink. $($result.error)"
    throw
} finally {
    if (Test-Path -LiteralPath $job -PathType Container) { Save-Result }
    Write-Host "Results: $($result.resultPath)"
}
