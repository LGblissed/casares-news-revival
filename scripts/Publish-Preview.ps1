[CmdletBinding()]
param([switch]$AuditOnly, [switch]$ContinueRelease)

$ErrorActionPreference = 'Stop'
$owner = 'LGblissed'
$repository = "$owner/casares-news-revival"
$web = 'https://lgblissed.github.io/casares-news-revival/'
$repoUrl = "https://github.com/$repository"
$origin = "$repoUrl.git"
$upstream = 'https://github.com/Pastorsin/casares-news.git'
$tag = 'v0.9.0-preview.1'
$project = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$job = Join-Path $project ('.preview/github-publish-' + [Guid]::NewGuid().ToString('N'))
$result = [ordered]@{
    mode = 'demo'; sourceAudit = 'pending'; historyAudit = 'pending'; error = $null
    repository = $null; originalCommit = $null; previousCommit = $null; browserCommit = $null; commit = $null
    ci = $null; check = $null; demo = $null; website = $null; release = $null
}

$secretPattern = '-----BEGIN ([A-Z]+ )?PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|(AKIA|ASIA)[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{18,}|[A-Za-z][A-Za-z0-9+.-]*://[^/ @:]+:[^/ @]+@|^[ ]*(AWS_SECRET_ACCESS_KEY|GH_TOKEN|GITHUB_TOKEN|API_KEY|SECRET_KEY|VAPID_PRIVATE_KEY|DATABASE_PASSWORD) *= *["'']?[A-Za-z0-9+/=_-]{16,}'
$privateName = '(?i)(^|/)(\.git|\.ssh|\.aws|\.codex|\.cache|\.preview|\.npmrc|\.netrc|\.pypirc|credentials(\.json)?|secrets?(\.json|\.ya?ml)?|id_(rsa|ed25519)|thumbs\.db)(/|$)|\.(pem|key|pfx|p12|kdbx|sqlite3?|db|log|zip)$'
$dotenvName = '(?i)(^|/)\.env(\..*)?$'

function Invoke-Checked([string]$program, [string[]]$arguments) {
    & $program @arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$program $($arguments[0]) failed with exit code $LASTEXITCODE."
    }
}

function Get-Api([string]$endpoint, [switch]$AllowNotFound) {
    $ErrorActionPreference = 'Continue'
    $lines = & gh api --hostname github.com $endpoint 2>&1
    $code = $LASTEXITCODE
    $body = $lines -join "`n"
    if ($code -eq 0) { return ($body | ConvertFrom-Json) }
    if ($AllowNotFound -and $body -match '\(HTTP 404\)') { return $null }
    throw "GitHub API request failed for $endpoint.`n$body"
}

function Save-Result {
    $result | ConvertTo-Json -Depth 8 | Set-Content -Encoding UTF8 (Join-Path $job 'result.json')
}

function Read-JsonFile([string]$path) {
    return (Get-Content -Raw -Encoding UTF8 -LiteralPath $path | ConvertFrom-Json)
}

function Test-ReleaseArchive([string]$archivePath) {
    $rootFiles = '^(?:\.gitignore|CHANGELOG\.md|LICENSE|README\.md|SECURITY\.md|edition\.py|package\.json)$'
    $sections = '^(?:\.github/workflows/|data/|docs/|scripts/|site/|tests/)'
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($archivePath)
    $paths = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    try {
        foreach ($entry in $archive.Entries) {
            $path = $entry.FullName
            if ($path -cnotmatch '^[.A-Za-z0-9_ /-]+$' -or $path -match '(^|/)(\.{1,2}|)(/|$)' -or
                ($path -cnotmatch $rootFiles -and $path -cnotmatch $sections) -or
                $path -match $privateName -or $path -match $dotenvName -or $path -match '(?i)(^|/)linkedin[^/]*$' -or
                !$paths.Add($path) -or $entry.Length -gt 4MB) {
                throw 'Source archive contains an unexpected, private or oversized member.'
            }
            if ($path -cnotmatch '\.(jpg|png|ico)$') {
                $reader = [IO.StreamReader]::new($entry.Open())
                try {
                    if (($reader.ReadToEnd() -split '\r?\n') -cmatch $secretPattern) {
                        throw "Credential pattern in $path."
                    }
                } finally {
                    $reader.Dispose()
                }
            }
        }
    } finally {
        $archive.Dispose()
    }
    foreach ($required in @('.gitignore', 'CHANGELOG.md', 'LICENSE', 'README.md', 'SECURITY.md', 'edition.py', 'package.json',
        'site/index.html', 'data/sources.json', 'docs/CONTRIBUTING.md', 'docs/FINAL-RELEASE-REPORT.md',
        'docs/SOURCE-REGISTRY.md', 'docs/START_HERE.md', 'scripts/Abrir Casares News.cmd', 'scripts/launch.py',
        '.github/workflows/ci.yml', '.github/workflows/pages.yml')) {
        if (!$paths.Contains($required)) { throw "Missing release file: $required." }
    }
    Write-Host "Audited $($paths.Count) source files."
    return @($paths | Sort-Object)
}

function Test-History([string]$checkout) {
    $commits = Invoke-Checked git @('-C', $checkout, 'rev-list', 'HEAD')
    foreach ($revision in $commits) {
        $paths = Invoke-Checked git @('-C', $checkout, 'ls-tree', '-r', '--name-only', $revision)
        if ($paths -match $privateName -or @($paths | Where-Object {
                $_ -match $dotenvName -and $_ -cne '.env'
            }).Count -gt 0) {
            throw "Unexpected private filename in historical commit $revision. Review before publishing."
        }
        if ($paths -ccontains '.env') {
            $envLines = Invoke-Checked git @('-C', $checkout, 'show', "${revision}:.env")
            $publicSetting = '^(?:\s*(?:#.*)?|NODE_PATH=src/?|REACT_APP_API_URL(?:_DEVELOP)?=https?://casares-news\.herokuapp\.com/?|REACT_APP_PUBLIC_VAPID_KEY=)$'
            if (@($envLines | Where-Object { $_ -cnotmatch $publicSetting }).Count -gt 0) {
                throw "Unrecognized historical environment setting in $revision. Review before publishing."
            }
        }
        $null = & git -C $checkout grep -I -l -E -e $secretPattern $revision --
        if ($LASTEXITCODE -ne 1) {
            throw "Historical credential scan found a match or could not finish in $revision."
        }
    }
    Write-Host "Audited $(@($commits).Count) historical commits reachable from the original default branch."
}

function New-PreviewPackage([string]$sourceRoot) {
    $dist = Join-Path $job 'dist'
    $package = Join-Path $job 'package'
    $sourceZip = Join-Path $package 'Casares-News-Final-Source.zip'
    $demoZip = Join-Path $package 'Casares-News-Final-Demo.zip'
    Push-Location -LiteralPath $sourceRoot
    try {
        Invoke-Checked python @('edition.py', 'build', '--out', $dist, '--state', (Join-Path $job 'demo-state.json')) | Out-Host
        Invoke-Checked python @('scripts/package_release.py', '--site', $dist, '--out', $package) | Out-Host
    } finally {
        Pop-Location
    }
    $files = Test-ReleaseArchive $sourceZip
    $fallback = Read-JsonFile (Join-Path $dist 'news.json')
    if ($fallback.version -ne 1 -or $fallback.lastAttempt -or !$fallback.articles -or
        @($fallback.sources | Where-Object { $_.acceptance -eq 'ACTIVE' -or $_.status -ne 'seed' }).Count -gt 0) {
        throw 'This release requires a dated fallback without active automated publishers.'
    }
    $result.sourceAudit = 'passed'
    return @{ files = $files; fallback = $fallback; sourceZip = $sourceZip; demoZip = $demoZip; path = $package }
}

function Assert-TargetRepository($remote) {
    if ($remote.full_name -ne $repository -or $remote.private -or $remote.archived -or $remote.disabled -or
        !$remote.permissions.admin) {
        throw 'The target must be the expected writable public repository.'
    }
    $result.repository = $repoUrl
    Save-Result
    $liveSetting = Get-Api "repos/$repository/actions/variables/CASARES_LIVE" -AllowNotFound
    if ($liveSetting.value -eq 'true') { throw 'Target repository already enables live acquisition. Review its settings.' }
}

function New-PreviewCommit([string]$checkout, [string]$message, [switch]$LocalOnly) {
    $email = "$($user.id)+$owner@users.noreply.github.com"
    $emptyHooks = Join-Path $job 'no-hooks'
    $null = New-Item -ItemType Directory -Path $emptyHooks -Force
    Invoke-Checked git @('-C', $checkout, '-c', "core.hooksPath=$emptyHooks", '-c', "user.name=$owner",
        '-c', "user.email=$email", 'commit', '--no-gpg-sign', '-m', $message)
    $result.commit = Invoke-Checked git @('-C', $checkout, 'rev-parse', 'HEAD')
    Invoke-Checked git @('-C', $checkout, 'merge-base', '--is-ancestor', $result.originalCommit, $result.commit)
    Save-Result
    if (!$LocalOnly) { Push-Preview $checkout $emptyHooks }
}

function Stage-Continuation([string]$checkout, [string]$releaseBase, [string[]]$paths, [string[]]$removed = @()) {
    $changedPaths = @()
    foreach ($path in $paths) {
        $local = Join-Path $project $path
        $current = Join-Path $checkout $path
        if ((Test-Path -LiteralPath $current -PathType Leaf) -and
            (Get-FileHash -LiteralPath $local).Hash -eq (Get-FileHash -LiteralPath $current).Hash) {
            continue
        }
        $remoteChange = Invoke-Checked git @('-C', $checkout, 'diff', '--name-only', $releaseBase, 'HEAD', '--', $path)
        if ($remoteChange) { throw "The published branch has a different change in $path. Review it before continuing." }
        Copy-Item -LiteralPath $local -Destination $current
        $changedPaths += $path
    }
    foreach ($path in $removed) {
        $current = Join-Path $checkout $path
        if (!(Test-Path -LiteralPath $current)) { continue }
        $remoteChange = Invoke-Checked git @('-C', $checkout, 'diff', '--name-only', $releaseBase, 'HEAD', '--', $path)
        if ($remoteChange -or !(Test-Path -LiteralPath $current -PathType Leaf)) {
            throw "The published branch has a different change in $path. Review it before removing the file."
        }
        Remove-Item -LiteralPath $current
        $changedPaths += $path
    }
    if (!$changedPaths) { return $false }
    Invoke-Checked git (@('-C', $checkout, '-c', 'core.autocrlf=false', 'add', '--') + $changedPaths)
    $staged = @(Invoke-Checked git @('-C', $checkout, 'diff', '--cached', '--name-only'))
    if ($staged | Where-Object { $_ -cnotin $changedPaths }) { throw 'An unexpected path is staged.' }
    return ($staged.Count -gt 0)
}

function Find-Run([string]$workflow, [string]$event, [string[]]$exclude = @()) {
    for ($attempt = 0; $attempt -lt 12; $attempt++) {
        $fields = 'databaseId,headSha,url'
        $json = Invoke-Checked gh @('run', 'list', '--repo', $repository, '--workflow', $workflow,
            '--branch', 'main', '--commit', $result.commit, '--event', $event, '--json', $fields, '--limit', '20')
        $run = ($json | ConvertFrom-Json) | Where-Object {
            $_.headSha -eq $result.commit -and [string]$_.databaseId -notin $exclude
        } | Select-Object -First 1
        if ($run) { return $run }
        Start-Sleep -Seconds 5
    }
    return $null
}

function Start-Workflow([string]$workflow, [string]$mode = '') {
    $list = Invoke-Checked gh @('run', 'list', '--repo', $repository, '--workflow', $workflow,
        '--branch', 'main', '--commit', $result.commit, '--event', 'workflow_dispatch',
        '--json', 'databaseId', '--limit', '20')
    $previous = @(($list | ConvertFrom-Json) | ForEach-Object { [string]$_.databaseId })
    $dispatch = @('workflow', 'run', $workflow, '--repo', $repository, '--ref', 'main')
    if ($mode) { $dispatch += @('-f', "mode=$mode") }
    $output = (Invoke-Checked gh $dispatch) -join "`n"
    $runPattern = [regex]::Escape("$repoUrl/actions/runs/") + '(\d+)'
    if ($output -match $runPattern) {
        return [pscustomobject]@{ databaseId = $Matches[1]; url = $Matches[0] }
    }
    $run = Find-Run $workflow 'workflow_dispatch' $previous
    if (!$run) { throw "GitHub accepted $workflow $mode but the run is not visible yet." }
    return $run
}

function Wait-Workflow([string]$key, $run) {
    $result[$key] = [ordered]@{ url = $run.url; conclusion = 'pending' }
    Save-Result
    Write-Host ("{0}: {1}" -f $key.ToUpperInvariant(), $run.url)
    for ($attempt = 0; $attempt -lt 180; $attempt++) {
        $state = Get-Api "repos/$repository/actions/runs/$($run.databaseId)"
        if ($state.head_sha -ne $result.commit) { throw 'Workflow is running the wrong commit.' }
        if ($state.status -eq 'completed') {
            $result[$key].conclusion = $state.conclusion
            Save-Result
            Write-Host ("{0}: {1}" -f $key.ToUpperInvariant(), $state.conclusion)
            return $state.conclusion
        }
        Start-Sleep -Seconds 10
    }
    throw "Timed out waiting for $($run.url). GitHub may still be running it."
}

function Push-Preview([string]$checkout, [string]$emptyHooks) {
    $ErrorActionPreference = 'Continue'
    $push = @('-C', $checkout, '-c', "core.hooksPath=$emptyHooks",
        '-c', 'credential.https://github.com.helper=', '-c', 'credential.https://github.com.helper=!gh auth git-credential',
        '-c', 'push.followTags=false', 'push', $origin, 'HEAD:refs/heads/main')
    $output = (& git @push 2>&1) -join "`n"
    if ($LASTEXITCODE -eq 0) { Write-Host $output; return }
    if ($output -notmatch '(?i)without .{0,12}workflow.{0,12} scope') { throw $output }

    Write-Host 'GitHub requires the workflow scope for the first push. Complete the authorization in your browser.'
    Invoke-Checked gh @('auth', 'refresh', '--hostname', 'github.com', '--scopes', 'workflow')
    if ((Get-Api 'user').login -ne $owner) { throw 'The refreshed GitHub session belongs to a different account.' }
    Invoke-Checked git $push
}

function Confirm-PublicDemo($expected, [string]$browserTest = '') {
    for ($attempt = 0; $attempt -lt 24; $attempt++) {
        try {
            $page = Invoke-WebRequest -Uri $web -UseBasicParsing -TimeoutSec 15
            $response = Invoke-WebRequest -Uri "${web}news.json" -UseBasicParsing -TimeoutSec 15
            $snapshot = $response.Content | ConvertFrom-Json
            $actualArticles = @($snapshot.articles | ForEach-Object { $_.id })
            $expectedArticles = @($expected.articles | ForEach-Object { $_.id })
            $actualEvents = @($snapshot.events | ForEach-Object { $_.id })
            $expectedEvents = @($expected.events | ForEach-Object { $_.id })
            $asset = Invoke-WebRequest -Uri "${web}assets/app.mjs" -UseBasicParsing -TimeoutSec 15
            if ($page.StatusCode -eq 200 -and $page.Content -match '<title>Casares News' -and
                $asset.StatusCode -eq 200 -and $asset.Content.Length -gt 0 -and
                $response.StatusCode -eq 200 -and $snapshot.version -eq 1 -and !$snapshot.lastAttempt -and
                $snapshot.seedDate -eq $expected.seedDate -and
                ($actualArticles -join ',') -ceq ($expectedArticles -join ',') -and
                ($actualEvents -join ',') -ceq ($expectedEvents -join ',') -and
                $snapshot.reportUrl -eq "$repoUrl/issues/new") {
                if ($browserTest) {
                    $publicSource = Join-Path $job 'public-source.zip'
                    Invoke-WebRequest -Uri "${web}source.zip" -UseBasicParsing -TimeoutSec 20 -OutFile $publicSource
                    $null = Test-ReleaseArchive $publicSource
                    $archive = [IO.Compression.ZipFile]::OpenRead($publicSource)
                    try {
                        $entry = $archive.GetEntry('tests/browser.mjs')
                        if (!$entry) { throw 'Published source archive is missing the browser tests.' }
                        $reader = [IO.StreamReader]::new($entry.Open())
                        try {
                            if ($reader.ReadToEnd() -cne [IO.File]::ReadAllText($browserTest)) {
                                throw 'Pages is still serving an earlier source archive.'
                            }
                        } finally {
                            $reader.Dispose()
                        }
                    } finally {
                        $archive.Dispose()
                    }
                }
                return
            }
        } catch {
            Write-Verbose $_.Exception.Message
        }
        Start-Sleep -Seconds 5
    }
    throw "Pages did not serve the expected fallback edition at $web."
}

$null = New-Item -ItemType Directory -Path $job
Push-Location -LiteralPath $project
try {
    $null = Get-Command python
    Invoke-Checked python @('-c', 'import sys; sys.exit(sys.version_info < (3, 12))')
    if (!$ContinueRelease -or $AuditOnly) {
        $package = New-PreviewPackage $project
        if ($AuditOnly) { Write-Host "Local DEMO assets: $($package.path)"; return }
    }

    $null = Get-Command git, gh
    if (($env:GH_HOST -and $env:GH_HOST -ne 'github.com') -or
        $env:GIT_DIR -or $env:GIT_WORK_TREE -or $env:GIT_INDEX_FILE) {
        throw 'Run this from a normal PowerShell session without Git host or checkout overrides.'
    }
    $user = Get-Api 'user'
    if ($user.login -ne $owner -or !$user.id) { throw "Authenticate GitHub CLI as $owner before publishing." }
    $checkout = Join-Path $job 'checkout'
    $browserTest = ''
    if ($ContinueRelease) {
        $releaseBase = '3b9a6673f91d60a537471207bf8211dd40a0f36b'
        $result.originalCommit = '585f24e0d974704d57f7070ba3fa2c7cc7065c0e'
        $remote = Get-Api "repos/$repository"
        Assert-TargetRepository $remote
        if ($remote.default_branch -ne 'main') { throw 'The published repository must have main as its default branch.' }
        Invoke-Checked git @('clone', '--single-branch', '--branch', 'main', '--no-tags', '-c', 'core.autocrlf=false', $origin, $checkout)
        $result.previousCommit = Invoke-Checked git @('-C', $checkout, 'rev-parse', 'HEAD')
        Invoke-Checked git @('-C', $checkout, 'merge-base', '--is-ancestor', $releaseBase, 'HEAD')
        Invoke-Checked git @('-C', $checkout, 'merge-base', '--is-ancestor', $result.originalCommit, 'HEAD')
        $result.historyAudit = 'ancestry-verified'
        $result.commit = $result.previousCommit
        if (Stage-Continuation $checkout $releaseBase @('tests/browser.mjs')) {
            New-PreviewCommit $checkout 'Disambiguate Playwright selectors' -LocalOnly
            $result.browserCommit = $result.commit
        }
        $reorganized = @('.gitignore', 'CHANGELOG.md', 'README.md', 'docs/CONTRIBUTING.md',
            'docs/FINAL-RELEASE-REPORT.md', 'docs/SOURCE-REGISTRY.md', 'docs/START_HERE.md',
            'scripts/Abrir Casares News.cmd', 'scripts/launch.py', 'scripts/package_release.py',
            'scripts/Publish-Preview.ps1', 'scripts/Continue-Preview.ps1')
        $removed = @('Abrir Casares News.cmd', 'launch.py', 'CONTRIBUTING.md', 'FINAL-RELEASE-REPORT.md',
            'SOURCE-REGISTRY.md', 'START_HERE.md', 'LINKEDIN.md', 'docs/LINKEDIN.md',
            'docs/PRODUCT-READINESS.md', 'docs/REVIVAL-REPORT.md')
        if (Stage-Continuation $checkout $releaseBase $reorganized $removed) {
            New-PreviewCommit $checkout 'Simplify the repository and public packages' -LocalOnly
        }
        $existingTag = Get-Api "repos/$repository/git/ref/tags/$tag" -AllowNotFound
        if ($existingTag -and ($existingTag.object.type -ne 'commit' -or $existingTag.object.sha -ne $result.commit)) {
            throw 'The release tag is already published on a different tree.'
        }
        $package = New-PreviewPackage $checkout
        $tracked = Invoke-Checked git @('-C', $checkout, 'ls-files')
        if (Compare-Object -CaseSensitive $package.files $tracked) {
            throw 'The tracked paths differ from the audited source package.'
        }
        $browserTest = Join-Path $checkout 'tests/browser.mjs'
        if ($result.commit -ne $result.previousCommit) {
            Push-Preview $checkout (Join-Path $job 'no-hooks')
        }
    } else {
        $original = Get-Api 'repos/Pastorsin/casares-news'
        if ($original.private -or $original.full_name -ne 'Pastorsin/casares-news') {
            throw 'The original frontend history must come from its public upstream.'
        }
        Invoke-Checked git @('clone', '--no-checkout', '--single-branch', '--no-tags', '--origin', 'upstream', $upstream, $checkout)
        $result.originalCommit = Invoke-Checked git @('-C', $checkout, 'rev-parse', 'HEAD')
        Test-History $checkout
        $result.historyAudit = 'passed'
        Expand-Archive -LiteralPath $package.sourceZip -DestinationPath $checkout
        Invoke-Checked git @('-C', $checkout, 'read-tree', '--empty')
        Invoke-Checked git @('-C', $checkout, '-c', 'core.autocrlf=false', 'add', '--all')
        $staged = Invoke-Checked git @('-C', $checkout, 'ls-files')
        if (Compare-Object -CaseSensitive $package.files $staged) { throw 'Staged paths differ from the audited archive.' }
        $tree = Invoke-Checked git @('-C', $checkout, 'write-tree')
        $remote = Get-Api "repos/$repository" -AllowNotFound
        if (!$remote) {
            Invoke-Checked gh @('repo', 'create', $repository, '--public',
                '--description', 'Independent local news, culture and community information for Carlos Casares, Argentina.')
            $remote = Get-Api "repos/$repository"
        }
        Assert-TargetRepository $remote
        $heads = Invoke-Checked git @('ls-remote', '--heads', $origin)
        if ($heads) {
            if ($remote.default_branch -ne 'main' -or !($heads -match "`trefs/heads/main$")) {
                throw 'An existing repository has a different default branch. Its history was left untouched.'
            }
            Invoke-Checked git @('-C', $checkout, 'fetch', '--no-tags', $origin, 'refs/heads/main')
            $remoteTree = Invoke-Checked git @('-C', $checkout, 'rev-parse', 'FETCH_HEAD^{tree}')
            if ($remoteTree -ne $tree) { throw 'The existing main branch contains different files. Use Continue-Preview.ps1 for the browser fix.' }
            Invoke-Checked git @('-C', $checkout, 'merge-base', '--is-ancestor', $result.originalCommit, 'FETCH_HEAD')
            $result.commit = Invoke-Checked git @('-C', $checkout, 'rev-parse', 'FETCH_HEAD')
        } else {
            New-PreviewCommit $checkout 'Release Casares News 0.9.0-preview.1'
        }
        Invoke-Checked gh @('repo', 'edit', $repository, '--default-branch', 'main', '--enable-issues')
    }
    Save-Result

    $pages = Get-Api "repos/$repository/pages" -AllowNotFound
    if (!$pages) {
        $null = Invoke-Checked gh @('api', '--hostname', 'github.com', '--method', 'POST', "repos/$repository/pages", '-f', 'build_type=workflow')
    } elseif ($pages.cname) {
        throw 'This repository already has a custom Pages domain. Review its configuration.'
    } elseif ($pages.build_type -ne 'workflow') {
        $null = Invoke-Checked gh @('api', '--hostname', 'github.com', '--method', 'PUT', "repos/$repository/pages", '-f', 'build_type=workflow')
    }
    $pages = Get-Api "repos/$repository/pages"
    if ($pages.build_type -ne 'workflow' -or $pages.html_url.TrimEnd('/') -ine $web.TrimEnd('/')) {
        throw 'GitHub did not confirm the expected Pages workflow settings.'
    }
    $ciRun = Find-Run 'ci.yml' 'push'
    if (!$ciRun) { $ciRun = Start-Workflow 'ci.yml' }
    $result.ci = [ordered]@{ url = $ciRun.url; conclusion = 'pending' }
    Save-Result
    if ($ContinueRelease) {
        $previousCheck = Get-Api "repos/$repository/actions/runs/47255923426" -AllowNotFound
        if ($previousCheck.head_sha -eq $releaseBase -and $previousCheck.conclusion -eq 'success') {
            $result.check = [ordered]@{ url = $previousCheck.html_url; conclusion = 'success'; previous = $true }
            Save-Result
        }
    } else {
        $checkRun = Start-Workflow 'pages.yml' 'check'
        $check = Wait-Workflow 'check' $checkRun
    }
    $ci = Wait-Workflow 'ci' $ciRun
    if ($ci -ne 'success') { throw "CI did not pass. Review $($ciRun.url) before deploying." }
    $mainRef = Get-Api "repos/$repository/git/ref/heads/main"
    if ($mainRef.object.sha -ne $result.commit) { throw 'Main changed after CI started. Rerun to verify the current commit.' }
    $demo = Wait-Workflow 'demo' (Start-Workflow 'pages.yml' 'demo')
    if ($demo -ne 'success') { throw 'GitHub Pages DEMO workflow did not pass.' }
    Confirm-PublicDemo $package.fallback $browserTest
    $result.website = $web
    Save-Result
    Invoke-Checked gh @('repo', 'edit', $repository, '--homepage', $web,
        '--add-topic', 'carlos-casares,local-news,civic-tech,rdf,github-pages,python')
    $repo = Get-Api "repos/$repository"
    if ($repo.homepage -ne $web) { throw 'GitHub did not save the About website.' }

    $ref = Get-Api "repos/$repository/git/ref/tags/$tag" -AllowNotFound
    $published = Get-Api "repos/$repository/releases/tags/$tag" -AllowNotFound
    if (($ref -and ($ref.object.type -ne 'commit' -or $ref.object.sha -ne $result.commit)) -or
        ($published -and (!$ref -or !$published.prerelease))) {
        throw 'The release tag already exists for a different commit or release type.'
    }
    if (!$published) {
        Invoke-Checked gh @('release', 'create', $tag, $package.demoZip, $package.sourceZip, '--repo', $repository,
            '--target', $result.commit, '--prerelease', '--title', 'Casares News 0.9.0-preview.1',
            '--notes', "Dated demonstration edition. Live publisher ingestion is disabled. Demo: $web")
        $published = Get-Api "repos/$repository/releases/tags/$tag"
    }
    $missing = @(@($package.demoZip, $package.sourceZip) | Where-Object {
        (Split-Path $_ -Leaf) -notin $published.assets.name
    })
    if ($missing.Count -gt 0) {
        Invoke-Checked gh (@('release', 'upload', $tag, '--repo', $repository) + $missing)
        $published = Get-Api "repos/$repository/releases/tags/$tag"
    }
    $uploaded = @($published.assets | Where-Object { $_.state -eq 'uploaded' -and $_.size -gt 0 })
    if ((Split-Path $package.demoZip -Leaf) -notin $uploaded.name -or
        (Split-Path $package.sourceZip -Leaf) -notin $uploaded.name) {
        throw 'The published release is missing one or both ZIP packages.'
    }
    $result.release = $published.html_url
    Write-Host "Repository: $repoUrl`nWebsite: $web`nPrerelease: $($result.release)"
    if (!$ContinueRelease -and $check -ne 'success') { Write-Warning "CHECK finished with $check. No source was activated." }
} catch {
    $result.error = ($_.Exception.Message -split '\r?\n')[0]
    throw
} finally {
    Pop-Location
    Save-Result
    Write-Host "Results: $(Join-Path $job 'result.json')"
}

