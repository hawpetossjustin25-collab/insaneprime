# Windows speech recognition for InsanePrime's Talk to Jarvis tab. Prints one JSON object per line:
#   {"ready":true}  {"heard":"run my game","confidence":0.91}  {"heard":""} (silence)  {"error":"..."}
# -Once stops after one phrase (the Talk button); without it, it keeps listening until it's stopped.
param([string]$Culture = "en-US", [switch]$Once, [int]$SilenceSeconds = 8)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
function Say($obj) { [Console]::Out.WriteLine(($obj | ConvertTo-Json -Compress)); [Console]::Out.Flush() }
try {
    Add-Type -AssemblyName System.Speech
    $installed = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |
        Where-Object { $_.Culture.Name -eq $Culture } | Select-Object -First 1
    if ($null -eq $installed) {
        $installed = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() | Select-Object -First 1
    }
    if ($null -eq $installed) { Say @{ error = "Windows speech recognition isn't installed (Settings > Time & language > Speech)" }; exit 2 }
    $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine $installed
    $engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    try { $engine.SetInputToDefaultAudioDevice() } catch { Say @{ error = "no microphone was found" }; exit 3 }
    $engine.InitialSilenceTimeout = [TimeSpan]::FromSeconds($SilenceSeconds)
    $engine.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(800)
    Say @{ ready = $true; culture = $installed.Culture.Name }
    do {
        $result = $engine.Recognize()
        if ($null -ne $result -and $result.Text) { Say @{ heard = $result.Text; confidence = [math]::Round($result.Confidence, 3) } }
        elseif ($Once) { Say @{ heard = "" } }
    } while (-not $Once)
} catch {
    Say @{ error = $_.Exception.Message }
    exit 1
}
