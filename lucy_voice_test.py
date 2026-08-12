
import subprocess

print("=" * 60)
print("LUCY VOICE DIAGNOSTIC")
print("=" * 60)

print("\nTEST 1: Python / pyttsx3")
try:
    import pyttsx3
    engine = pyttsx3.init()
    engine.setProperty("rate", 175)
    engine.setProperty("volume", 1.0)

    voices = engine.getProperty("voices") or []
    print(f"Detected {len(voices)} Python speech voices:")
    for i, v in enumerate(voices):
        print(f"  {i}: {getattr(v, 'name', 'Unknown')}")

    selected = None
    for v in voices:
        ident = f"{getattr(v, 'name', '')} {getattr(v, 'id', '')}".lower()
        if "zira" in ident or "female" in ident:
            selected = v
            break

    if selected:
        engine.setProperty("voice", selected.id)
        print("Selected:", getattr(selected, "name", selected.id))

    print("You should hear: Hello. This is Lucy testing my Python voice.")
    engine.say("Hello. This is Lucy testing my Python voice.")
    engine.runAndWait()
except Exception as e:
    print("Python speech error:", repr(e))

input("\nDid you hear TEST 1? Press Enter to continue to TEST 2...")

print("\nTEST 2: Native Windows speech")
ps = r'''
Add-Type -AssemblyName System.Speech
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
$speaker.Volume = 100
$speaker.Rate = 0

$voices = $speaker.GetInstalledVoices()
Write-Host "Windows voices:"
foreach ($v in $voices) {
    Write-Host (" - " + $v.VoiceInfo.Name + " | Gender: " + $v.VoiceInfo.Gender)
}

$female = $voices | Where-Object { $_.VoiceInfo.Gender -eq "Female" } | Select-Object -First 1
if ($female) {
    $speaker.SelectVoice($female.VoiceInfo.Name)
    Write-Host ("Selected Windows voice: " + $female.VoiceInfo.Name)
}

$speaker.Speak("Hello. This is Lucy testing the native Windows voice.")
$speaker.Dispose()
'''

try:
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
        check=False,
    )
except Exception as e:
    print("Windows speech error:", repr(e))

print("\nDiagnostic finished.")
input("Press Enter to close...")
