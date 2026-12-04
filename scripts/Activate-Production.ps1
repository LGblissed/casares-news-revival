[CmdletBinding()]
param([ValidateRange(35, 180)][int]$ScheduleTimeoutMinutes = 95)

$ErrorActionPreference = 'Stop'
$repo = 'LGblissed/casares-news-revival'
$repoUrl = "https://github.com/$repo"
$web = 'https://lgblissed.github.io/casares-news-revival/'
$baseline = '4d44dbc0a877908e6de0029f08ce6a59f0299005'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$job = Join-Path $root ('.preview/production-' + [Guid]::NewGuid().ToString('N'))
$checkout = Join-Path $job 'checkout'
$result = [ordered]@{ commit = $null; ci = $null; live = $null; schedule = $null; checkpoint = $null; web = $null; error = $null }

function Run([string]$program, [string[]]$arguments) {
    & $program @arguments
    if ($LASTEXITCODE -ne 0) { throw "$program $($arguments[0]) failed ($LASTEXITCODE)." }
}

function Api([string]$path) {
    return ((Run gh @('api', '--hostname', 'github.com', $path)) | ConvertFrom-Json)
}

function Save-Result {
    $result | ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 -LiteralPath (Join-Path $job 'result.json')
}

function Find-Run([string]$workflow, [string]$event, [int]$minutes, [string]$createdAfter = '') {
    $until = [DateTimeOffset]::UtcNow.AddMinutes($minutes)
    $query = @('run', 'list', '--repo', $repo, '--workflow', $workflow, '--event', $event, '--branch', 'main',
        '--json', 'databaseId,headSha,url,displayTitle,createdAt', '--limit', '40')
    if ($event -eq 'push') { $query += @('--commit', $result.commit) }
    do {
        $runs = (Run gh $query) | ConvertFrom-Json
        $match = $runs | Where-Object {
            (!$createdAfter -or [DateTimeOffset]::Parse($_.createdAt) -gt [DateTimeOffset]::Parse($createdAfter)) -and
            ($event -ne 'workflow_dispatch' -or $_.displayTitle -eq 'Casares News (live)')
        } | Select-Object -First 1
        if ($match) { return $match.databaseId }
        Start-Sleep -Seconds 12
    } while ([DateTimeOffset]::UtcNow -lt $until)
    throw "No $event run appeared within $minutes minutes."
}

function Wait-Run([string]$key, [string]$id) {
    $result[$key] = [ordered]@{ url = "$repoUrl/actions/runs/$id"; conclusion = 'pending' }
    Save-Result
    Write-Host "$key $($result[$key].url)"
    $until = [DateTimeOffset]::UtcNow.AddMinutes(28)
    do {
        $run = Api "repos/$repo/actions/runs/$id"
        if ($key -eq 'ci' -and $run.head_sha -ne $result.commit) { throw 'CI is running a different commit.' }
        if ($run.status -eq 'completed') {
            $result[$key].conclusion = $run.conclusion
            Save-Result
            if ($run.conclusion -ne 'success') { throw "$key finished with $($run.conclusion)." }
            return $run
        }
        Start-Sleep -Seconds 10
    } while ([DateTimeOffset]::UtcNow -lt $until)
    throw "$key is still running after 28 minutes."
}

function Check-Production {
    $until = [DateTimeOffset]::UtcNow.AddMinutes(5)
    do {
        try {
            $page = Invoke-WebRequest -Uri $web -TimeoutSec 15 -UseBasicParsing
            $snapshot = Invoke-RestMethod -Uri "${web}news.json" -Headers @{ 'Cache-Control' = 'no-cache' } -TimeoutSec 15
            $live = @($snapshot.articles | Where-Object { $_.source -eq 'municipalidad' -and $_.via -ne $_.url })
            if ($page.StatusCode -eq 200 -and $page.Content -match 'Casares News' -and
                $snapshot.deployment.commit -eq $result.commit -and $snapshot.deployment.hasLive -and
                $snapshot.deployment.digest -match '^[a-f0-9]{64}$' -and $live.Count -gt 0) {
                $result.web = $web
                Save-Result
                Write-Host "Verified $($live.Count) acquired municipal links in the public edition."
                return
            }
        } catch { Write-Verbose $_.Exception.Message }
        Start-Sleep -Seconds 12
    } while ([DateTimeOffset]::UtcNow -lt $until)
    throw 'Pages has not served the verified revision with acquired municipal links.'
}

$null = New-Item -ItemType Directory -Path $job
try {
    $null = Get-Command git, gh, python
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
    Run git @('clone', '--single-branch', '--branch', 'main', '--no-tags', '-c', 'core.autocrlf=false', "$repoUrl.git", $checkout)
    Run git @('-C', $checkout, 'merge-base', '--is-ancestor', $baseline, 'HEAD')
    $paths = @('CHANGELOG.md', 'README.md', 'docs/SOURCE-REGISTRY.md', 'scripts/Activate-Production.ps1',
        'scripts/production.py', 'site/index.html', 'site/assets/app.mjs', 'site/assets/style.css', 'site/assets/theme.js',
        'tests/browser.mjs', 'tests/site.test.mjs', 'tests/test_production.py')
    $removed = @('scripts/weather.py', 'site/assets/weather.mjs')
    $changed = @()
    foreach ($path in ($paths + $removed)) {
        $source = Join-Path $root $path
        $destination = Join-Path $checkout $path
        if ($path -in $removed -and !(Test-Path -LiteralPath $destination)) { continue }
        if ((Test-Path -LiteralPath $source -PathType Leaf) -and (Test-Path -LiteralPath $destination -PathType Leaf) -and
            (Get-FileHash -LiteralPath $source).Hash -eq (Get-FileHash -LiteralPath $destination).Hash) { continue }
        if (Run git @('-C', $checkout, 'diff', '--name-only', $baseline, 'HEAD', '--', $path)) {
            throw "A different edit to $path is already on main."
        }
        if ($path -in $removed) { Remove-Item -LiteralPath $destination }
        else { Copy-Item -LiteralPath $source -Destination $destination }
        $changed += $path
    }
    if ($changed.Count -gt 0) {
        Run git (@('-C', $checkout, '-c', 'core.autocrlf=false', 'add', '--') + $changed)
        $staged = Run git @('-C', $checkout, 'diff', '--cached', '--name-only')
        if ($staged | Where-Object { $_ -cnotin ($paths + $removed) }) { throw 'Unexpected change staged.' }
        & (Join-Path $checkout 'scripts/Publish-Preview.ps1') -AuditOnly
        $hooks = Join-Path $job 'no-hooks'
        $null = New-Item -ItemType Directory -Path $hooks
        $email = "$($user.id)+LGblissed@users.noreply.github.com"
        Run git @('-C', $checkout, '-c', "core.hooksPath=$hooks", '-c', 'user.name=LGblissed',
            '-c', "user.email=$email", 'commit', '--no-gpg-sign', '-m', 'Remove weather integration and fix the mobile theme switch')
        Run git @('-C', $checkout, '-c', "core.hooksPath=$hooks", '-c', 'push.followTags=false',
            '-c', 'credential.https://github.com.helper=', '-c', 'credential.https://github.com.helper=!gh auth git-credential',
            'push', "$repoUrl.git", 'HEAD:refs/heads/main')
    }
    $result.commit = Run git @('-C', $checkout, 'rev-parse', 'HEAD')
    Save-Result
    $ciId = Find-Run 'ci.yml' 'push' 5
    $null = Wait-Run 'ci' $ciId
    if ((Api "repos/$repo/git/ref/heads/main").object.sha -ne $result.commit) {
        throw 'Main changed during CI. Run again against the verified commit.'
    }
    $variables = Api "repos/$repo/actions/variables"
    if (!($variables.variables | Where-Object { $_.name -eq 'CASARES_LIVE' -and $_.value -eq 'true' })) {
        Run gh @('variable', 'set', 'CASARES_LIVE', '--body', 'true', '--repo', $repo)
    }
    $started = [DateTimeOffset]::UtcNow.AddSeconds(-2).ToString('o')
    $url = (Run gh @('workflow', 'run', 'pages.yml', '--repo', $repo, '--ref', 'main', '-f', 'mode=live')) -join "`n"
    if ($url -match '/actions/runs/(\d+)') { $liveId = $Matches[1] }
    else { $liveId = Find-Run 'pages.yml' 'workflow_dispatch' 5 $started }
    $liveRun = Wait-Run 'live' $liveId
    Check-Production

    Write-Host "Waiting for the next automatic news run, up to $ScheduleTimeoutMinutes minutes."
    $scheduledId = Find-Run 'pages.yml' 'schedule' $ScheduleTimeoutMinutes $liveRun.updated_at
    $scheduledRun = Wait-Run 'schedule' $scheduledId
    $scheduledJobs = (Api "repos/$repo/actions/runs/$scheduledId/jobs").jobs
    if ($scheduledRun.event -ne 'schedule' -or
        !($scheduledJobs | Where-Object { $_.name -eq 'prepare' -and $_.conclusion -eq 'success' })) {
        throw 'The scheduled run did not execute the production collection job.'
    }
    Check-Production
    $checkpoint = (Api "repos/$repo/git/ref/heads/casares-state").object.sha
    if ($checkpoint -notmatch '^[a-f0-9]{40}$') { throw 'GitHub did not confirm the production checkpoint.' }
    $files = @(Api "repos/$repo/contents?ref=$checkpoint")
    if ($files.Count -ne 1 -or $files[0].path -ne 'state.json') {
        throw 'The production checkpoint should contain only state.json.'
    }
    $result.checkpoint = $checkpoint
    Write-Host "Production and a later automatic news run verified at $web."
} catch {
    $result.error = ($_.Exception.Message -split '\r?\n')[0]
    throw
} finally {
    Save-Result
    Write-Host "Results: $(Join-Path $job 'result.json')"
}
