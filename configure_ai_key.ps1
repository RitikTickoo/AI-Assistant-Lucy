Write-Host ""
Write-Host "=========================================="
Write-Host "Lucy - OpenAI API Key Setup"
Write-Host "=========================================="
Write-Host ""
Write-Host "Your key will be stored as a Windows USER environment variable."
Write-Host "It will NOT be written into jarvis.py."
Write-Host ""

$secureKey = Read-Host "Paste your OpenAI API key" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)

try {
    $plainKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)

    if ([string]::IsNullOrWhiteSpace($plainKey)) {
        Write-Host ""
        Write-Host "No key was entered."
        exit 1
    }

    [Environment]::SetEnvironmentVariable(
        "OPENAI_API_KEY",
        $plainKey,
        "User"
    )

    Write-Host ""
    Write-Host "API key saved successfully."
    Write-Host ""
    Write-Host "IMPORTANT:"
    Write-Host "1. Close every Lucy / Command Prompt window."
    Write-Host "2. Start Lucy again using start_jarvis.bat."
}
finally {
    if ($bstr -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}
