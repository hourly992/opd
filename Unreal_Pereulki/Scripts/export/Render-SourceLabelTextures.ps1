[CmdletBinding()]
param([string] $Transfer)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
if (-not $Transfer) { $Transfer = Join-Path $PSScriptRoot '..\..\Transfer' }
$transferPath = (Resolve-Path -LiteralPath $Transfer).Path
$target = Join-Path $transferPath 'SourceEvidence\LabelTextures'
New-Item -ItemType Directory -Path $target -Force | Out-Null
$labels = (Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $transferPath 'SourceEvidence\StreetLabels.json') | ConvertFrom-Json).labels

foreach ($label in $labels | Where-Object { $_.active }) {
    $font = New-Object System.Drawing.Text.PrivateFontCollection
    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    $layout = [System.Drawing.StringFormat]::GenericTypographic.Clone()
    try {
        $font.AddFontFile((Join-Path $transferPath $label.transferredFont))
        $style = switch ($label.fontStyle) {
            'Bold' { [System.Drawing.FontStyle]::Bold }
            'Italic' { [System.Drawing.FontStyle]::Italic }
            'BoldAndItalic' { [System.Drawing.FontStyle]::Bold -bor [System.Drawing.FontStyle]::Italic }
            default { [System.Drawing.FontStyle]::Regular }
        }
        $em = [single]([Math]::Max(192, $label.fontSize * 4))
        $path.AddString($label.text, $font.Families[0], [int]$style, $em, [System.Drawing.PointF]::Empty, $layout)
        $bounds = $path.GetBounds()
        $width = 2048
        $height = 256
        $worldWidth = $label.boundsMax.x - $label.boundsMin.x
        $worldHeight = $label.boundsMax.y - $label.boundsMin.y
        if ($worldWidth -le 0 -or $worldHeight -le 0) { throw "Unity reported invalid glyph bounds for '$($label.text)'." }
        $aspectCorrection = ($worldWidth / $worldHeight) * ($height / $width)
        $scaleX = [Math]::Min(($width - 8) / $bounds.Width, ($height - 8) / $bounds.Height / $aspectCorrection)
        $scaleY = $scaleX * $aspectCorrection
        $offsetX = ($width - $scaleX * $bounds.Width) / 2 - $scaleX * $bounds.X
        $offsetY = ($height - $scaleY * $bounds.Height) / 2 - $scaleY * $bounds.Y
        $transform = New-Object System.Drawing.Drawing2D.Matrix $scaleX,0,0,$scaleY,$offsetX,$offsetY
        $image = New-Object System.Drawing.Bitmap $width,$height,([System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
        $canvas = [System.Drawing.Graphics]::FromImage($image)
        $color = [System.Drawing.Color]::FromArgb([int][Math]::Round($label.color.a * 255),
            [int][Math]::Round($label.color.r * 255), [int][Math]::Round($label.color.g * 255),
            [int][Math]::Round($label.color.b * 255))
        $brush = New-Object System.Drawing.SolidBrush $color
        try {
            $canvas.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
            $canvas.Clear([System.Drawing.Color]::Transparent)
            $canvas.Transform = $transform
            $canvas.FillPath($brush, $path)
            $file = Join-Path $target ($label.filename + '.png')
            $image.Save($file, [System.Drawing.Imaging.ImageFormat]::Png)
            Write-Output "$($label.filename) $width x $height"
        } finally {
            $brush.Dispose()
            $canvas.Dispose()
            $image.Dispose()
            $transform.Dispose()
        }
    } finally {
        $layout.Dispose()
        $path.Dispose()
        $font.Dispose()
    }
}
