Set ws = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
ws.CurrentDirectory = dir
ws.Run """" & dir & "\.venv\Scripts\pythonw.exe"" """ & dir & "\gui.py""", 0, False
