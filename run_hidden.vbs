' Скрытый запуск бота без окна консоли (Windows).
' Двойной клик — бот стартует в фоне, логи пишутся в data\bot.log.
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = root
shell.Run """" & root & "\.venv\Scripts\pythonw.exe"" """ & root & "\run.py""", 0, False
