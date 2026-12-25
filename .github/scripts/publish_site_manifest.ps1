<#
.SYNOPSIS
把 F HamLog 最新版本的更新清单（f_hamlog_check_update.txt）推送到站点仓库。

.DESCRIPTION
客户端 src/f_hamlog/check_update.py 从
  https://mubi-baihua.pages.dev/f_hamlog_check_update.txt
读取最新版本，格式一行两段（空白分隔）：
  <版本号> <安装包直链>

本脚本通过 GitHub Contents API 在站点仓库里新建 / 覆盖该文件（一次提交），
不改站点其它文件；站点仓库接入了 Cloudflare Pages，检测到提交后自动重建，
通常 1 分钟内生效。

需要环境变量（workflow 里注入）：
  SITE_TOKEN        fine-grained PAT，仅授权 Mubi-Baihua/mubi-baihua.github.io
                    的 Contents: Read and write（仓库 Secret:SITE_PUSH_TOKEN）
  SITE_REPO         默认 Mubi-Baihua/mubi-baihua.github.io
  SITE_BRANCH       默认 main
  SITE_UPDATE_FILE  默认 f_hamlog_check_update.txt

与 Mutton_Supply_Chain_MS 的 release.yml「更新 FHLwebsite 的自动更新清单」同一套做法：
  · 没配 SITE_TOKEN / 推送失败只告警、不把 Release 流程标红，并把可手工写入的内容打进摘要；
  · 内容与远端完全一致时跳过提交（不制造空提交）。
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)][string]$Version,
  [Parameter(Mandatory = $true)][string]$Url,
  [string]$Token = '',
  [string]$Repo = '',
  [string]$Branch = '',
  [string]$UpdateFile = '',
  [string]$ApiBase = 'https://api.github.com'
)

$ErrorActionPreference = 'Stop'
$utf8NoBom = New-Object System.Text.UTF8Encoding $false

if ([string]::IsNullOrWhiteSpace($Token)) { $Token = [string]$env:SITE_TOKEN }
if ([string]::IsNullOrWhiteSpace($Repo)) { $Repo = [string]$env:SITE_REPO }
if ([string]::IsNullOrWhiteSpace($Branch)) { $Branch = [string]$env:SITE_BRANCH }
if ([string]::IsNullOrWhiteSpace($UpdateFile)) { $UpdateFile = [string]$env:SITE_UPDATE_FILE }
if ([string]::IsNullOrWhiteSpace($Repo)) { $Repo = 'Mubi-Baihua/mubi-baihua.github.io' }
if ([string]::IsNullOrWhiteSpace($Branch)) { $Branch = 'main' }
if ([string]::IsNullOrWhiteSpace($UpdateFile)) { $UpdateFile = 'f_hamlog_check_update.txt' }
$ApiBase = $ApiBase.TrimEnd('/')

$Version = $Version.Trim()
$Url = $Url.Trim()
if ($Version -notmatch '^\d+\.\d+(\.\d+)*$') { throw "版本号不合法：$Version（应形如 2.10.0）" }
if ($Url -notmatch '^https://') { throw "下载地址不合法：$Url" }

# 清单只认一行两段：版本号 + 安装包直链（第三段 sha256 可选，这里不写）
$content = "$Version $Url"
$contentWithNl = "$content`n"

function Write-Summary([string[]]$Lines) {
  if (-not [string]::IsNullOrWhiteSpace($env:GITHUB_STEP_SUMMARY)) {
    [System.IO.File]::AppendAllLines($env:GITHUB_STEP_SUMMARY, [string[]]$Lines, $utf8NoBom)
  }
  foreach ($ln in $Lines) { Write-Host $ln }
}

function Get-ErrorCode($ErrorRecord) {
  try {
    if ($ErrorRecord.Exception.Response) { return [int]$ErrorRecord.Exception.Response.StatusCode }
  } catch { }
  return 0
}

if ([string]::IsNullOrWhiteSpace($Token)) {
  Write-Host '::warning::没有配置 Secret SITE_PUSH_TOKEN，跳过站点更新清单；内容已写进摘要，可手工提交'
  Write-Summary @(
    '### ⚠️ 站点更新清单未写入（缺 Secret SITE_PUSH_TOKEN）',
    '',
    "把那行内容手工写进 ``$UpdateFile``（$Repo 仓库）：",
    '',
    '```',
    $content,
    '```'
  )
  exit 0
}

$headers = @{
  Authorization          = "Bearer $Token"
  Accept                 = 'application/vnd.github+json'
  'X-GitHub-Api-Version' = '2022-11-28'
  'User-Agent'           = 'f-hamlog-release-workflow'
}
$api = "$ApiBase/repos/$Repo/contents/$([Uri]::EscapeDataString($UpdateFile))"

$existingSha = $null
$unchanged = $false
$commitUrl = $null
$failed = $null

# Release 已经发出去了，这一步失败不该把整次运行标红：只告警 + 把内容打进摘要，手工补也可
try {
  # 先取现有文件拿 sha（更新已有文件必须带 sha，否则 422）
  try {
    $cur = Invoke-RestMethod -Uri "${api}?ref=$([Uri]::EscapeDataString($Branch))" -Headers $headers -Method Get
    $existingSha = [string]$cur.sha
    Write-Host "远端已有同名文件（blob $existingSha），将覆盖更新"
    if ($cur.content) {
      $b64 = ([string]$cur.content) -replace '\s', ''
      $existingText = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64))
      if ($existingText.TrimEnd() -eq $content) {
        $unchanged = $true
        Write-Host '远端内容与本次完全一致，跳过提交'
      }
    }
  } catch {
    $code = Get-ErrorCode $_
    if ($code -ne 404) { throw "读取清单失败（HTTP $code）：$($_.Exception.Message)" }
    Write-Host '远端还没有这个文件，将新建'
  }

  if (-not $unchanged) {
    $body = [ordered]@{
      message = "chore: F HamLog 更新清单 → $Version"
      content = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($contentWithNl))
      branch  = $Branch
    }
    if ($existingSha) { $body.sha = $existingSha }

    $res = Invoke-RestMethod -Uri $api -Headers $headers -Method Put `
             -ContentType 'application/json; charset=utf-8' `
             -Body ([Text.Encoding]::UTF8.GetBytes(($body | ConvertTo-Json -Compress)))
    $commitUrl = [string]$res.commit.html_url
    Write-Host "已提交：$commitUrl"
  }
} catch {
  $failed = $_.Exception.Message
  Write-Host "::warning::写站点更新清单失败：$failed"
}

if ($failed) {
  Write-Summary @(
    '### ⚠️ Release 已发布，但站点更新清单没写进去',
    '',
    "失败原因：$failed",
    '',
    "先查 Secret ``SITE_PUSH_TOKEN`` 是否对 ``$Repo`` 有 Contents: Read and write；",
    "也可以把这行手工写进 ``$Repo`` 的 ``$UpdateFile``：",
    '',
    '```',
    $content,
    '```'
  )
  exit 0
}

$summary = New-Object System.Collections.Generic.List[string]
if ($unchanged) {
  $summary.Add('### ✅ 站点更新清单已是最新（内容未变化，未产生新提交）')
} else {
  $summary.Add('### ✅ 站点更新清单已更新')
}
$summary.Add('')
$summary.Add("- 仓库：``$Repo`` / ``$UpdateFile``")
$summary.Add("- 内容：``$content``")
if ($commitUrl) { $summary.Add("- 提交：$commitUrl") }
$summary.Add('- 客户端读取地址：https://mubi-baihua.pages.dev/f_hamlog_check_update.txt')
$summary.Add('- Cloudflare Pages 会在这次提交后重新构建，通常 1 分钟内生效')
Write-Summary $summary.ToArray()
exit 0
