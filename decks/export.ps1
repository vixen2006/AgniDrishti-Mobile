param(
  [Parameter(Mandatory=$true)][string]$Pptx,
  [Parameter(Mandatory=$true)][string]$Prefix
)
$pptx = (Resolve-Path $Pptx).Path
$dir = Split-Path $pptx
$pdf = [System.IO.Path]::ChangeExtension($pptx, ".pdf")
$pngDir = Join-Path $dir "png"
New-Item -ItemType Directory -Force $pngDir | Out-Null
Get-ChildItem $pngDir -Filter "$Prefix*.png" -ErrorAction SilentlyContinue | Remove-Item -Force
$pp = New-Object -ComObject PowerPoint.Application
$p = $pp.Presentations.Open($pptx, $false, $false, $false)
$p.SaveAs($pdf, 32)
for ($i = 1; $i -le $p.Slides.Count; $i++) {
  $p.Slides.Item($i).Export((Join-Path $pngDir ("{0}{1}.png" -f $Prefix, $i)), "PNG", 1920, 1080)
}
$n = $p.Slides.Count
$p.Close()
$pp.Quit()
[System.Runtime.InteropServices.Marshal]::ReleaseComObject($pp) | Out-Null
Write-Output "slides=$n pdf=$pdf"
