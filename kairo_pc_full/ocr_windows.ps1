#Requires -Version 5.1
#Requires -PSEdition Desktop
# This legacy workflow intentionally uses Windows PowerShell 5.1.
param([string]$ImagePath="",[ValidateSet("ru","en-US")][string]$Language="ru")
$ErrorActionPreference="Stop"
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime] | Out-Null
$asTask=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq "AsTask" -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'} | Select-Object -First 1
function Await($op,$type) {
    $task=$asTask.MakeGenericMethod($type).Invoke($null,@($op))
    $task.GetAwaiter().GetResult()
}
$timer=[Diagnostics.Stopwatch]::StartNew()
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($Language))
if($null -eq $engine){throw "OCR language unavailable"}
if($ImagePath){
    $file=Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImagePath)) ([Windows.Storage.StorageFile])
    $stream=Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
}else{
    $encoded=[Console]::In.ReadToEnd()
    if($encoded.Length -gt 12000000){throw "Encoded image exceeds budget"}
    $bytes=[Convert]::FromBase64String($encoded)
    $stream=[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]::new()
    $writer=[Windows.Storage.Streams.DataWriter,Windows.Storage.Streams,ContentType=WindowsRuntime]::new($stream)
    try {
        $writer.WriteBytes($bytes)
        $null=Await ($writer.StoreAsync()) ([uint32])
        $null=$writer.DetachStream()
    } finally {$writer.Dispose()}
    $stream.Seek(0)
}
$bitmap=$null
try {
    $decoder=Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    if($decoder.PixelWidth -gt 4096 -or $decoder.PixelHeight -gt 4096 -or [long]$decoder.PixelWidth*$decoder.PixelHeight -gt 8500000){throw "Image exceeds OCR size budget"}
    $bitmap=Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $converted=[Windows.Graphics.Imaging.SoftwareBitmap]::Convert($bitmap,[Windows.Graphics.Imaging.BitmapPixelFormat]::Gray8)
    try {
        $r=Await ($engine.RecognizeAsync($converted)) ([Windows.Media.Ocr.OcrResult])
        $lines=@(foreach($line in $r.Lines){
            $words=@(foreach($word in $line.Words){
                $b=$word.BoundingRect
                @{text=$word.Text; rect=@([double]$b.X,[double]$b.Y,[double]($b.X+$b.Width),[double]($b.Y+$b.Height))}
            })
            @{text=$line.Text;words=$words}
        })
        @{language=$Language;text=$r.Text;lines=$lines;image_size=@($decoder.PixelWidth,$decoder.PixelHeight);elapsed_ms=$timer.Elapsed.TotalMilliseconds} | ConvertTo-Json -Depth 8 -Compress
    } finally {$converted.Dispose()}
} finally {if($bitmap){$bitmap.Dispose()};$stream.Dispose()}
