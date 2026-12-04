[CmdletBinding()]
param([ValidateRange(35, 180)][int]$ScheduleTimeoutMinutes = 95)

$ErrorActionPreference = 'Stop'
$repo = 'LGblissed/casares-news-revival'
$repoUrl = "https://github.com/$repo"
$web = 'https://lgblissed.github.io/casares-news-revival/'
$weatherUrl = "https://raw.githubusercontent.com/$repo/casares-state/weather.json"
$baseline = '5565f5d61f176fa9fa1ac7508fe49f380bb3945d'
# Accept the audited Autonomous Production blobs when upgrading a checkout that
# already contains that phase. Any other concurrent edits still need review.
$previousBlobs = @{
    'scripts/Activate-Production.ps1' = 'f45a772b20e7a273b2954a198e18d508985e2443'
    'scripts/production.py' = '888f86356dbb4be273b351fa109f685141020ba9'
    'site/assets/style.css' = '5ae577c1dcac492379a3b91919122a091f323c6a'
    'site/assets/app.mjs' = 'd5e09e5685b5abbbea9aa01bf0f1f53b1cf0e9ca'
    'site/index.html' = '79aeb53fd4e43c9a6a8ce1d65ae93d02222addfa'
    'tests/browser.mjs' = '34c0782a5a81a6cd92f6d56812a742f5932a6a13'
}
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$job = Join-Path $root ('.preview/production-' + [Guid]::NewGuid().ToString('N'))
$checkout = Join-Path $job 'checkout'
$result = [ordered]@{ commit = $null; ci = $null; live = $null; schedule = $null; weather = $null; web = $null; error = $null }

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
            $fresh = @{ 'Cache-Control' = 'no-cache' }
            $snapshot = Invoke-RestMethod -Uri "${web}news.json" -Headers $fresh -TimeoutSec 15
            $forecast = Invoke-RestMethod -Uri $weatherUrl -Headers $fresh -TimeoutSec 15
            $observed = [DateTimeOffset]::Parse($forecast.observedAt)
            $age = [DateTimeOffset]::UtcNow - $observed
            $live = @($snapshot.articles | Where-Object { $_.source -eq 'municipalidad' -and $_.via -ne $_.url })
            if ($page.StatusCode -eq 200 -and $page.Content -match 'Casares News' -and
                $snapshot.deployment.commit -eq $result.commit -and $snapshot.deployment.hasLive -and
                $snapshot.deployment.digest -match '^[a-f0-9]{64}$' -and
                $live.Count -gt 0 -and $forecast.version -eq 1 -and $forecast.days.Count -eq 5 -and
                $age.TotalMinutes -ge -30 -and $age.TotalMinutes -lt 90) {
                $result.web = $web
                Save-Result
                Write-Host "Verified $($live.Count) acquired municipal links and a five-day weather edition."
                return @{ observed = $observed; digest = $snapshot.deployment.digest }
            }
        } catch { Write-Verbose $_.Exception.Message }
        Start-Sleep -Seconds 12
    } while ([DateTimeOffset]::UtcNow -lt $until)
    throw 'Pages, LIVE municipal links or fresh weather have not been confirmed.'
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
    $paths = @('.github/workflows/ci.yml', '.github/workflows/pages.yml', 'CHANGELOG.md', 'README.md',
        'data/sources.json', 'docs/SOURCE-REGISTRY.md', 'docs/START_HERE.md', 'edition.py',
        'scripts/Activate-Production.ps1', 'scripts/Publish-Preview.ps1', 'scripts/production.py', 'scripts/weather.py',
        'site/index.html', 'site/assets/app.mjs', 'site/assets/model.mjs', 'site/assets/style.css', 'site/assets/weather.mjs',
        'tests/browser.mjs', 'tests/site.test.mjs', 'tests/test_production.py', 'scripts/source_health.py')
    $changed = @()
    foreach ($path in $paths) {
        $source = Join-Path $root $path
        $destination = Join-Path $checkout $path
        if ($path -eq 'scripts/source_health.py' -and !(Test-Path -LiteralPath $destination)) { continue }
        if ((Test-Path -LiteralPath $source -PathType Leaf) -and (Test-Path -LiteralPath $destination -PathType Leaf) -and
            (Get-FileHash -LiteralPath $source).Hash -eq (Get-FileHash -LiteralPath $destination).Hash) { continue }
        if (Run git @('-C', $checkout, 'diff', '--name-only', $baseline, 'HEAD', '--', $path)) {
            if (!$previousBlobs.ContainsKey($path) -or !(Test-Path -LiteralPath $destination -PathType Leaf) -or
                (Run git @('-C', $checkout, 'rev-parse', "HEAD:$path")) -ne $previousBlobs[$path]) {
                throw "A different edit to $path is already on main."
            }
        }
        if ($path -eq 'scripts/source_health.py') { Remove-Item -LiteralPath $destination }
        else { Copy-Item -LiteralPath $source -Destination $destination }
        $changed += $path
    }
    if ($changed.Count -gt 0) {
        Run git (@('-C', $checkout, '-c', 'core.autocrlf=false', 'add', '--') + $changed)
        $staged = Run git @('-C', $checkout, 'diff', '--cached', '--name-only')
        if ($staged | Where-Object { $_ -cnotin $paths }) { throw 'Unexpected change staged.' }
        & (Join-Path $checkout 'scripts/Publish-Preview.ps1') -AuditOnly
        $hooks = Join-Path $job 'no-hooks'
        $null = New-Item -ItemType Directory -Path $hooks
        $email = "$($user.id)+LGblissed@users.noreply.github.com"
        Run git @('-C', $checkout, '-c', "core.hooksPath=$hooks", '-c', 'user.name=LGblissed',
            '-c', "user.email=$email", 'commit', '--no-gpg-sign', '-m', 'Finalize the Casares News production design')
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
    $initial = Check-Production

    Write-Host "Waiting for an automatic weather update without a Pages deployment, up to $ScheduleTimeoutMinutes minutes."
    $deadline = [DateTimeOffset]::UtcNow.AddMinutes($ScheduleTimeoutMinutes)
    $afterRun = $liveRun.updated_at
    do {
        $remaining = [int][Math]::Ceiling(($deadline - [DateTimeOffset]::UtcNow).TotalMinutes)
        $scheduledId = Find-Run 'pages.yml' 'schedule' $remaining $afterRun
        $scheduledRun = Wait-Run 'schedule' $scheduledId
        $scheduledJobs = (Api "repos/$repo/actions/runs/$scheduledId/jobs").jobs
        if (!($scheduledJobs | Where-Object { $_.name -eq 'prepare' -and $_.conclusion -eq 'success' })) {
            throw 'The scheduled run did not execute the production collection job.'
        }
        $current = Check-Production
        $deployed = $scheduledJobs | Where-Object { $_.name -eq 'deploy' -and $_.conclusion -ne 'skipped' }
        if ($current.observed -gt $initial.observed -and !$deployed -and $initial.digest -eq $current.digest) {
            $result.weather = [ordered]@{ url = $weatherUrl; before = $initial.observed.ToString('o')
                after = $current.observed.ToString('o'); unchangedEdition = $current.digest }
            Save-Result
            Write-Host "Production verified at $web. Weather advanced while Pages skipped deployment."
            return
        }
        $initial = $current
        $afterRun = $scheduledRun.updated_at
    } while ([DateTimeOffset]::UtcNow -lt $deadline)
    throw 'Automatic runs were observed, but an independent weather update was not confirmed before the deadline.'
} catch {
    $result.error = ($_.Exception.Message -split '\r?\n')[0]
    throw
} finally {
    Save-Result
    Write-Host "Results: $(Join-Path $job 'result.json')"
}
