# Reads a text aloud into a .wav with a voice of this computer (Windows speech). Used by «Губы по голосу» when there is no recording.
param([Parameter(Mandatory)][string]$TextFile, [Parameter(Mandatory)][string]$Out, [string]$Language = '419', [string]$Name = '', [int]$Rate = 0)
$ErrorActionPreference = 'Stop'
try {
    $voice = New-Object -ComObject SAPI.SpVoice
    $all = @($voice.GetVoices())
    $own = @($all | Where-Object { $_.GetAttribute('Language') -like "*$Language*" })
    if ($Name) { $own = @($all | Where-Object { $_.GetDescription() -like "*$Name*" }) }
    if (-not $own.Count) { Write-Output ('ERROR: в системе нет такого голоса; есть: ' + (($all | ForEach-Object { $_.GetDescription() }) -join ', ')); exit 2 }
    $voice.Voice = $own[0]
    $format = New-Object -ComObject SAPI.SpAudioFormat
    $format.Type = 34   # 44.1 kHz, 16 bit, one channel
    $file = New-Object -ComObject SAPI.SpFileStream
    $file.Format = $format
    $file.Open($Out, 3)
    $voice.AudioOutputStream = $file
    $voice.Rate = $Rate
    [void]$voice.Speak([IO.File]::ReadAllText($TextFile, [Text.Encoding]::UTF8), 16)
    $file.Close()
    Write-Output ('VOICE ' + $own[0].GetDescription())
} catch { Write-Output ('ERROR: голос компьютера не прочитал текст: ' + $_.Exception.Message); exit 2 }
