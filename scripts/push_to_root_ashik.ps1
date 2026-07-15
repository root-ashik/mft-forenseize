# Push MFT-Pro to https://github.com/root-ashik/MFT-PRO-V2-ASHIK-
# Prerequisite: gh auth login (sign in as root-ashik account)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

$RemoteUrl = "https://github.com/root-ashik/MFT-PRO-V2-ASHIK-.git"
$RepoName = "MFT-PRO-V2-ASHIK-"

Write-Host "Checking GitHub authentication..."
gh auth status

$login = (gh api user -q .login)
Write-Host "Authenticated as: $login"

git remote remove origin 2>$null
git remote add origin $RemoteUrl
git remote -v

Write-Host "Ensuring repository exists..."
gh repo view "root-ashik/$RepoName" 2>$null
if ($LASTEXITCODE -ne 0) {
    gh repo create $RepoName --private --source . --remote origin --push
} else {
    git push -u origin main
}

Write-Host ""
Write-Host "Done: https://github.com/root-ashik/$RepoName"
