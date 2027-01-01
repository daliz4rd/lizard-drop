# Run once: adds "Hi Lizard Drop" and "Bye Lizard Drop" to your Start menu.
# To undo, delete the two shortcuts it lists.
$menu = [Environment]::GetFolderPath('Programs')
$shell = New-Object -ComObject WScript.Shell
foreach ($word in 'Hi', 'Bye') {
    $shortcut = $shell.CreateShortcut("$menu\$word Lizard Drop.lnk")
    $shortcut.TargetPath = "$PSScriptRoot\.venv\Scripts\pythonw.exe"
    $shortcut.Arguments = "-m app.door $($word.ToLower())"
    $shortcut.WorkingDirectory = $PSScriptRoot
    $shortcut.Save()
    Write-Output "Added $menu\$word Lizard Drop.lnk"
}
