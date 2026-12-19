# RegWiki Windows 运维公共函数库（由 ops/*.ps1 统一 dot-source 引用，避免重复维护）

function Initialize-Utf8Console {
    try {
        [Console]::InputEncoding  = New-Object System.Text.UTF8Encoding($false)
        [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
        $script:OutputEncoding    = New-Object System.Text.UTF8Encoding($false)
        $global:OutputEncoding    = New-Object System.Text.UTF8Encoding($false)
    } catch {}
}

function Test-UseChineseConsole {
    $override = ([string]$env:REGWIKI_CLI_LANG).Trim().ToLowerInvariant()
    if ($override -eq "en") { return $false }
    if ($override -eq "zh") { return $true }
    try {
        $ui = [System.Globalization.CultureInfo]::CurrentUICulture.Name
        $inst = [System.Globalization.CultureInfo]::InstalledUICulture.Name
        $cp = [System.Text.Encoding]::Default.CodePage
        if ($ui -like "zh*" -or $inst -like "zh*" -or $cp -in @(936, 950, 54936)) {
            return $true
        }
    } catch {}
    return $false
}

$script:IsZhConsole = Test-UseChineseConsole

function T {
    param(
        [string]$Zh,
        [string]$En
    )
    if ($script:IsZhConsole) { return $Zh }
    return $En
}

function Read-BackendEnv {
    param([string]$EnvPath)
    $map = @{}
    if ([string]::IsNullOrWhiteSpace($EnvPath) -or -not (Test-Path -LiteralPath $EnvPath)) {
        return $map
    }
    foreach ($line in Get-Content -LiteralPath $EnvPath -Encoding UTF8 -ErrorAction SilentlyContinue) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
        $eqIdx = $trimmed.IndexOf("=")
        if ($eqIdx -le 0) { continue }
        $k = $trimmed.Substring(0, $eqIdx).Trim()
        $v = $trimmed.Substring($eqIdx + 1).Trim()
        if ($v.Length -ge 2 -and (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'")))) {
            $v = $v.Substring(1, $v.Length - 2)
        }
        $map[$k] = $v
    }
    return $map
}

function Read-BackendEnvValue {
    param(
        [string]$EnvPath,
        [string]$KeyName
    )
    $map = Read-BackendEnv -EnvPath $EnvPath
    if ($map.ContainsKey($KeyName)) { return [string]$map[$KeyName] }
    return ""
}

function Upsert-BackendEnvKeys {
    param(
        [string]$EnvPath,
        [hashtable]$Updates
    )
    if (-not $Updates -or $Updates.Count -eq 0) { return }
    $lines = @()
    if (Test-Path -LiteralPath $EnvPath) {
        $lines = @(Get-Content -LiteralPath $EnvPath -Encoding UTF8 -ErrorAction SilentlyContinue)
    }
    $remaining = @{}
    foreach ($k in $Updates.Keys) { $remaining[$k] = [string]$Updates[$k] }

    $newLines = New-Object System.Collections.Generic.List[string]
    foreach ($ln in $lines) {
        $trimmed = $ln.Trim()
        $matchedKey = $null
        if ($trimmed -and -not $trimmed.StartsWith("#")) {
            $eqIdx = $trimmed.IndexOf("=")
            if ($eqIdx -gt 0) {
                $k = $trimmed.Substring(0, $eqIdx).Trim()
                if ($remaining.ContainsKey($k)) {
                    $matchedKey = $k
                }
            }
        }
        if ($matchedKey) {
            $newLines.Add("$matchedKey=$($remaining[$matchedKey])")
            $remaining.Remove($matchedKey) | Out-Null
        } else {
            $newLines.Add($ln)
        }
    }
    if ($remaining.Count -gt 0) {
        if ($newLines.Count -gt 0 -and -not [string]::IsNullOrWhiteSpace($newLines[$newLines.Count - 1])) {
            $newLines.Add("")
        }
        foreach ($k in ($remaining.Keys | Sort-Object)) {
            $newLines.Add("$k=$($remaining[$k])")
        }
    }
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllLines($EnvPath, $newLines, $utf8NoBom)
}

function Get-ConfigValue {
    param(
        [hashtable]$EnvMap,
        [string]$Name,
        [string]$Default = ""
    )
    $osVal = [Environment]::GetEnvironmentVariable($Name)
    if (-not [string]::IsNullOrWhiteSpace($osVal)) { return $osVal.Trim() }
    if ($EnvMap -and $EnvMap.ContainsKey($Name) -and -not [string]::IsNullOrWhiteSpace($EnvMap[$Name])) {
        return ([string]$EnvMap[$Name]).Trim()
    }
    return $Default
}

function Read-BackendPort {
    param(
        [string]$EnvPath,
        [int]$DefaultPort = 18801
    )
    $envMap = Read-BackendEnv -EnvPath $EnvPath
    $raw = if ($envMap.ContainsKey("BACKEND_PORT") -and -not [string]::IsNullOrWhiteSpace($envMap["BACKEND_PORT"])) {
        ([string]$envMap["BACKEND_PORT"]).Trim()
    } else {
        Get-ConfigValue -EnvMap $envMap -Name "BACKEND_PORT" -Default ([string]$DefaultPort)
    }
    $p = 0
    if ([int]::TryParse($raw, [ref]$p) -and $p -gt 0 -and $p -le 65535) {
        return $p
    }
    return $DefaultPort
}

function Read-BackendBindHost {
    param(
        [string]$EnvPath,
        [string]$DefaultHost = "0.0.0.0"
    )
    $envMap = Read-BackendEnv -EnvPath $EnvPath
    if ($envMap.ContainsKey("BIND_HOST") -and -not [string]::IsNullOrWhiteSpace($envMap["BIND_HOST"])) {
        return ([string]$envMap["BIND_HOST"]).Trim()
    }
    return $DefaultHost
}

function Resolve-ProbeHost {
    param([string]$BindHost)
    $h = ([string]$BindHost).Trim()
    if ([string]::IsNullOrWhiteSpace($h) -or ($h -in @("0.0.0.0", "::", "*"))) {
        return "127.0.0.1"
    }
    return $h
}

function Read-BackendSslConfig {
    param(
        [string]$EnvPath,
        [string]$BackendDir
    )
    $envMap = Read-BackendEnv -EnvPath $EnvPath
    $rawCert = Get-ConfigValue -EnvMap $envMap -Name "SSL_CERTFILE" -Default ""
    $rawKey  = Get-ConfigValue -EnvMap $envMap -Name "SSL_KEYFILE" -Default ""
    if ([string]::IsNullOrWhiteSpace($rawCert) -and [string]::IsNullOrWhiteSpace($rawKey)) {
        return @{ Enabled = $false; Requested = $false; Valid = $true; Scheme = "http"; CertFile = ""; KeyFile = ""; Warning = ""; Error = "" }
    }
    if ([string]::IsNullOrWhiteSpace($rawCert) -or [string]::IsNullOrWhiteSpace($rawKey)) {
        return @{
            Enabled   = $false
            Requested = $true
            Valid     = $false
            Scheme    = "https"
            CertFile  = ""
            KeyFile   = ""
            Warning   = ""
            Error     = (T "已配置部分 HTTPS 项但缺少配对项（SSL_CERTFILE 与 SSL_KEYFILE 必须同时填写），拒绝静默降级为 HTTP。" "Partial HTTPS config detected (both SSL_CERTFILE and SSL_KEYFILE are required); refusing silent HTTP fallback.")
        }
    }
    $certPath = if ([System.IO.Path]::IsPathRooted($rawCert)) { $rawCert } else { Join-Path $BackendDir $rawCert }
    $keyPath  = if ([System.IO.Path]::IsPathRooted($rawKey))  { $rawKey  } else { Join-Path $BackendDir $rawKey  }
    if (-not (Test-Path -LiteralPath $certPath -PathType Leaf) -or -not (Test-Path -LiteralPath $keyPath -PathType Leaf)) {
        return @{
            Enabled   = $false
            Requested = $true
            Valid     = $false
            Scheme    = "https"
            CertFile  = ""
            KeyFile   = ""
            Warning   = ""
            Error     = (T "未找到配置的 SSL 证书或私钥文件（$certPath / $keyPath），拒绝静默降级为 HTTP，请检查证书路径与权限。" "Configured SSL cert/key file not found ($certPath / $keyPath); refusing silent HTTP fallback.")
        }
    }
    return @{
        Enabled   = $true
        Requested = $true
        Valid     = $true
        Scheme    = "https"
        CertFile  = (Resolve-Path -LiteralPath $certPath).Path
        KeyFile   = (Resolve-Path -LiteralPath $keyPath).Path
        Warning   = ""
        Error     = ""
    }
}

function Test-RegWikiEndpointReady {
    param(
        [string]$Url,
        [int]$TimeoutMs = 1500
    )
    try {
        $req = [System.Net.HttpWebRequest]::Create($Url)
        $req.Timeout = $TimeoutMs
        $req.Proxy = [System.Net.GlobalProxySelection]::GetEmptyWebProxy()
        if ($Url.StartsWith("https://", [System.StringComparison]::OrdinalIgnoreCase)) {
            $req.ServerCertificateValidationCallback = { param($s, $c, $ch, $e) return $true }
        }
        $resp = $req.GetResponse()
        $code = [int]$resp.StatusCode
        $resp.Close()
        return ($code -eq 200)
    } catch {
        return $false
    }
}

function Get-DpapiConfiguredKeys {
    param([string]$RootDir)
    $map = @{}
    if ([string]::IsNullOrWhiteSpace($RootDir)) { return $map }
    $secretsPath = Join-Path $RootDir "backend\.secrets\secrets.dpapi"
    if (-not (Test-Path -LiteralPath $secretsPath)) { return $map }
    try {
        $obj = Get-Content -LiteralPath $secretsPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($obj -and $obj.configured_keys) {
            foreach ($k in @($obj.configured_keys)) {
                $nk = ([string]$k).Trim().ToLowerInvariant()
                if ($nk) { $map[$nk] = $true }
            }
        }
    } catch {}
    return $map
}
