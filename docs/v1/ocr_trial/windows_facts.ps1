# Trial, not part of the app. What the text recogniser of this Windows knows, and what it reads from
# a made-up picture with Vietnamese text. Windows PowerShell 5.1 (this file needs
# its byte order mark there). Installs and changes nothing.
param([string]$Out = "$env:TEMP\ocr-trial")
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
New-Item -ItemType Directory -Force $Out | Out-Null
"Windows: " + (Get-CimInstance Win32_OperatingSystem).Caption + " " + [Environment]::OSVersion.Version

Add-Type -AssemblyName System.Drawing
$lines = @(
  "Lấy chữ từ ảnh: Hóa đơn tiền điện tháng 12",
  "Người nhận: Nguyễn Thị Hồng Phượng, Đà Nẵng",
  "Số tiền: 1.250.000 đồng, hạn cuối 31/12/2026",
  "Please read this English line as well.")
$picture = New-Object Drawing.Bitmap 1100, 320
$canvas = [Drawing.Graphics]::FromImage($picture)
$canvas.Clear([Drawing.Color]::White)
$canvas.TextRenderingHint = 'AntiAliasGridFit'
$font = New-Object Drawing.Font 'Segoe UI', 24
for ($i = 0; $i -lt $lines.Count; $i++) { $canvas.DrawString($lines[$i], $font, [Drawing.Brushes]::Black, 24, 20 + 70 * $i) }
$canvas.Dispose()
$picture.Save("$Out\text.png")
$area = New-Object Drawing.Rectangle 0, 0, $picture.Width, $picture.Height
$bits = $picture.LockBits($area, 'ReadOnly', 'Format32bppArgb')
$bytes = New-Object byte[] ($bits.Stride * $picture.Height)
[Runtime.InteropServices.Marshal]::Copy($bits.Scan0, $bytes, 0, $bytes.Length)
[IO.File]::WriteAllBytes("$Out\text.bgra", $bytes)
[IO.File]::WriteAllText("$Out\expected.txt", ($lines -join "`n"))

$watch = [Diagnostics.Stopwatch]::StartNew()
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = [WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Wait-For($operation, $type) { $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation)); $task.Wait(); $task.Result }

"Largest side: " + [Windows.Media.Ocr.OcrEngine]::MaxImageDimension
"Recognisers on this machine: " + (([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object LanguageTag) -join ', ')
foreach ($tag in 'vi', 'vi-VN', 'en-US') { "Supported here, ${tag}: " + [Windows.Media.Ocr.OcrEngine]::IsLanguageSupported((New-Object Windows.Globalization.Language $tag)) }
$file = Wait-For ([Windows.Storage.StorageFile]::GetFileFromPathAsync("$Out\text.png")) ([Windows.Storage.StorageFile])
$stream = Wait-For ($file.OpenAsync('Read')) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Wait-For ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Wait-For ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language 'en-US'))
if ($null -eq $engine) { "No English recogniser here" } else {
  $result = Wait-For ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  "Read by PowerShell, English recogniser, $($watch.ElapsedMilliseconds) ms:"
  $result.Lines | ForEach-Object { "  | " + $_.Text }
}
