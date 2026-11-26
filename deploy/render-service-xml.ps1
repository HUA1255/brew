# Renders deploy/BrewService.xml.template into a WinSW service definition.
#
# Dot-sourced by install.ps1 so the installer and the deployment tests render
# exactly the same XML. The generated file contains only non-secret paths:
# secrets stay in <root>\secrets\settings.env and reach the process through
# BREW_SETTINGS_FILE.

function ConvertTo-XmlEscaped {
    param([string]$Value)
    if ($null -eq $Value) {
        return ''
    }
    return $Value.Replace('&', '&amp;').Replace('<', '&lt;').Replace('>', '&gt;').Replace('"', '&quot;').Replace("'", '&apos;')
}

function Write-ServiceXml {
    param(
        [Parameter(Mandatory = $true)][string]$TemplatePath,
        [Parameter(Mandatory = $true)][string]$Destination,
        [Parameter(Mandatory = $true)][string]$SettingsPath,
        [Parameter(Mandatory = $true)][string]$PythonPath,
        [Parameter(Mandatory = $true)][string]$Arguments,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [Parameter(Mandatory = $true)][string]$LogDirectory,
        [Parameter(Mandatory = $true)][string]$ServiceId,
        [Parameter(Mandatory = $true)][string]$DisplayName
    )

    $template = Get-Content -LiteralPath $TemplatePath -Raw -Encoding UTF8
    $envLines = @(
        '  <env name="BREW_SETTINGS_FILE" value="' + (ConvertTo-XmlEscaped $SettingsPath) + '"/>'
    )
    $xml = $template
    $xml = $xml.Replace('{{SERVICE_ID}}', (ConvertTo-XmlEscaped $ServiceId))
    $xml = $xml.Replace('{{SERVICE_NAME}}', (ConvertTo-XmlEscaped $DisplayName))
    $xml = $xml.Replace('{{SERVICE_DESCRIPTION}}', (ConvertTo-XmlEscaped 'Brew content node: LAN HTTP service for link resolution, collection, image reading and summaries (automatic start, crash restart)'))
    $xml = $xml.Replace('{{PYTHON_EXE}}', (ConvertTo-XmlEscaped $PythonPath))
    $xml = $xml.Replace('{{SERVER_ARGUMENTS}}', (ConvertTo-XmlEscaped $Arguments))
    $xml = $xml.Replace('{{WORKING_DIRECTORY}}', (ConvertTo-XmlEscaped $WorkingDirectory))
    $xml = $xml.Replace('{{LOG_DIRECTORY}}', (ConvertTo-XmlEscaped $LogDirectory))
    $xml = $xml.Replace('{{SERVICE_ENV}}', ($envLines -join [Environment]::NewLine))

    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Destination, $xml, $utf8NoBom)
}
