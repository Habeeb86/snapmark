param(
    [string]$ImagePath = "",
    [string]$LanguageTag = "auto",
    [switch]$ListLanguagesOnly
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Add-Type -AssemblyName System.Runtime.WindowsRuntime

$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Storage.FileAccessMode, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]

$asTaskGeneric = (
    [System.WindowsRuntimeSystemExtensions].GetMethods() |
    Where-Object {
        $_.Name -eq 'AsTask' -and
        $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    }
)[0]

function Await-WinRT($WinRtTask, $ResultType) {
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$avail = @()
foreach ($lang in [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages) {
    $avail += @{
        tag  = $lang.LanguageTag
        name = $lang.DisplayName
    }
}

if ($ListLanguagesOnly) {
    @{
        ok                  = $true
        available_languages = $avail
    } | ConvertTo-Json -Depth 4 -Compress
    exit 0
}

if (-not $ImagePath -or -not (Test-Path -LiteralPath $ImagePath)) {
    @{
        ok    = $false
        error = "Image file not found: $ImagePath"
    } | ConvertTo-Json -Depth 3 -Compress
    exit 1
}

$fullPath = (Resolve-Path -LiteralPath $ImagePath).Path

$ocrEngine = $null
if ($LanguageTag -and $LanguageTag -ne "auto") {
    $requestedLang = [Windows.Globalization.Language]::new($LanguageTag)
    if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($requestedLang)) {
        $ocrEngine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($requestedLang)
    }
}
if ($null -eq $ocrEngine) {
    $ocrEngine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}
if ($null -eq $ocrEngine -and $avail.Count -gt 0) {
    $fallbackLang = [Windows.Globalization.Language]::new($avail[0].tag)
    $ocrEngine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($fallbackLang)
}
if ($null -eq $ocrEngine) {
    @{
        ok                  = $false
        error               = "No Windows OCR language pack is installed. Add a language in Windows Settings -> Time & Language."
        available_languages = $avail
    } | ConvertTo-Json -Depth 4 -Compress
    exit 1
}

$storageFile = Await-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync($fullPath)) ([Windows.Storage.StorageFile])
$stream = Await-WinRT ($storageFile.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
try {
    $decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $ocrResult = Await-WinRT ($ocrEngine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
} finally {
    $stream.Dispose()
}

$lines = @()
foreach ($line in $ocrResult.Lines) {
    $lines += $line.Text
}

@{
    ok                  = $true
    language            = $ocrEngine.RecognizerLanguage.LanguageTag
    available_languages = $avail
    lines               = $lines
    text                = ($lines -join "`n")
} | ConvertTo-Json -Depth 4 -Compress
