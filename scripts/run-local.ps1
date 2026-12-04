#Requires -Version 5.1
[CmdletBinding(DefaultParameterSetName = 'Experiment')]
param(
    [Parameter(ParameterSetName = 'Experiment')]
    [string]$Out = ('runs/local-' + (Get-Date -Format 'yyyyMMdd-HHmmss')),
    [Parameter(Mandatory, ParameterSetName = 'Server')]
    [switch]$ServerOnly,
    [string]$CacheDir = (Join-Path $PSScriptRoot '../.audit/runtime-cache'),
    [ValidateRange(1, 65535)]
    [int]$Port = 18089,
    [ValidatePattern('^Vulkan[0-9]+$')]
    [string]$Device
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$cacheRoot = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($CacheDir)
$serverUrl = "http://127.0.0.1:$Port"
$modelAlias = 'qwen3-4b-q4'
$contextSize = 8192
$model = [ordered]@{
    repo = 'Qwen/Qwen3-4B-GGUF'
    revision = 'bc640142c66e1fdd12af0bd68f40445458f3869b'
    filename = 'Qwen3-4B-Q4_K_M.gguf'
    quantization = 'Q4_K_M'
    size_bytes = 2497280256
    sha256 = '7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5'
}
$model.source_url = "https://huggingface.co/$($model.repo)/resolve/$($model.revision)/$($model.filename)"
$model.mirror_url = 'https://modelscope.cn/api/v1/models/Qwen/Qwen3-4B-GGUF/repo?Revision=8cca206c792af04f8d452368bd30b43ec18007f1&FilePath=Qwen3-4B-Q4_K_M.gguf'
$llamaCpp = [ordered]@{
    tag = 'b12758'
    build = 12758
    commit = '5a09582d80600fb5b0a8966e870061bddc8a3732'
    archive = 'llama-b12758-bin-win-vulkan-x64.zip'
    archive_sha256 = '45902f11e019fa8fc1acc9a815cc230a1a590fd2f64109124550bbb969585123'
    binary_sha256 = 'b21c83dcbc931ac0b42079c24aefd0376c5ed4ea3712ac69e374e9f569113c59'
}
$llamaCpp.source_url = "https://github.com/ggml-org/llama.cpp/releases/download/$($llamaCpp.tag)/$($llamaCpp.archive)"

function Get-PinnedFile([string]$Name, [string]$Sha256, [long]$Size, [string[]]$Urls) {
    $path = Join-Path $cacheRoot $Name
    if ((Test-Path -LiteralPath $path -PathType Leaf) -and
        (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -eq $Sha256) {
        return $path
    }

    foreach ($url in $Urls) {
        $partial = "$path.$(([uri]$url).Host).part"
        if ((Test-Path -LiteralPath $partial -PathType Leaf) -and
            (Get-Item -LiteralPath $partial).Length -ge $Size) {
            if ((Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash -eq $Sha256) {
                Move-Item -LiteralPath $partial -Destination $path -Force
                return $path
            }
            Remove-Item -LiteralPath $partial
        }

        Write-Host "Downloading $Name from $(([uri]$url).Host)"
        & curl.exe --fail --location --retry 3 --continue-at - --output $partial $url
        if ($LASTEXITCODE -eq 0 -and
            (Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash -eq $Sha256) {
            Move-Item -LiteralPath $partial -Destination $path -Force
            return $path
        }
    }
    throw "Could not download and verify SHA-256 for $Name in $cacheRoot."
}

if (!$ServerOnly) {
    $uv = (Get-Command uv.exe -ErrorAction SilentlyContinue).Source
    if (!$uv) {
        $uv = Join-Path $env:USERPROFILE '.local/bin/uv.exe'
        if (!(Test-Path -LiteralPath $uv -PathType Leaf)) {
            throw 'Install uv from https://docs.astral.sh/uv/getting-started/installation/ and run this command again.'
        }
    }
    $outputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Out)
}

if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    throw "Port $Port is in use. Pass -Port with a free local port."
}

[void][IO.Directory]::CreateDirectory($cacheRoot)
$instance = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
$logDir = Join-Path $cacheRoot "logs/$instance"
[void][IO.Directory]::CreateDirectory($logDir)
$stdout = Join-Path $logDir 'llama-server.stdout.log'
$stderr = Join-Path $logDir 'llama-server.stderr.log'
$metadataPath = Join-Path $logDir 'runtime-metadata.json'

# A fresh extraction keeps the DLLs paired with their verified release archive.
$runtimeDir = Join-Path $logDir 'runtime'
$server = $null
try {
    $lock = [IO.File]::Open((Join-Path $cacheRoot '.provision.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    try {
        $archivePath = Get-PinnedFile $llamaCpp.archive $llamaCpp.archive_sha256 39145625 @($llamaCpp.source_url)
        $modelPath = Get-PinnedFile $model.filename $model.sha256 $model.size_bytes @($model.source_url, $model.mirror_url)
    } finally {
        $lock.Dispose()
    }
    Expand-Archive -LiteralPath $archivePath -DestinationPath $runtimeDir
    $exe = Join-Path $runtimeDir 'llama-server.exe'
    if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $llamaCpp.binary_sha256) {
        throw 'llama-server.exe does not match the pinned release.'
    }

    $devices = & $exe --list-devices
    if ($LASTEXITCODE -ne 0) {
        throw 'llama-server could not enumerate Vulkan devices.'
    }
    if (!$Device) {
        $match = $devices | Select-String '^\s*(Vulkan[0-9]+): NVIDIA GeForce RTX 5070\b' | Select-Object -First 1
        if (!$match) {
            throw "RTX 5070 unavailable. Pass -Device with a Vulkan device from this list: $devices"
        }
        $Device = $match.Matches[0].Groups[1].Value
    }
    $deviceLine = $devices | Select-String "^\s*${Device}: (.+) \(\d+ MiB, \d+ MiB free\)" | Select-Object -First 1
    if (!$deviceLine) {
        throw "Vulkan device $Device unavailable. Detected devices: $devices"
    }
    $gpu = $deviceLine.Matches[0].Groups[1].Value

    $serverArgs = @(
        '--model', ('"' + $modelPath + '"'),
        '--alias', $modelAlias,
        '--host', '127.0.0.1', '--port', $Port,
        '--device', $Device, '--gpu-layers', 'all', '--fit', 'off',
        '--ctx-size', $contextSize, '--parallel', '1', '--jinja', '--reasoning', 'off',
        '--no-cache-prompt', '--cache-ram', '0', '--no-webui'
    )
    $server = Start-Process -FilePath $exe -ArgumentList $serverArgs -WindowStyle Hidden -PassThru `
        -WorkingDirectory $runtimeDir -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    Write-Host "Starting llama-server PID $($server.Id) on $serverUrl. Logs in $logDir"
    $deadline = (Get-Date).AddMinutes(3)
    do {
        if ($server.HasExited) {
            throw "llama-server exited with code $($server.ExitCode). Check $stderr."
        }
        try {
            $health = Invoke-RestMethod -Uri "$serverUrl/health" -TimeoutSec 2
        } catch {
            $health = $null
        }
        if ($health.status -eq 'ok') { break }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    $listener = Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($health.status -ne 'ok' -or $listener.OwningProcess -ne $server.Id) {
        throw "The launched server did not become healthy on $serverUrl. Check $stderr."
    }

    $logs = Get-Content -LiteralPath $stderr -Raw
    $offload = [regex]::Match($logs, 'offloaded (\d+)/(\d+) layers to GPU')
    if (!$logs.Contains("using device $Device ($gpu)") -or
        !$offload.Success -or $offload.Groups[1].Value -ne $offload.Groups[2].Value -or
        [int]$offload.Groups[1].Value -le 0 -or
        $logs -notmatch "n_slots = 1, n_ctx_slot = $contextSize\b") {
        throw "The server did not load the pinned GPU and context configuration. Check $stderr."
    }
    $models = Invoke-RestMethod -Uri "$serverUrl/v1/models" -TimeoutSec 10
    if ($modelAlias -notin $models.data.id) {
        throw "The launched server does not advertise the model alias $modelAlias."
    }
    $probe = @{ messages = @(@{ role = 'user'; content = 'Hello' }) } | ConvertTo-Json -Depth 4
    $template = Invoke-RestMethod -Uri "$serverUrl/apply-template" -Method Post -ContentType 'application/json' -Body $probe -TimeoutSec 10
    if ($template.prompt -notmatch '<\|im_start\|>assistant\s*<think>\s*</think>\s*\z') {
        throw 'The Qwen chat prompt does not end with the closed non-thinking prefix.'
    }

    $manifest = [ordered]@{
        model = $model
        llama_cpp = $llamaCpp
        server = [ordered]@{
            backend = 'Vulkan'
            gpu = $gpu
            context_size = $contextSize
            parallel_slots = 1
            gpu_layers = [int]$offload.Groups[1].Value
            model_alias = $modelAlias
            chat_template_kwargs = @{ enable_thinking = $false }
            prompt_cache = $false
        }
    }
    [IO.File]::WriteAllText($metadataPath, ($manifest | ConvertTo-Json -Depth 5))
    Write-Host "Ready at $serverUrl/v1. Runtime metadata at $metadataPath"
    if ($ServerOnly) {
        Write-Host 'Press Ctrl+C to stop this server.'
        while (!$server.HasExited) { Start-Sleep -Seconds 1 }
        throw "llama-server exited with code $($server.ExitCode). Check $stderr."
    }
    Push-Location -LiteralPath $repoRoot
    try {
        & $uv run --locked ask-or-act experiment --base-url "$serverUrl/v1" --model $modelAlias `
            --runtime-metadata $metadataPath --out $outputPath
        if ($LASTEXITCODE -ne 0) {
            throw "The experiment exited with code $LASTEXITCODE."
        }
    } finally {
        Pop-Location
    }
} finally {
    if ($server -and !$server.HasExited) {
        $server.Kill()
        $server.WaitForExit()
    }
    if ((Test-Path -LiteralPath $runtimeDir -PathType Container) -and
        (Resolve-Path -LiteralPath $runtimeDir).Path -eq (Join-Path $logDir 'runtime')) {
        Remove-Item -LiteralPath $runtimeDir -Recurse -Force
    }
}
