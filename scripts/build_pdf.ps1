# Author: Hao Jinde
# Turn the .docx produced by scripts/make_report.py into the final Word file + PDF.
#
# Usage: powershell -ExecutionPolicy Bypass -File scripts/build_pdf.ps1 [-DocsDir <path>]
# Kept ASCII-only on purpose: PS 5.1 reads a BOM-less script as ANSI, and Chinese
# literals in a .ps1 file get mangled on some machines. The document name is found
# by wildcard instead of being written out here.
#
# Four things learned the hard way, all encoded below:
#
#   * Word's COM Documents.Open() does not fail on a path with Chinese characters --
#     it just never returns (measured > 4 min, no error). So the work happens in an
#     ASCII temp directory and the results are copied back at the end.
#
#   * Two phases, not one. Doing TablesOfContents.Update() + Save() + SaveAs2(pdf)
#     in a single Word session hangs this machine at SaveAs2: no error, no PDF, the
#     Word process just spins. Splitting into "open + update + save" and then
#     "open + export" makes each phase finish in 12-15 s. Phase 1 writes the
#     resolved TOC back into the .docx, so phase 2 only has to export.
#
#   * Do NOT set $word.Options.UpdateLinksAtOpen = $false. Every hang reproduced so
#     far had that line set, every clean run did not. It looks harmless; it is not.
#
#   * A whole-document export does not finish once the appendix screenshots are
#     embedded (48 pages, 27 images): SaveAs2 and ExportAsFixedFormat both run
#     for 7+ minutes with no file and no error. Exporting in 12-page ranges,
#     each in its own Word instance, takes 20-40 s per range; merge_pdf.py then
#     stitches the ranges back together. Document.Close()/Quit() block forever
#     after an export (some invisible dialog), so each range kills only the
#     WINWORD processes it started itself.
param([string]$DocsDir)

$ErrorActionPreference = 'Stop'

function Get-WinwordIds {
    return @(Get-Process -Name WINWORD -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)
}

function Stop-NewWinword {
    param([int[]]$Keep)
    Get-Process -Name WINWORD -ErrorAction SilentlyContinue |
        Where-Object { $Keep -notcontains $_.Id } |
        Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
    [GC]::Collect()
}

function Copy-Back {
    param([string]$From, [string]$To)
    for ($i = 0; $i -lt 5; $i++) {
        try {
            Copy-Item -LiteralPath $From -Destination $To -Force
            return
        } catch {
            if ($i -eq 4) { throw }
            Start-Sleep -Seconds 2
        }
    }
}

if (-not $DocsDir) {
    $here = $PSScriptRoot
    if (-not $here) { $here = Split-Path -Parent $MyInvocation.MyCommand.Path }
    $DocsDir = Join-Path $here '..\docs'
}
$DocsDir = (Resolve-Path -LiteralPath $DocsDir).Path

$src = Get-ChildItem -LiteralPath $DocsDir -Filter '*.docx' |
    Where-Object { $_.Name -notlike '~$*' } |
    Select-Object -First 1
if (-not $src) { throw "no .docx found in $DocsDir" }
$pdfPath = Join-Path $src.DirectoryName ($src.BaseName + '.pdf')

# ASCII-only scratch space; see the note above about non-ASCII paths. A fresh
# directory per run: a leftover Word instance holding the previous copy is enough
# to make Document.Open wait forever, and the symptom looks identical to a hang.
$work = Join-Path $env:TEMP ('secondhand-report-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $work | Out-Null
$tmpDocx = Join-Path $work 'report.docx'
$tmpPdf = Join-Path $work 'report.pdf'

# ---- phase 1: resolve the TOC field and save the .docx ----------------------
# python-docx can only write a placeholder; page numbers need Word's layout.
# TOC 1 / TOC 2 styles only exist after the first field update, so they are
# compressed afterwards. Single line spacing keeps the TOC on one page instead
# of spilling onto a second one.
Copy-Item -LiteralPath $src.FullName -Destination $tmpDocx -Force
$keep = Get-WinwordIds
try {
    $word = New-Object -ComObject Word.Application
    $word.Visible = $false
    $word.DisplayAlerts = 0

    $doc = $word.Documents.Open($tmpDocx, $false, $false, $false)

    foreach ($toc in $doc.TablesOfContents) { $toc.Update() }
    foreach ($name in @('TOC 1', 'TOC 2')) {
        try {
            $style = $doc.Styles.Item($name)
            $style.ParagraphFormat.LineSpacingRule = 0
            $style.ParagraphFormat.SpaceBefore = 0
            $style.ParagraphFormat.SpaceAfter = 0
        } catch { }
    }
    $doc.Repaginate()
    $pages = $doc.ComputeStatistics(2)      # 2 = wdStatisticPages
    $doc.Save()
    Write-Output ("docx : " + $src.FullName)
    Write-Output ("pages: " + $pages)
}
finally {
    Stop-NewWinword -Keep $keep
}
Copy-Back -From $tmpDocx -To $src.FullName

# ---- phase 2: export the PDF in page chunks, then merge --------------------
# Word cannot export this document in one go: with 28 pages of text plus 20
# full-page appendix screenshots, both SaveAs2(...,17) and a whole-document
# ExportAsFixedFormat run for 7+ minutes without producing a file, while the
# same document splits cleanly into 12-page ranges that finish in 20-40 s each.
# The page ranges are just an export trick -- page numbers and footers are laid
# out by Word and baked into each page, so the merged PDF is identical to what
# a single export would have produced.
#
# Each chunk gets a fresh Word instance on purpose: a reused instance is what
# hangs, and killing Word between chunks also drops whatever dialog it raised.
#
# The PDF must be written into docs/, not into the ASCII scratch directory:
# when Word is started from a sandboxed shell, its PDF writer hangs forever on
# a %TEMP% target (no error, no file) while the same export into the project
# directory finishes in seconds.
$chunk = 12
$parts = @()
for ($from = 1; $from -le $pages; $from += $chunk) {
    $to = [Math]::Min($from + $chunk - 1, $pages)
    $part = Join-Path $DocsDir ('_part_{0:D2}.pdf' -f $from)
    if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Force }

    $keep = Get-WinwordIds
    try {
        $word = New-Object -ComObject Word.Application
        $word.Visible = $false
        $word.DisplayAlerts = 0

        # Export from the copy in docs/, not from the %TEMP% one: opening the
        # temp copy for export hangs this machine (same 7-minute spin as a
        # whole-document export), while the docs/ copy exports fine even though
        # its path is Chinese. Docs/ is already TOC-resolved by phase 1.
        $doc = $word.Documents.Open($src.FullName, $false, $true, $false)
        # 3 = wdExportFromTo, 0 = print quality, 17 = wdFormatPDF
        $doc.ExportAsFixedFormat($part, 17, $false, 0, 3, $from, $to, 0,
                                 $true, $true, 1, $true, $true, $false)
    }
    finally {
        Stop-NewWinword -Keep $keep
    }

    if (-not (Test-Path -LiteralPath $part)) { throw "chunk $from-$to produced nothing" }
    Write-Output ("page  : {0,2}-{1,-2} ok" -f $from, $to)
    $parts += $part
}

$py = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
& $py (Join-Path $PSScriptRoot 'merge_pdf.py') $pdfPath @parts
if ($LASTEXITCODE -ne 0) { throw 'merge_pdf.py failed' }
foreach ($p in $parts) { Remove-Item -LiteralPath $p -Force }

Write-Output ("pdf  : " + $pdfPath)
Write-Output ("pages: " + $pages)
