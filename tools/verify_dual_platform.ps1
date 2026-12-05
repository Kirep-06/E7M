<#
.SYNOPSIS
Push an approved E7M master commit and verify both build targets without a tag.
.EXAMPLE
.\tools\verify_dual_platform.ps1 -ExpectedCommit cbc3a9d
.EXAMPLE
.\tools\verify_dual_platform.ps1 -RunId 47317768003
.OUTPUTS
A JSON summary on the success stream. Progress goes to the information stream.
Exit code 1 indicates that a required job or downloadable artifact is missing or failed.
#>
#Requires -Version 5.1
[CmdletBinding(DefaultParameterSetName = 'Dispatch')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Dispatch')]
    [ValidatePattern('^[0-9a-fA-F]{7,40}$')]
    [string]$ExpectedCommit,

    [Parameter(Mandatory, ParameterSetName = 'Resume')]
    [ValidatePattern('^[1-9][0-9]*$')]
    [string]$RunId,

    [ValidateRange(1, 360)]
    [int]$TimeoutMinutes = 90,

    [ValidateRange(15, 120)]
    [int]$PollSeconds = 30,

    [Parameter(ParameterSetName = 'Dispatch')]
    [switch]$NoWait
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = Split-Path -Parent $PSScriptRoot

function Invoke-RepositoryGit {
    $output = & git -C $root @args
    if ($LASTEXITCODE -ne 0) { throw "Git failed: $($args[0]) (exit $LASTEXITCODE)." }
    $output
}

function Get-GitHubJson([string]$Endpoint) {
    for ($attempt = 0; $attempt -le 3; $attempt++) {
        if ($attempt -gt 0) { Start-Sleep -Seconds (2 * $attempt) }
        $output = & gh api --hostname github.com $Endpoint
        if ($LASTEXITCODE -eq 0) { break }
    }
    if ($LASTEXITCODE -ne 0) { throw "GitHub query failed: $Endpoint (exit $LASTEXITCODE)." }
    $output | ConvertFrom-Json
}

$pushUrls = @(Invoke-RepositoryGit remote get-url --push --all origin)
if ($pushUrls.Count -ne 1 -or
    $pushUrls[0] -notmatch '^(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)(?<repo>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$') {
    throw 'origin must have exactly one GitHub.com push URL.'
}
$repo = $Matches.repo
$runBase = "https://github.com/$repo/actions/runs"

if ($PSCmdlet.ParameterSetName -eq 'Dispatch') {
    $approved = Invoke-RepositoryGit rev-parse --verify "$ExpectedCommit^{commit}"
    $master = Invoke-RepositoryGit rev-parse --verify refs/heads/master
    if ($master -ne $approved) { throw "Local master is $master, expected $approved." }
    $workflow = Get-GitHubJson "repos/$repo/actions/workflows/install.yml"
    if ($workflow.state -ne 'active') { throw 'The install.yml workflow must be active.' }

    # Pin the source to the approved SHA even if the local branch moves.
    Invoke-RepositoryGit -c push.followTags=false push --recurse-submodules=no origin "${approved}:refs/heads/master" | Out-Host
    $remoteRef = Invoke-RepositoryGit ls-remote --exit-code $pushUrls[0] refs/heads/master
    if (($remoteRef -split '\s+')[0] -ne $approved) { throw 'Remote master changed before dispatch.' }

    $dispatch = (& gh workflow run install.yml --repo "github.com/$repo" --ref master -f build_android=true) -join ' '
    $dispatchExit = $LASTEXITCODE
    $runLink = [regex]::Match($dispatch, [regex]::Escape($runBase) + '/([1-9][0-9]*)', 'IgnoreCase')
    if ($dispatchExit -ne 0 -or -not $runLink.Success) {
        throw "Dispatch returned no usable run ID for $approved. Check $runBase for this commit and resume with -RunId before retrying dispatch."
    }
    $RunId = $runLink.Groups[1].Value
}

Write-Host "Run: $runBase/$RunId (resume with -RunId $RunId)"
if ($NoWait) {
    [ordered]@{
        commit = $approved
        runId = $RunId
        url = "$runBase/$RunId"
        status = 'dispatched'
    } | ConvertTo-Json -Compress
    exit 0
}
$endpoint = "repos/$repo/actions/runs/$RunId"
$deadline = [DateTime]::UtcNow.AddMinutes($TimeoutMinutes)
$lastStatus = ''
$queryErrors = 0

while ([DateTime]::UtcNow -lt $deadline) {
    try {
        $run = Get-GitHubJson $endpoint
        $queryErrors = 0
    } catch {
        if (++$queryErrors -ge 6) { throw }
        Start-Sleep -Seconds $PollSeconds
        continue
    }

    if (($run.path -split '@', 2)[0] -ne '.github/workflows/install.yml' -or
        $run.event -ne 'workflow_dispatch' -or $run.head_branch -ne 'master') {
        throw "Run $RunId is not a manual install.yml run on master."
    }
    if ($PSCmdlet.ParameterSetName -eq 'Dispatch' -and $run.head_sha -ne $approved) {
        throw "Run $RunId built $($run.head_sha), expected $approved."
    }
    if ($run.status -eq 'completed') { break }
    if ($run.status -ne $lastStatus) {
        Write-Host "Status: $($run.status)"
        $lastStatus = $run.status
    }
    Start-Sleep -Seconds $PollSeconds
}
if ($run.status -ne 'completed') { throw "Timed out waiting for run $RunId. Resume with -RunId $RunId." }

$jobs = (Get-GitHubJson "$endpoint/jobs?per_page=100").jobs
$artifacts = (Get-GitHubJson "$endpoint/artifacts?per_page=100").artifacts
$expectedJobs = @('Package and test standalone Windows x64', 'Build Android APK / apk')
$expectedArtifacts = @('E7M-win-x86_64', 'E7M-resource-update', 'E7M-Android-debug', 'E7M-Android-release')
$successfulJobs = @($jobs | Where-Object { $_.conclusion -eq 'success' } | ForEach-Object name)
$downloads = @($artifacts | Where-Object { -not $_.expired } | Sort-Object name | ForEach-Object {
    [ordered]@{ name = $_.name; url = "$runBase/$RunId/artifacts/$($_.id)"; expiresAt = $_.expires_at }
})
$missingJobs = @($expectedJobs | Where-Object { $_ -notin $successfulJobs })
$missingArtifacts = @($expectedArtifacts | Where-Object { $_ -notin $downloads.name })

[ordered]@{
    commit = $run.head_sha
    runId = $RunId
    url = "$runBase/$RunId"
    conclusion = $run.conclusion
    jobs = @($jobs | Select-Object name, conclusion, html_url)
    artifacts = $downloads
    requiredJobsWithoutSuccess = $missingJobs
    unavailableArtifacts = $missingArtifacts
} | ConvertTo-Json -Depth 5 -Compress

if ($run.conclusion -ne 'success' -or $missingJobs.Count -or $missingArtifacts.Count) {
    exit 1
}
