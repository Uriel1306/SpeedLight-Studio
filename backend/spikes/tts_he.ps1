# Synthesizes each line of a UTF-8 text file with the Windows OneCore Hebrew voice (Asaf)
# into numbered WAV files. Spike tooling only: produces a synthetic Hebrew "episode" with known text.
param(
  [Parameter(Mandatory=$true)][string]$ScriptPath,
  [Parameter(Mandatory=$true)][string]$OutDir
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType = WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]

function Wait-WinRt($op, [Type]$resultType) {
  $task = $asTaskGeneric.MakeGenericMethod($resultType).Invoke($null, @($op))
  $task.Wait(-1) | Out-Null
  return $task.Result
}

$synth = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
$voice = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object { $_.Language -eq 'he-IL' } | Select-Object -First 1
if ($null -eq $voice) { throw 'No he-IL voice installed' }
$synth.Voice = $voice

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$lines = [IO.File]::ReadAllLines($ScriptPath, [Text.Encoding]::UTF8) | Where-Object { $_.Trim() -ne '' }
$i = 0
foreach ($line in $lines) {
  $i++
  $stream = Wait-WinRt ($synth.SynthesizeTextToStreamAsync($line)) ([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
  $size = [uint32]$stream.Size
  $reader = New-Object Windows.Storage.Streams.DataReader($stream.GetInputStreamAt(0))
  $null = Wait-WinRt ($reader.LoadAsync($size)) ([uint32])
  $bytes = New-Object byte[] $size
  $reader.ReadBytes($bytes)
  $out = Join-Path $OutDir ('line_{0:D3}.wav' -f $i)
  [IO.File]::WriteAllBytes($out, $bytes)
}
Write-Output "voice=$($voice.DisplayName) lines=$i"
