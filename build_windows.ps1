# Builds dist\MoneyFlow for Windows 10/11 (x64). Run it on a Windows PC with Python 3.12 installed:
#   powershell -ExecutionPolicy Bypass -File build_windows.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Get-Checked($url, $sha, $out) {
  if (-not (Test-Path $out)) { Write-Host "Downloading $out"; Invoke-WebRequest -Uri $url -OutFile $out -UseBasicParsing }
  if ((Get-FileHash $out -Algorithm SHA256).Hash.ToLower() -ne $sha) { Remove-Item $out; throw "$out does not match its checksum. Run the script again." }
}

New-Item -ItemType Directory -Force build, build\win-vendor\llama, build\win-vendor\model, build\win-vendor\embed | Out-Null
$hf = "https://huggingface.co"
Get-Checked "https://github.com/ggml-org/llama.cpp/releases/download/b13810/llama-b13810-bin-win-cpu-x64.zip" "569042e4175c4c478a426aed1d6493c658fe41ae4217b60791125d998faa8e88" "build\llama-win.zip"
foreach ($m in @(@("model", "Qwen3-4B-Q4_K_M.gguf", "$hf/Qwen/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q4_K_M.gguf", "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5"),
                 @("embed", "bge-small-en-v1.5-q8_0.gguf", "$hf/ggml-org/bge-small-en-v1.5-Q8_0-GGUF/resolve/main/bge-small-en-v1.5-q8_0.gguf", "f046db1dc724cf4f6f0a0c5917e922823b73eb1d27b8f9a9c2797f7866974804"))) {
  $to = "build\win-vendor\$($m[0])\$($m[1])"
  if ((Test-Path "vendor\$($m[0])\$($m[1])") -and -not (Test-Path $to)) { Copy-Item "vendor\$($m[0])\$($m[1])" $to }
  Get-Checked $m[2] $m[3] $to
}
Expand-Archive build\llama-win.zip build\llama-win -Force
$srv = Get-ChildItem build\llama-win -Recurse -Filter llama-server.exe | Select-Object -First 1
if (-not $srv) { throw "llama-server.exe was not in the download" }
Copy-Item "$($srv.DirectoryName)\*" build\win-vendor\llama -Recurse -Force

if (-not (Test-Path .venv-win)) { py -3.12 -m venv .venv-win }
$py = ".venv-win\Scripts\python.exe"
& $py -m pip install --quiet requests==2.34.2 pywebview==6.2.1 pyinstaller==6.22.3 fpdf2==2.9.0 pypdf==7.4.2 pytest==9.2.0
if ($LASTEXITCODE) { throw "Installing the Python packages failed" }
$env:PYTHONUTF8 = "1"      # the tests read files as UTF-8; the app itself names the encoding everywhere
& $py -m pytest -q tests
if ($LASTEXITCODE) { throw "The tests failed" }
& $py -m PyInstaller --noconfirm --clean --log-level WARN --windowed --name MoneyFlow --add-data "moneyflow/ui;moneyflow/ui" --add-data "moneyflow/data;moneyflow/data" --exclude-module pytest --exclude-module tkinter app.py
if ($LASTEXITCODE) { throw "Building the app failed" }
Copy-Item build\win-vendor dist\MoneyFlow\vendor -Recurse -Force
Write-Host "Done. Open dist\MoneyFlow\MoneyFlow.exe, or zip the dist\MoneyFlow folder to share it."
