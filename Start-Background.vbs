Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
cmd = "cmd.exe /c """ & dir & "\Start-Headless.cmd"" silent"
shell.CurrentDirectory = dir
shell.Run cmd, 0, False
shell.Popup "JadeWatch 已在后台启动（不弹浏览器、不显示黑框）。" & vbCrLf & "如需停止后台运行，请双击 Stop-Background.cmd。", 4, "JadeWatch 后台监控", 64
