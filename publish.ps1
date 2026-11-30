# Vytvori repozitar na GitHube a nahra don tento priecinok.
# Potrebuje: git a GitHub CLI (https://cli.github.com), jednorazovo prihlasenie:  gh auth login
param([string]$Name = "gpu-undervolt", [switch]$Public)
git init -b main
git add .
git commit -m "GPU Undervolt v0.4"
$vis = if ($Public) { "--public" } else { "--private" }
gh repo create $Name $vis --source . --remote origin --push
Write-Host "Hotovo. Build .exe: zalozka Actions v repozitari."
