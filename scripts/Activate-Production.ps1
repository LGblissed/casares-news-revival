[CmdletBinding(DefaultParameterSetName='Publish')]
param(
    [Parameter(Mandatory, ParameterSetName='Schedule')][switch]$CheckSchedule,
    [Parameter(Mandatory, ParameterSetName='Prepare')][switch]$PrepareOnly
)

$ErrorActionPreference = 'Stop'
$repo = 'LGblissed/casares-news-revival'
$repoUrl = "https://github.com/$repo"
$web = 'https://lgblissed.github.io/casares-news-revival/'
$baseline = 'a2a232e5af3725d8d85c558e0da5c801db0b0e5a'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$job = Join-Path $root ('.preview/production-' + [Guid]::NewGuid().ToString('N'))
$checkout = Join-Path $job 'checkout'
$result = [ordered]@{ mode = $PSCmdlet.ParameterSetName; baseline = $baseline; commit = $null;
    ci = $null; live = $null; schedule = $null; checkpoint = $null; web = $null; error = $null }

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
    $query += @('--commit', $result.commit)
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
        if ($run.head_sha -ne $result.commit) { throw "$key is running a different commit." }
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

function Get-PublicEdition {
    return Invoke-RestMethod -Uri "${web}news.json" -Headers @{ 'Cache-Control' = 'no-cache' } -TimeoutSec 15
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

function Check-Production([int]$minutes) {
    $until = [DateTimeOffset]::UtcNow.AddMinutes($minutes)
    Write-Host "Checking the public edition at $web for $($result.commit)."
    do {
        try {
            $page = Invoke-WebRequest -Uri $web -TimeoutSec 15 -UseBasicParsing
            $snapshot = Get-PublicEdition
            $live = @(Get-RecentPress $snapshot)
            if ($page.StatusCode -eq 200 -and $page.Content -match 'Casares News' -and
                $snapshot.deployment.commit -eq $result.commit -and $snapshot.deployment.hasLive -and
                $snapshot.deployment.digest -match '^[a-f0-9]{64}$' -and $live.Count -gt 0) {
                $result.web = $web
                Save-Result
                foreach ($publisher in ($live | Group-Object { $_.source })) {
                    Write-Host "Public articles acquired in the last seven local days: $($publisher.Name) ($($publisher.Count))."
                }
                return
            }
        } catch { Write-Verbose $_.Exception.Message }
        if ([DateTimeOffset]::UtcNow -lt $until) { Start-Sleep -Seconds 12 }
    } while ([DateTimeOffset]::UtcNow -lt $until)
    throw 'Pages has not served the verified revision with press articles acquired in the last seven local days.'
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
        $result.schedule.latest = [ordered]@{ url = $latest.html_url; commit = $latest.head_sha; at = $latest.created_at }
    }
    if ($workflow.state -ne 'active' -or !$liveEnabled) {
        $result.schedule.conclusion = 'disabled'
        $result.schedule.reason = if ($workflow.state -ne 'active') { "Pages workflow state: $($workflow.state)." }
            else { 'CASARES_LIVE is not set to true.' }
        Write-Host "Automatic collection: disabled. $($result.schedule.reason)"
        return
    }
    foreach ($run in $runs) {
        if ($run.head_branch -ne 'main' -or $run.head_sha -ne $result.commit -or $run.event -ne 'schedule' -or
            [DateTimeOffset]$run.created_at -lt $afterCi) { continue }
        if (!$result.schedule.url) {
            $result.schedule.url = $run.html_url
            $result.schedule.conclusion = if ($run.status -eq 'completed') { $run.conclusion } else { $run.status }
            if ($result.schedule.conclusion -eq 'success') { $result.schedule.conclusion = 'collection-unverified' }
        }
        if ($run.conclusion -ne 'success') { continue }
        $jobs = (Api "repos/$repo/actions/runs/$($run.id)/attempts/$($run.run_attempt)/jobs").jobs
        $collector = $jobs | Where-Object {
            $_.name -eq 'prepare' -and $_.conclusion -eq 'success' -and
            ($_.steps | Where-Object { $_.name -eq 'Collect, persist and compare public editions' -and $_.conclusion -eq 'success' })
        } | Select-Object -First 1
        if ($collector) {
            $result.schedule.url = $run.html_url
            $result.schedule.conclusion = 'success'
            Write-Host "Automatic collection verified: $($run.html_url)"
            return
        }
    }
    if ($result.schedule.url) {
        if ($result.schedule.conclusion -eq 'collection-unverified') {
            $result.schedule.reason = 'The workflow finished, but the collection step did not complete successfully.'
        }
        Write-Host "Automatic collection: $($result.schedule.conclusion). $($result.schedule.url)"
        if ($result.schedule.reason) { Write-Host $result.schedule.reason }
        return
    }
    if (!$latest) {
        $result.schedule.reason = 'GitHub has not recorded a scheduled run for Pages.'
    } elseif ($latest.head_sha -ne $result.commit -or $latest.head_branch -ne 'main') {
        $result.schedule.reason = "The latest scheduled run used a different revision or branch. $($latest.html_url)"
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

$null = New-Item -ItemType Directory -Path $job
try {
    $null = Get-Command gh
    if (!$CheckSchedule) { $null = Get-Command git, python }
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
    if ($CheckSchedule) {
        $result.commit = (Api "repos/$repo/git/ref/heads/main").object.sha
        if ($result.commit -notmatch '^[a-f0-9]{40}$') { throw 'Cannot identify the current main revision.' }
        $runs = Api "repos/$repo/actions/workflows/ci.yml/runs?event=push&branch=main&head_sha=$($result.commit)&per_page=1"
        $ci = $runs.workflow_runs | Select-Object -First 1
        if (!$ci -or $ci.head_sha -ne $result.commit) { Write-Host 'CI for the current main revision is pending.'; return }
        $result.ci = [ordered]@{ url = $ci.html_url; conclusion = $ci.conclusion }
        if ($ci.status -ne 'completed') { Write-Host "CI on main is $($ci.status)."; return }
        if ($ci.conclusion -ne 'success') { throw "CI finished with $($ci.conclusion). See $($ci.html_url)." }
        Check-Production 0
        Check-Checkpoint
        Check-ScheduledRun ([DateTimeOffset]$ci.updated_at)
        return
    }
    Run git @('clone', '--single-branch', '--branch', 'main', '--no-tags', '-c', 'core.autocrlf=false', "$repoUrl.git", $checkout)
    Run git @('-C', $checkout, 'merge-base', '--is-ancestor', $baseline, 'HEAD')
    $earlierPaths = @('.github/workflows/pages.yml', 'README.md', 'edition.py', 'data/sources.json', 'data/territory.json', 'docs/ACQUISITION.md',
        'docs/CONTEXTUAL-ACQUISITION.md', 'scripts/audit_acquisition.py',
        'scripts/audit_context.py', 'scripts/production.py', 'scripts/territorial.py', 'tests/test_acquisition.py',
        'tests/test_edition.py', 'tests/test_territorial.py', 'tests/fixtures/context-sample.json',
        'site/assets/model.mjs', 'tests/site.test.mjs', 'docs/FINAL-RELEASE-REPORT.md')
    $mobilePaths = @('site/index.html', 'site/assets/app.mjs', 'site/assets/style.css',
        'tests/browser.mjs', 'docs/EXPERIENCIA.md', 'scripts/Activate-Production.ps1')
    # The last locally audited candidate can have a different commit ID after publishing.
    $previousMobile = @{
        'site/index.html' = '74bf93ccf302fe94b1370839968ba96bb6c8b023733f0e5fe0dfeea7e68431bd'
        'site/assets/app.mjs' = '130fe9f53dd59982e1d4f033f08f459b46d57645171642aafe2a172bab6deb12'
        'site/assets/style.css' = '64279ff82f419f3c08135f365a474229660a8545e649ec1ce9603c0acec5ce42'
        'tests/browser.mjs' = 'bd5479548c904d657e49a6f6bd69a6330055f04efb05562b97de1a16a12c4206'
        'docs/EXPERIENCIA.md' = 'f11a4809cd7c70102d44840da37bf032c57843e2ac10810216cb6edc8204d91a'
        'scripts/Activate-Production.ps1' = '025221960912fa9bf53834c38ff3ebfa8f35163ed67ed3e41c7c9aa35efc713c'
    }
    $paths = $earlierPaths + $mobilePaths
    $changed = @()
    foreach ($path in $paths) {
        $source = Join-Path $root $path
        $destination = Join-Path $checkout $path
        if (!(Test-Path -LiteralPath $source -PathType Leaf)) { throw "Missing local release file: $path." }
        $remoteHash = if (Test-Path -LiteralPath $destination -PathType Leaf) { (Get-FileHash -LiteralPath $destination).Hash }
        if ((Get-FileHash -LiteralPath $source).Hash -eq $remoteHash) { continue }
        if ((Run git @('-C', $checkout, 'diff', '--name-only', $baseline, 'HEAD', '--', $path)) -and
            (!$previousMobile.ContainsKey($path) -or $previousMobile[$path] -ne $remoteHash)) {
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
        $parts = @(
            @{ paths = $earlierPaths; message = 'Integrate approved acquisition and scheduled trigger changes' }
            @{ paths = $mobilePaths; message = 'Integrate the Bento and Identidad Casarense mobile experience' }
        )
        foreach ($part in $parts) {
            $toStage = @($part.paths | Where-Object { $_ -cin $changed })
            if ($toStage.Count -eq 0) { continue }
            Run git (@('-C', $checkout, '-c', 'core.autocrlf=false', 'add', '--') + $toStage)
            $staged = @(Run git @('-C', $checkout, 'diff', '--cached', '--name-only'))
            if (Compare-Object $staged $toStage -CaseSensitive) { throw 'Unexpected staged paths.' }
            Run git @('-C', $checkout, '-c', "core.hooksPath=$hooks", '-c', 'user.name=LGblissed',
                '-c', "user.email=$email", 'commit', '--no-gpg-sign', '-m', $part.message)
        }
        if (!$PrepareOnly) {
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
    Write-Host "Checking CI for $($result.commit)."
    $ciId = Find-Run 'ci.yml' 'push' 5
    $ciRun = Wait-Run 'ci' $ciId
    if ((Api "repos/$repo/git/ref/heads/main").object.sha -ne $result.commit) {
        throw 'Main changed during CI. Run again against the verified commit.'
    }
    $variables = Api "repos/$repo/actions/variables"
    $activating = !($variables.variables | Where-Object { $_.name -eq 'CASARES_LIVE' -and $_.value -eq 'true' })
    if ($activating) {
        Run gh @('variable', 'set', 'CASARES_LIVE', '--body', 'true', '--repo', $repo)
    }
    if ($activating -or $changed.Count -gt 0) {
        $started = [DateTimeOffset]::UtcNow.AddSeconds(-2).ToString('o')
        $url = (Run gh @('workflow', 'run', 'pages.yml', '--repo', $repo, '--ref', 'main', '-f', 'mode=live')) -join "`n"
        if ($url -match '/actions/runs/(\d+)') { $liveId = $Matches[1] }
        else { $liveId = Find-Run 'pages.yml' 'workflow_dispatch' 5 $started }
        $null = Wait-Run 'live' $liveId
    } else {
        Write-Host 'Production is enabled. The successful CI run triggers Pages automatically.'
    }
    Check-Production 15
    Check-Checkpoint
    Save-Result
    Check-ScheduledRun ([DateTimeOffset]$ciRun.updated_at)
} catch {
    $result.error = ($_.Exception.Message -split '\r?\n')[0]
    throw
} finally {
    Save-Result
    Write-Host "Results: $(Join-Path $job 'result.json')"
}
