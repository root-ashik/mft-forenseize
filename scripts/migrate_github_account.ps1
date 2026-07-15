# Move MFT-Pro from ashikforenseize-lgtm to a new GitHub account.
# Prerequisite: authenticate GitHub CLI as ashikpayyappilli001@gmail.com
#
# Option A (browser):
#   gh auth login --hostname github.com --git-protocol https --web --scopes "repo,delete_repo"
#
# Option B (token): create a classic PAT with repo scope, then:
#   $env:GH_TOKEN = "ghp_..."
#   gh auth login --with-token <<< $env:GH_TOKEN

param(
    [string]$NewRepoName = "MFT-PRO-v2",
    [ValidateSet("private", "public")]
    [string]$Visibility = "private"
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

$OldRepo = "ashikforenseize-lgtm/MFT-PRO-v2"

Write-Host "Checking GitHub authentication..."
gh auth status
$login = (gh api user -q .login)
Write-Host "Authenticated as: $login"

Write-Host "Creating repository $NewRepoName ($Visibility) under $login ..."
gh repo create $NewRepoName --$Visibility --source . --remote new-origin --push

Write-Host "Switching origin to new repository..."
git remote remove origin
git remote rename new-origin origin
git remote -v

Write-Host ""
Write-Host "Done. Project uploaded to: https://github.com/$login/$NewRepoName"
Write-Host "Cases/evidence were NOT included (.gitignore excludes cases/, database/*.db, logs/)."
Write-Host ""
Write-Host "To DELETE the old repository ($OldRepo):"
Write-Host "  1. gh auth logout"
Write-Host "  2. gh auth login   (sign in as ashikforenseize@gmail.com)"
Write-Host "  3. gh repo delete $OldRepo --yes"
Write-Host ""
Write-Host "Or delete manually: https://github.com/$OldRepo/settings"
