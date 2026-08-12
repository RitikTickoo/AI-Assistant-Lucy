Option Explicit

Dim shell, fso, scriptDir, batPath
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
batPath = fso.BuildPath(scriptDir, "start_jarvis.bat")

If Not fso.FileExists(batPath) Then
    MsgBox "Lucy could not find start_jarvis.bat in:" & vbCrLf & scriptDir, 16, "Lucy"
    WScript.Quit 1
End If

' 7 = minimized window, useful for debugging
shell.Run """" & batPath & """", 7, False
