function Assert-LocalBind {
    param([string]$Address)

    if ($Address -in '0.0.0.0', '::', 'localhost') { return }
    $ip = [Net.IPAddress]::Parse($Address)
    if ([Net.IPAddress]::IsLoopback($ip)) { return }
    try {
        $unicast = Get-NetIPAddress -AddressState Preferred -Type Unicast -ErrorAction Stop
        foreach ($item in $unicast) {
            if ($ip.Equals([Net.IPAddress]::Parse($item.IPAddress))) { return }
        }
    }
    catch {
        throw 'Cannot verify that BREW_HOST is local.'
    }
    throw 'BREW_HOST is not assigned to this machine. Check -BindAddress.'
}

function Assert-ServiceConnection {
    param([Net.Sockets.TcpClient]$Client, [string]$Name, [string]$WinSwExecutable)

    # Check the server side of THIS connection, not just the listening port.
    $server = $Client.Client.RemoteEndPoint
    $peer = $Client.Client.LocalEndPoint
    $query = @{
        State = 'Established'
        LocalAddress = $server.Address.ToString()
        LocalPort = $server.Port
        RemoteAddress = $peer.Address.ToString()
        RemotePort = $peer.Port
        ErrorAction = 'Stop'
    }
    $match = @(Get-NetTCPConnection @query)
    if ($match.Count -ne 1) { throw 'Cannot identify health connection.' }
    $owner = [uint32]$match[0].OwningProcess

    $services = @(Get-CimInstance Win32_Service -Property Name, State, ProcessId -ErrorAction Stop |
        Where-Object { $_.Name -eq $Name -and $_.State -eq 'Running' })
    if ($services.Count -ne 1) { throw 'Service not running.' }

    # WinSW -> venv launcher -> Python. Reject reused parent IDs.
    $childCreated = [datetime]::MaxValue
    for ($depth = 0; $depth -lt 3 -and $owner; $depth++) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$owner" -Property @(
            'CreationDate', 'ParentProcessId', 'ExecutablePath'
        ) -ErrorAction Stop
        if (-not $proc -or -not $proc.CreationDate -or $proc.CreationDate -gt $childCreated) {
            break
        }
        if ($owner -eq $services[0].ProcessId) {
            if ($depth -gt 0 -and $proc.ExecutablePath -eq $WinSwExecutable) { return }
            break
        }
        $childCreated = $proc.CreationDate
        $owner = [uint32]$proc.ParentProcessId
    }
    throw 'Connection not owned by the installed service.'
}

function Invoke-ServiceHealth {
    param([uri]$Url, [string]$Token, [string]$Name, [string]$WinSwExecutable)

    # A direct socket cannot use a system proxy, follow redirects, or reconnect
    # to a different listener between verifying the owner and sending the token.
    $ip = [Net.IPAddress]::Parse($Url.DnsSafeHost)
    Assert-LocalBind -Address $ip.ToString()
    $client = [Net.Sockets.TcpClient]::new($ip.AddressFamily)
    try {
        if (-not $client.ConnectAsync($ip, $Url.Port).Wait(5000)) {
            throw 'Health connection timed out.'
        }
        Assert-ServiceConnection -Client $client -Name $Name -WinSwExecutable $WinSwExecutable
        $client.ReceiveTimeout = 5000
        $client.SendTimeout = 5000
        $stream = $client.GetStream()

        # Brew health returns a non-streaming JSON response.
        if ($Token -cnotmatch '^[ -~]+\z') { throw 'Invalid token characters.' }
        $lines = @(
            'GET /v1/health HTTP/1.1'
            "Host: $($Url.Authority)"
            'Connection: close'
            "Authorization: Bearer $Token"
            ''
            ''
        )
        $request = [Text.Encoding]::ASCII.GetBytes(($lines -join "`r`n"))
        $stream.Write($request, 0, $request.Length)
        $reader = [IO.StreamReader]::new($stream, [Text.Encoding]::UTF8)
        try {
            $reply = $reader.ReadToEnd() -split "\r\n\r\n", 2
            if ($reply.Count -ne 2 -or $reply[0] -notmatch '^HTTP/1\.[01] 200 ') {
                throw 'Unexpected HTTP status.'
            }
            return ($reply[1] | ConvertFrom-Json)
        }
        finally { $reader.Dispose() }
    }
    finally { $client.Dispose() }
}

function Wait-BrewHealth {
    param([uri]$Url, [string]$Token, [int]$TimeoutSeconds, [string]$Name, [string]$WinSwExecutable)

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            return Invoke-ServiceHealth -Url $Url -Token $Token -Name $Name -WinSwExecutable $WinSwExecutable
        }
        catch {
            # Startup may still be in progress. Never echo credential-bearing input.
            Start-Sleep -Seconds 2
        }
    }
    throw "Could not verify the local service and obtain HTTP 200 at $Url within $TimeoutSeconds seconds."
}
