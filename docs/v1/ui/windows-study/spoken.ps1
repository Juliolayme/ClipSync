# Lists what a screen reader gets to know of a window: kind | name.
param([int64]$handle)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$handle)
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
# The first question makes a browser build its tree, which takes a moment.
[void]$root.FindAll('Descendants', [System.Windows.Automation.Condition]::TrueCondition).Count
Start-Sleep -Seconds 2
$count = 0
function Tell($element) {
  while ($null -ne $element -and $script:count -lt 400) {
    $script:count++
    "$($element.Current.ControlType.ProgrammaticName -replace 'ControlType.', '') | $($element.Current.Name)"
    Tell ($walker.GetFirstChild($element))
    $element = $walker.GetNextSibling($element)
  }
}
Tell ($walker.GetFirstChild($root))
