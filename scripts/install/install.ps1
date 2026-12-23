[CmdletBinding()]
param(
    [string]$Release = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$ReleaseExplicit = -not [string]::IsNullOrWhiteSpace($Release)

if ([string]::IsNullOrWhiteSpace($Release)) {
    $Release = $env:KONEX_RELEASE
}
if ([string]::IsNullOrWhiteSpace($Release)) {
    $Release = $env:CODEX_RELEASE
}
if ([string]::IsNullOrWhiteSpace($Release)) {
    $Release = "latest"
}

$SelfUpdate = $env:KONEX_SELF_UPDATE -eq "1"
$NonInteractiveValue = if ([string]::IsNullOrWhiteSpace($env:KONEX_NON_INTERACTIVE)) {
    $env:CODEX_NON_INTERACTIVE
} else {
    $env:KONEX_NON_INTERACTIVE
}
$NonInteractive = $NonInteractiveValue -match "^(?i:1|true|yes)$"
if ($SelfUpdate) {
    if (-not $ReleaseExplicit) {
        $Release = "latest"
    }
    $NonInteractive = $true
    Remove-Item -ErrorAction SilentlyContinue -Path @(
        "Env:KONEX_SELF_UPDATE",
        "Env:KONEX_RELEASE",
        "Env:CODEX_RELEASE",
        "Env:KONEX_NON_INTERACTIVE",
        "Env:CODEX_NON_INTERACTIVE",
        "Env:KONEX_INSTALL_DAEMON_ONLY",
        "Env:CODEX_INSTALL_DAEMON_ONLY",
        "Env:KONEX_INSTALL_IF_LATEST",
        "Env:CODEX_INSTALL_IF_LATEST",
        "Env:KONEX_INSTALL_IF_CURRENT",
        "Env:CODEX_INSTALL_IF_CURRENT",
        "Env:KONEX_UPDATE_FROM_RELEASE",
        "Env:CODEX_UPDATE_FROM_RELEASE"
    )
}
$installIfLatestValue = if ([string]::IsNullOrWhiteSpace($env:KONEX_INSTALL_IF_LATEST)) {
    $env:CODEX_INSTALL_IF_LATEST
} else {
    $env:KONEX_INSTALL_IF_LATEST
}
$installIfCurrentValue = if ([string]::IsNullOrWhiteSpace($env:KONEX_INSTALL_IF_CURRENT)) {
    $env:CODEX_INSTALL_IF_CURRENT
} else {
    $env:KONEX_INSTALL_IF_CURRENT
}
$installIfLatest = $installIfLatestValue -eq "1"
$installIfCurrent = $installIfCurrentValue -eq "1"
$updateFromRelease = if ([string]::IsNullOrWhiteSpace($env:KONEX_UPDATE_FROM_RELEASE)) {
    $env:CODEX_UPDATE_FROM_RELEASE
} else {
    $env:KONEX_UPDATE_FROM_RELEASE
}
$RepoOwner = "gujunxiang"
$RepoName = "codex"
$GitHubApiReleasesUri = "https://api.github.com/repos/$RepoOwner/$RepoName/releases"
$GitHubReleasesUri = "https://github.com/$RepoOwner/$RepoName/releases"
$DownloadTimeoutSec = 300

function Write-Step {
    param(
        [string]$Message
    )

    Write-Host "==> $Message"
}

function Write-WarningStep {
    param(
        [string]$Message
    )

    Write-Warning $Message
}

function Prompt-YesNo {
    param(
        [string]$Prompt
    )

    if ($NonInteractive) {
        return $false
    }

    if ([Console]::IsInputRedirected -or [Console]::IsOutputRedirected) {
        return $false
    }

    $choice = Read-Host "$Prompt [y/N]"
    return $choice -match "^(?i:y(?:es)?)$"
}

function Normalize-Version {
    param(
        [string]$RawVersion
    )

    if ([string]::IsNullOrWhiteSpace($RawVersion) -or $RawVersion -ceq "latest") {
        return "latest"
    }

    if ($RawVersion.StartsWith("v")) {
        return $RawVersion.Substring(1)
    }

    return $RawVersion
}

function Test-StableReleaseVersion {
    param(
        [string]$Version
    )

    if ($Version -cnotmatch "\A(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\z") {
        return $false
    }
    foreach ($component in $Version.Split(".")) {
        $parsed = [System.UInt64]0
        if (-not ([System.UInt64]::TryParse(
            $component,
            [System.Globalization.NumberStyles]::None,
            [System.Globalization.CultureInfo]::InvariantCulture,
            [ref]$parsed))) {
            return $false
        }
    }
    return $true
}

function Assert-ValidReleaseVersion {
    param(
        [string]$Version
    )

    if ($Version -cne "latest" -and -not (Test-StableReleaseVersion -Version $Version)) {
        throw "Invalid Konex release version: $Version. Expected latest or x.y.z."
    }
}

function Compare-SemVer {
    param(
        [string]$Candidate,
        [string]$Current
    )

    if (-not (Test-StableReleaseVersion -Version $Candidate) -or
        -not (Test-StableReleaseVersion -Version $Current)) {
        throw "Cannot compare invalid Konex release versions."
    }
    $candidateParts = $Candidate.Split(".")
    $currentParts = $Current.Split(".")
    for ($index = 0; $index -lt 3; $index++) {
        $left = [System.UInt64]0
        $right = [System.UInt64]0
        [System.UInt64]::TryParse(
            $candidateParts[$index],
            [System.Globalization.NumberStyles]::None,
            [System.Globalization.CultureInfo]::InvariantCulture,
            [ref]$left) | Out-Null
        [System.UInt64]::TryParse(
            $currentParts[$index],
            [System.Globalization.NumberStyles]::None,
            [System.Globalization.CultureInfo]::InvariantCulture,
            [ref]$right) | Out-Null
        if ($left -lt $right) { return -1 }
        if ($left -gt $right) { return 1 }
    }
    return 0
}

function Find-ReleaseAssetMetadata {
    param(
        [string]$AssetName,
        [object]$ReleaseMetadata,
        [string]$ReleaseVersion
    )

    $asset = $ReleaseMetadata.assets | Where-Object { $_.name -eq $AssetName } | Select-Object -First 1
    if ($null -eq $asset) {
        return $null
    }

    $digestMatch = [regex]::Match([string]$asset.digest, "^sha256:([0-9a-fA-F]{64})$")
    if (-not $digestMatch.Success) {
        throw "Could not find SHA-256 digest for release asset $AssetName."
    }

    return [PSCustomObject]@{
        Url = "$GitHubReleasesUri/download/v$ReleaseVersion/$AssetName"
        Sha256 = $digestMatch.Groups[1].Value.ToLowerInvariant()
    }
}

function Invoke-ReleaseAssetDownload {
    param(
        [object]$Metadata,
        [string]$OutFile,
        [string]$ExpectedDigest,
        [string]$RequiredManifestAsset
    )

    Invoke-WebRequest -UseBasicParsing -Uri $Metadata.Url -OutFile $OutFile -TimeoutSec $DownloadTimeoutSec
    Test-ArchiveDigest -ArchivePath $OutFile -ExpectedDigest $ExpectedDigest
    if (-not [string]::IsNullOrWhiteSpace($RequiredManifestAsset)) {
        $null = Get-PackageArchiveDigest -ManifestPath $OutFile -AssetName $RequiredManifestAsset
    }
}

function Resolve-ReleaseAssetSelection {
    param(
        [object]$ResolvedRelease,
        [string]$Target
    )

    $version = $ResolvedRelease.Version
    $releaseMetadata = $ResolvedRelease.Metadata
    $packageAsset = "konex-package-$Target.zip"
    $checksumAsset = "konex-package_" + "SHA256SUMS"
    $packageMetadata = Find-ReleaseAssetMetadata -AssetName $packageAsset -ReleaseMetadata $releaseMetadata -ReleaseVersion $version
    $checksumMetadata = Find-ReleaseAssetMetadata -AssetName $checksumAsset -ReleaseMetadata $releaseMetadata -ReleaseVersion $version
    if ($null -eq $packageMetadata -or $null -eq $checksumMetadata) {
        throw "Could not find Konex release assets for $version and $Target."
    }

    return [PSCustomObject]@{
        PackageAsset = $packageAsset
        PackageMetadata = $packageMetadata
        ChecksumMetadata = $checksumMetadata
    }
}

function Test-ArchiveDigest {
    param(
        [string]$ArchivePath,
        [string]$ExpectedDigest
    )

    # A native launcher can pass PowerShell 7 module paths to Windows PowerShell,
    # preventing Get-FileHash from loading. Hash directly without module lookup.
    $providerPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ArchivePath)
    $sha256 = [System.Security.Cryptography.SHA256CryptoServiceProvider]::new()
    try {
        $stream = [System.IO.File]::OpenRead($providerPath)
        try {
            $actualDigest = [System.BitConverter]::ToString($sha256.ComputeHash($stream)).Replace("-", "").ToLowerInvariant()
        } finally {
            $stream.Dispose()
        }
    } finally {
        $sha256.Dispose()
    }

    if ($actualDigest -ne $ExpectedDigest) {
        throw "Downloaded Konex archive checksum did not match expected digest. Expected $ExpectedDigest but got $actualDigest."
    }
}

function Get-PackageArchiveDigest {
    param(
        [string]$ManifestPath,
        [string]$AssetName
    )

    $escapedAssetName = [regex]::Escape($AssetName)
    foreach ($line in Get-Content -LiteralPath $ManifestPath) {
        $match = [regex]::Match($line, "^\s*([0-9a-fA-F]{64})\s+$escapedAssetName\s*$")
        if ($match.Success) {
            return $match.Groups[1].Value.ToLowerInvariant()
        }
    }

    throw ("Could not find SHA-256 digest for $AssetName in konex-package_" + "SHA256SUMS.")
}

function Path-Contains {
    param(
        [string]$PathValue,
        [string]$Entry
    )

    if ([string]::IsNullOrWhiteSpace($PathValue)) {
        return $false
    }

    $needle = $Entry.TrimEnd("\")
    foreach ($segment in $PathValue.Split(";", [System.StringSplitOptions]::RemoveEmptyEntries)) {
        if ($segment.TrimEnd("\") -ieq $needle) {
            return $true
        }
    }

    return $false
}

function Invoke-WithInstallLock {
    param(
        [string]$LockPath,
        [scriptblock]$Script
    )

    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $LockPath) | Out-Null
    $lock = $null
    while ($null -eq $lock) {
        try {
            $lock = [System.IO.File]::Open(
                $LockPath,
                [System.IO.FileMode]::OpenOrCreate,
                [System.IO.FileAccess]::ReadWrite,
                [System.IO.FileShare]::None
            )
        } catch [System.IO.IOException] {
            Start-Sleep -Milliseconds 250
        }
    }
    try {
        & $Script
    } finally {
        $lock.Dispose()
    }
}

function Remove-StaleInstallArtifacts {
    param(
        [string]$ReleasesDir
    )

    if (Test-Path -LiteralPath $ReleasesDir -PathType Container) {
        Get-ChildItem -LiteralPath $ReleasesDir -Force -Directory -Filter ".staging.*" -ErrorAction SilentlyContinue |
            Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Resolve-VersionFromReleaseMetadata {
    param(
        [object]$ReleaseMetadata
    )

    $tagMatch = [regex]::Match([string]$ReleaseMetadata.tag_name, "\Av((0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*))\z")
    if (-not $tagMatch.Success) {
        throw "Failed to resolve the Konex release version."
    }

    return $tagMatch.Groups[1].Value
}

function Resolve-ReleaseFromGitHub {
    param(
        [string]$NormalizedVersion
    )

    if ($NormalizedVersion -ceq "latest") {
        $requestedRelease = "latest"
        $metadataUri = "$GitHubApiReleasesUri/latest"
    } else {
        $requestedRelease = $NormalizedVersion
        $metadataUri = "$GitHubApiReleasesUri/tags/v$NormalizedVersion"
    }

    try {
        $releaseMetadata = Invoke-RestMethod -Uri $metadataUri -TimeoutSec 30
    } catch {
        throw "Could not fetch GitHub release metadata for Konex $requestedRelease. GitHub API may be unavailable or rate limited. $($_.Exception.Message)"
    }

    $resolvedVersion = Resolve-VersionFromReleaseMetadata -ReleaseMetadata $releaseMetadata
    if (-not (Test-StableReleaseVersion -Version $resolvedVersion)) {
        throw "Failed to resolve the Konex release version."
    }
    if ($NormalizedVersion -cne "latest" -and $resolvedVersion -cne $NormalizedVersion) {
        throw "Release tag did not match requested Konex version $NormalizedVersion."
    }

    return [PSCustomObject]@{
        Version = $resolvedVersion
        Metadata = $releaseMetadata
        RequestedLatest = $NormalizedVersion -ceq "latest"
    }
}

function Resolve-Release {
    $normalizedVersion = Normalize-Version -RawVersion $Release
    Assert-ValidReleaseVersion -Version $normalizedVersion
    return Resolve-ReleaseFromGitHub -NormalizedVersion $normalizedVersion
}

function Get-VersionFromBinary {
    param(
        [string]$KonexPath
    )

    if (-not (Test-Path -LiteralPath $KonexPath -PathType Leaf)) {
        return $null
    }

    try {
        $versionOutput = & $KonexPath --version 2>$null
    } catch {
        return $null
    }

    if ($versionOutput -match '([0-9][0-9A-Za-z.+-]*)$') {
        return $matches[1]
    }

    return $null
}

function Get-CurrentInstalledVersion {
    param(
        [string]$StandaloneCurrentDir
    )

    $standaloneVersion = Get-VersionFromBinary -KonexPath (Join-Path $StandaloneCurrentDir "bin\konex.exe")
    if (-not [string]::IsNullOrWhiteSpace($standaloneVersion)) {
        return $standaloneVersion
    }

    $standaloneVersion = Get-VersionFromBinary -KonexPath (Join-Path $StandaloneCurrentDir "konex.exe")
    if (-not [string]::IsNullOrWhiteSpace($standaloneVersion)) {
        return $standaloneVersion
    }

    return $null
}

function Add-JunctionSupportType {
    # Older installer types remain loaded when users rerun irm | iex in one session.
    if (([System.Management.Automation.PSTypeName]'CodexInstaller.JunctionV3').Type) {
        return
    }

    Add-Type -TypeDefinition @"
using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

namespace CodexInstaller
{
    public static class JunctionV3
    {
        private const uint GENERIC_WRITE = 0x40000000;
        private const uint FILE_SHARE_READ = 0x00000001;
        private const uint FILE_SHARE_WRITE = 0x00000002;
        private const uint FILE_SHARE_DELETE = 0x00000004;
        private const uint OPEN_EXISTING = 3;
        private const uint FILE_FLAG_BACKUP_SEMANTICS = 0x02000000;
        private const uint FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000;
        private const uint FSCTL_SET_REPARSE_POINT = 0x000900A4;
        private const uint IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003;
        private const int HeaderLength = 20;

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern SafeFileHandle CreateFileW(
            string lpFileName,
            uint dwDesiredAccess,
            uint dwShareMode,
            IntPtr lpSecurityAttributes,
            uint dwCreationDisposition,
            uint dwFlagsAndAttributes,
            IntPtr hTemplateFile);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool DeviceIoControl(
            SafeFileHandle hDevice,
            uint dwIoControlCode,
            byte[] lpInBuffer,
            int nInBufferSize,
            IntPtr lpOutBuffer,
            int nOutBufferSize,
            out int lpBytesReturned,
            IntPtr lpOverlapped);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern uint GetFinalPathNameByHandleW(
            SafeFileHandle file, StringBuilder path, uint length, uint flags);

        // Read the journal entry for the junction itself, never the target.
        // Unlike a timestamp this changes on an in-place retarget, including away and back.
        public static string SelectionIdentity(string path)
        {
            using (SafeFileHandle handle = CreateFileW(
                path, 0x80, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                IntPtr.Zero, OPEN_EXISTING,
                FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, IntPtr.Zero))
            {
                if (handle.IsInvalid) { throw new Win32Exception(Marshal.GetLastWin32Error()); }
                IntPtr buffer = Marshal.AllocHGlobal(1024);
                try {
                    int returned;
                    // No input requests USN_RECORD_V2. current's filename fits in 1024 bytes.
                    if (!DeviceIoControl(handle, 0x000900eb, null, 0, buffer, 1024, out returned, IntPtr.Zero)) {
                        throw new Win32Exception(Marshal.GetLastWin32Error());
                    }
                    long usn = Marshal.ReadInt64(buffer, 24);
                    if (returned < 32 || Marshal.ReadInt16(buffer, 4) != 2 || usn <= 0) {
                        throw new IOException("No reliable daemon selection journal record.");
                    }
                    return Marshal.ReadInt64(buffer, 8).ToString("x")
                        + " " + usn.ToString("x");
                } finally {
                    Marshal.FreeHGlobal(buffer);
                }
            }
        }

        public static string ResolveDirectory(string path)
        {
            using (SafeFileHandle handle = CreateFileW(
                path, 0, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                IntPtr.Zero, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, IntPtr.Zero))
            {
                if (handle.IsInvalid) { throw new Win32Exception(Marshal.GetLastWin32Error()); }
                StringBuilder resolved = new StringBuilder(32768);
                uint length = GetFinalPathNameByHandleW(handle, resolved, (uint)resolved.Capacity, 0);
                if (length == 0) { throw new Win32Exception(Marshal.GetLastWin32Error()); }
                if (length >= resolved.Capacity) { throw new IOException("Resolved path is too long."); }
                return resolved.ToString().TrimEnd('\\');
            }
        }

        public static void SetTarget(string linkPath, string targetPath)
        {
            string substituteName = "\\??\\" + Path.GetFullPath(targetPath);
            byte[] substituteNameBytes = Encoding.Unicode.GetBytes(substituteName);
            if (substituteNameBytes.Length > ushort.MaxValue - HeaderLength) {
                throw new ArgumentException("Junction target path is too long.", "targetPath");
            }

            byte[] reparseBuffer = new byte[substituteNameBytes.Length + HeaderLength];
            WriteUInt32(reparseBuffer, 0, IO_REPARSE_TAG_MOUNT_POINT);
            WriteUInt16(reparseBuffer, 4, checked((ushort)(substituteNameBytes.Length + 12)));
            WriteUInt16(reparseBuffer, 8, 0);
            WriteUInt16(reparseBuffer, 10, checked((ushort)substituteNameBytes.Length));
            WriteUInt16(reparseBuffer, 12, checked((ushort)(substituteNameBytes.Length + 2)));
            WriteUInt16(reparseBuffer, 14, 0);
            Buffer.BlockCopy(substituteNameBytes, 0, reparseBuffer, 16, substituteNameBytes.Length);

            using (SafeFileHandle handle = CreateFileW(
                linkPath,
                GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                IntPtr.Zero,
                OPEN_EXISTING,
                FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT,
                IntPtr.Zero))
            {
                if (handle.IsInvalid) {
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                }

                int bytesReturned;
                if (!DeviceIoControl(
                    handle,
                    FSCTL_SET_REPARSE_POINT,
                    reparseBuffer,
                    reparseBuffer.Length,
                    IntPtr.Zero,
                    0,
                    out bytesReturned,
                    IntPtr.Zero))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                }
            }
        }

        private static void WriteUInt16(byte[] buffer, int offset, ushort value)
        {
            buffer[offset] = (byte)value;
            buffer[offset + 1] = (byte)(value >> 8);
        }

        private static void WriteUInt32(byte[] buffer, int offset, uint value)
        {
            buffer[offset] = (byte)value;
            buffer[offset + 1] = (byte)(value >> 8);
            buffer[offset + 2] = (byte)(value >> 16);
            buffer[offset + 3] = (byte)(value >> 24);
        }
    }
}
"@
}

function Set-JunctionTarget {
    param(
        [string]$LinkPath,
        [string]$TargetPath
    )

    Add-JunctionSupportType
    [CodexInstaller.JunctionV3]::SetTarget($LinkPath, $TargetPath)
}

function Test-IsJunction {
    param(
        [string]$Path
    )

    if (-not (Test-Path -LiteralPath $Path)) {
        return $false
    }

    $item = Get-Item -LiteralPath $Path -Force
    return ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -and $item.LinkType -eq "Junction"
}

function Ensure-Junction {
    param(
        [string]$LinkPath,
        [string]$TargetPath,
        [string]$InstallerOwnedTargetPrefix
    )

    if (-not (Test-Path -LiteralPath $LinkPath)) {
        New-Item -ItemType Junction -Path $LinkPath -Target $TargetPath | Out-Null
        return
    }

    $item = Get-Item -LiteralPath $LinkPath -Force
    if (Test-IsJunction -Path $LinkPath) {
        Add-JunctionSupportType
        $existingTarget = [CodexInstaller.JunctionV3]::ResolveDirectory($LinkPath)
        if (-not [string]::IsNullOrWhiteSpace($InstallerOwnedTargetPrefix)) {
            $ownedTargetPrefix = [CodexInstaller.JunctionV3]::ResolveDirectory($InstallerOwnedTargetPrefix) + "\"
            if (-not $existingTarget.StartsWith($ownedTargetPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
                throw "Refusing to retarget junction at $LinkPath because it is not managed by this installer."
            }
        }
        if ($existingTarget.Equals([CodexInstaller.JunctionV3]::ResolveDirectory($TargetPath), [System.StringComparison]::OrdinalIgnoreCase)) {
            return
        }

        # Keep the path itself in place and only retarget the junction. That
        # avoids a gap where current or the visible bin path disappears during
        # an update.
        Set-JunctionTarget -LinkPath $LinkPath -TargetPath $TargetPath
        return
    }

    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Refusing to replace non-junction reparse point at $LinkPath."
    }

    if ($item.PSIsContainer) {
        if ((Get-ChildItem -LiteralPath $LinkPath -Force | Select-Object -First 1) -ne $null) {
            throw "Refusing to replace non-empty directory at $LinkPath with a junction."
        }

        Remove-Item -LiteralPath $LinkPath -Force
        New-Item -ItemType Junction -Path $LinkPath -Target $TargetPath | Out-Null
        return
    }

    throw "Refusing to replace file at $LinkPath with a junction."
}

function Test-PackageContentsAreComplete {
    param(
        [string]$PackageDir
    )

    if (-not (Test-Path -LiteralPath $PackageDir -PathType Container)) {
        return $false
    }

    $expectedFiles = @(
        "codex-package.json",
        "bin\konex.exe",
        "bin\konex-code-mode-host.exe",
        "bin\konex-exec-server.exe",
        "codex-path\rg.exe",
        "codex-resources\codex-command-runner.exe",
        "codex-resources\codex-windows-sandbox-setup.exe"
    )
    foreach ($name in $expectedFiles) {
        if (-not (Test-Path -LiteralPath (Join-Path $PackageDir $name) -PathType Leaf)) {
            return $false
        }
    }

    return $true
}

function Test-ReleaseIsComplete {
    param(
        [string]$ReleaseDir,
        [string]$ExpectedVersion,
        [string]$ExpectedTarget
    )

    if (-not (Test-PackageContentsAreComplete -PackageDir $ReleaseDir)) {
        return $false
    }

    try {
        $metadataPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath((Join-Path $ReleaseDir "codex-package.json"))
        $metadata = [System.IO.File]::ReadAllText($metadataPath) | ConvertFrom-Json -ErrorAction Stop
        $metadataVersion = [string]$metadata.version
        $metadataTarget = [string]$metadata.target
        $metadataEntrypoint = [string]$metadata.entrypoint
    } catch {
        return $false
    }

    return (
        ((Split-Path -Leaf $ReleaseDir) -ceq "$ExpectedVersion-$ExpectedTarget") -and
        ($metadataVersion -ceq $ExpectedVersion) -and
        ($metadataTarget -ceq $ExpectedTarget) -and
        ($metadataEntrypoint -ceq "bin/konex.exe") -and
        ((Get-VersionFromBinary -KonexPath (Join-Path $ReleaseDir "bin\konex.exe")) -ceq $ExpectedVersion)
    )
}

function Test-VisibleKonexCommand {
    param(
        [string]$VisibleBinDir
    )

    $konexCommand = Join-Path $VisibleBinDir "konex.exe"
    & $konexCommand --version *> $null
    if ($LASTEXITCODE -ne 0) {
        throw "Installed Konex command failed verification: $konexCommand --version"
    }
}

function Update-VisibleKonexCommand {
    param(
        [string]$VisibleBinDir,
        [string]$CurrentDir,
        [string]$StandaloneRoot
    )

    $visibleParent = Split-Path -Parent $VisibleBinDir
    $currentBinDir = Join-Path $CurrentDir "bin"
    New-Item -ItemType Directory -Force -Path $visibleParent | Out-Null
    Ensure-Junction -LinkPath $VisibleBinDir -TargetPath $currentBinDir -InstallerOwnedTargetPrefix $StandaloneRoot
    Test-VisibleKonexCommand -VisibleBinDir $VisibleBinDir
}

if ($env:OS -ne "Windows_NT") {
    Write-Error "install.ps1 supports Windows only. Use install.sh on macOS or Linux."
    exit 1
}

if (-not [Environment]::Is64BitOperatingSystem) {
    Write-Error "Konex requires a 64-bit version of Windows."
    exit 1
}

$architecture = [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture
$target = $null
$platformLabel = $null
switch ($architecture) {
    "Arm64" {
        Write-Error "Konex install.ps1 supports Windows x64 only; Windows ARM64 is not supported."
        exit 1
    }
    "X64" {
        $target = "x86_64-pc-windows-msvc"
        $platformLabel = "Windows (x64)"
    }
    default {
        Write-Error "Unsupported architecture: $architecture"
        exit 1
    }
}

$stateRoot = if (-not [string]::IsNullOrWhiteSpace($env:KONEX_HOME)) {
    $env:KONEX_HOME
} elseif (-not [string]::IsNullOrWhiteSpace($env:CODEX_HOME)) {
    $env:CODEX_HOME
} else {
    Join-Path $env:USERPROFILE ".codex"
}
$stateRoot = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($stateRoot)
$daemonOnlyValue = if ([string]::IsNullOrWhiteSpace($env:KONEX_INSTALL_DAEMON_ONLY)) {
    $env:CODEX_INSTALL_DAEMON_ONLY
} else {
    $env:KONEX_INSTALL_DAEMON_ONLY
}
$daemonOnly = $daemonOnlyValue -eq "1"
$konexPackageRoot = Join-Path $stateRoot "packages\konex"
$standaloneRoot = Join-Path $konexPackageRoot $(if ($daemonOnly) { "app-server-daemon" } else { "standalone" })
$releasesDir = Join-Path $standaloneRoot "releases"
$currentDir = Join-Path $standaloneRoot "current"
$autoUpdateVersion = Join-Path $standaloneRoot "auto-update-version"
$lockPath = Join-Path $standaloneRoot "install.lock"

$defaultVisibleBinDir = Join-Path $env:LOCALAPPDATA "Programs\Konex\bin"
if (-not [string]::IsNullOrWhiteSpace($env:KONEX_INSTALL_DIR)) {
    $visibleBinDir = $env:KONEX_INSTALL_DIR
} elseif (-not [string]::IsNullOrWhiteSpace($env:CODEX_INSTALL_DIR)) {
    $visibleBinDir = $env:CODEX_INSTALL_DIR
} else {
    $visibleBinDir = $defaultVisibleBinDir
}
$visibleBinDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($visibleBinDir)

$currentVersion = Get-CurrentInstalledVersion -StandaloneCurrentDir $currentDir
$resolvedRelease = Resolve-Release
$resolvedVersion = $resolvedRelease.Version
$releaseName = "$resolvedVersion-$target"
$releaseDir = Join-Path $releasesDir $releaseName

if (-not [string]::IsNullOrWhiteSpace($currentVersion) -and $currentVersion -ne $resolvedVersion) {
    Write-Step "Updating Konex CLI from $currentVersion to $resolvedVersion"
} elseif (-not [string]::IsNullOrWhiteSpace($currentVersion)) {
    Write-Step "Updating Konex CLI"
} else {
    Write-Step "Installing Konex CLI"
}
Write-Step "Detected platform: $platformLabel"
Write-Step "Resolved version: $resolvedVersion"

$checksumAsset = "konex-package_" + "SHA256SUMS"
$assetSelection = Resolve-ReleaseAssetSelection -ResolvedRelease $resolvedRelease -Target $target
$packageAsset = $assetSelection.PackageAsset
$packageMetadata = $assetSelection.PackageMetadata
$checksumMetadata = $assetSelection.ChecksumMetadata
$tempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("konex-install-" + [System.Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $tempDir | Out-Null
$guardRejected = $false
$noOp = $false

try {
    Invoke-WithInstallLock -LockPath $lockPath -Script {
        $updaterRecord = Join-Path $stateRoot "konex\app-server-daemon\daemon-updater.pid"
        $oldUpdaterParent = $false
        if ($resolvedRelease.RequestedLatest -and -not $installIfLatest -and -not $installIfCurrent -and (Test-Path -LiteralPath $updaterRecord)) {
            $updaterPid = $null
            $updaterStartTime = $null
            try {
                $record = Get-Content -LiteralPath $updaterRecord -Raw | ConvertFrom-Json
                $updaterPid = [long]$record.pid
                $updaterStartTime = [string]$record.processStartTime
            } catch {
                # Empty or stale PID reservations must not block a manual install.
            }
            if ($null -ne $updaterPid -and $updaterPid -gt 0 -and -not [string]::IsNullOrEmpty($updaterStartTime)) {
                $updaterProcess = Get-Process -Id $updaterPid -ErrorAction SilentlyContinue
                if ($null -ne $updaterProcess -and $updaterStartTime -eq [string]$updaterProcess.StartTime.ToFileTimeUtc()) {
                    try {
                        $parentPid = (Get-CimInstance Win32_Process -Filter "ProcessId = $PID" -ErrorAction Stop).ParentProcessId
                        if ([long]$parentPid -le 0) { throw "Missing updater parent process." }
                    } catch {
                        try {
                            $parentPid = (Get-WmiObject Win32_Process -Filter "ProcessId = $PID" -ErrorAction Stop).ParentProcessId
                            if ([long]$parentPid -le 0) { throw "Missing updater parent process." }
                        } catch {
                            throw "Cannot verify whether the standalone installer was launched by an older updater."
                        }
                    }
                    $oldUpdaterParent = $updaterPid -eq $parentPid
                }
            }
        }
        if ($installIfLatest -or $installIfCurrent -or $oldUpdaterParent) {
            $previousRelease = if ($oldUpdaterParent -and (Test-Path -LiteralPath $autoUpdateVersion)) {
                [System.IO.File]::ReadAllText($autoUpdateVersion)
            } else {
                $updateFromRelease
            }
            Add-JunctionSupportType
            $currentTarget = if (Test-Path -LiteralPath $currentDir) { (Get-Item -LiteralPath $currentDir).Target } else { $null }
            if (-not $resolvedRelease.RequestedLatest -or [string]::IsNullOrEmpty($previousRelease) -or [string]::IsNullOrEmpty($currentTarget) -or
                -not (Test-Path -LiteralPath (Join-Path $releasesDir $previousRelease)) -or
                [CodexInstaller.JunctionV3]::ResolveDirectory($currentDir) -ne [CodexInstaller.JunctionV3]::ResolveDirectory((Join-Path $releasesDir $previousRelease))) {
                if ($installIfCurrent) { throw "Daemon selection changed; retry the update." }
                $script:guardRejected = $true
                return
            }
            # Explicit daemon updates may leave a local or pinned release.
            if (-not $installIfCurrent -and
                (-not (Test-Path -LiteralPath $autoUpdateVersion) -or
                [System.IO.File]::ReadAllText($autoUpdateVersion) -cne $previousRelease)) {
                $script:guardRejected = $true
                return
            }
        }
        if ($resolvedRelease.RequestedLatest -and -not $installIfCurrent) {
            $lockedVersion = Get-CurrentInstalledVersion -StandaloneCurrentDir $currentDir
            if (-not [string]::IsNullOrWhiteSpace($lockedVersion)) {
                if (-not (Test-StableReleaseVersion -Version $lockedVersion)) {
                    Write-WarningStep "Installed Konex version '$lockedVersion' is not a stable release; skipping latest update."
                    $script:noOp = $true
                    return
                }
                $lockedRelation = Compare-SemVer -Candidate $resolvedVersion -Current $lockedVersion
                if ($lockedRelation -lt 0) {
                    Write-WarningStep "Refusing to downgrade Konex CLI from $lockedVersion to latest release $resolvedVersion."
                    $script:noOp = $true
                    return
                }
                if ($lockedRelation -eq 0) {
                    Add-JunctionSupportType
                    $selectedTarget = if (Test-Path -LiteralPath $currentDir) {
                        [CodexInstaller.JunctionV3]::ResolveDirectory($currentDir)
                    } else {
                        $null
                    }
                    $expectedTarget = if (Test-Path -LiteralPath $releaseDir) {
                        [CodexInstaller.JunctionV3]::ResolveDirectory($releaseDir)
                    } else {
                        $null
                    }
                    $marker = if (Test-Path -LiteralPath $autoUpdateVersion -PathType Leaf) {
                        [System.IO.File]::ReadAllText($autoUpdateVersion)
                    } else {
                        $null
                    }
                    if ($null -ne $selectedTarget -and $null -ne $expectedTarget -and
                        $selectedTarget.Equals($expectedTarget, [System.StringComparison]::OrdinalIgnoreCase) -and
                        $marker -ceq $releaseName -and
                        (Test-ReleaseIsComplete -ReleaseDir $releaseDir -ExpectedVersion $resolvedVersion -ExpectedTarget $target)) {
                        Write-Step "Konex CLI $lockedVersion is already up to date"
                        $script:noOp = $true
                        if (-not $daemonOnly) {
                            Update-VisibleKonexCommand -VisibleBinDir $visibleBinDir -CurrentDir $currentDir -StandaloneRoot $standaloneRoot
                        }
                        return
                    }
                }
            }
        }
        Remove-StaleInstallArtifacts -ReleasesDir $releasesDir

        if (-not (Test-ReleaseIsComplete -ReleaseDir $releaseDir -ExpectedVersion $resolvedVersion -ExpectedTarget $target)) {
            if (Test-Path -LiteralPath $releaseDir) {
                if ($daemonOnly) { throw "Refusing to overwrite existing daemon release $releaseDir." }
                Write-WarningStep "Found incomplete existing release at $releaseDir. Reinstalling."
            }

            $archivePath = Join-Path $tempDir $packageAsset
            $checksumPath = Join-Path $tempDir $checksumAsset
            $stagingDir = Join-Path $releasesDir ".staging.$releaseName.$PID"

            Write-Step "Downloading Konex CLI"
            Invoke-ReleaseAssetDownload -Metadata $checksumMetadata -OutFile $checksumPath -ExpectedDigest $checksumMetadata.Sha256 -RequiredManifestAsset $packageAsset
            $expectedPackageDigest = Get-PackageArchiveDigest -ManifestPath $checksumPath -AssetName $packageAsset
            Invoke-ReleaseAssetDownload -Metadata $packageMetadata -OutFile $archivePath -ExpectedDigest $expectedPackageDigest

            New-Item -ItemType Directory -Force -Path $releasesDir | Out-Null
            if (Test-Path -LiteralPath $stagingDir) {
                Remove-Item -LiteralPath $stagingDir -Recurse -Force
            }
            New-Item -ItemType Directory -Force -Path $stagingDir | Out-Null
            tar -xf $archivePath -C $stagingDir
            if (-not (Test-PackageContentsAreComplete -PackageDir $stagingDir)) {
                throw "Downloaded Konex package archive did not contain the expected package layout."
            }

            if (Test-Path -LiteralPath $releaseDir) {
                Remove-Item -LiteralPath $releaseDir -Recurse -Force
            }
            Move-Item -LiteralPath $stagingDir -Destination $releaseDir
        }

        if (-not (Test-ReleaseIsComplete -ReleaseDir $releaseDir -ExpectedVersion $resolvedVersion -ExpectedTarget $target)) {
            throw "Installed Konex command did not report expected version $resolvedVersion."
        }

        New-Item -ItemType Directory -Force -Path $standaloneRoot | Out-Null
        if ($daemonOnly) {
            $installedKonex = Join-Path $releaseDir "bin\konex.exe"
            & $installedKonex app-server daemon pid-update-loop --check-package-ownership | Out-Null
            if ($LASTEXITCODE -ne 0) {
                throw "The production release does not support daemon-owned packages; the current selection was left unchanged."
            }
        }
        $previousDirectory = $null
        if ($daemonOnly) {
            Add-JunctionSupportType
            if (Test-Path -LiteralPath $currentDir) {
                $previousDirectory = [CodexInstaller.JunctionV3]::ResolveDirectory($currentDir)
            }
        }
        Ensure-Junction -LinkPath $currentDir -TargetPath $releaseDir -InstallerOwnedTargetPrefix $releasesDir
        if ($daemonOnly -and
            $previousDirectory -cne [CodexInstaller.JunctionV3]::ResolveDirectory($currentDir)) {
            try {
                $previousName = if ($null -eq $previousDirectory) { "" } else { Split-Path -Leaf $previousDirectory }
                $selectionId = [CodexInstaller.JunctionV3]::SelectionIdentity($currentDir)
                $history = Join-Path $standaloneRoot "selection-history"
                [System.IO.File]::WriteAllText("$history.tmp.$PID", "$releaseName`n$previousName`n$selectionId`n")
                Move-Item -LiteralPath "$history.tmp.$PID" -Destination $history -Force -ErrorAction Stop
            } catch {
                Write-WarningStep "Could not record daemon selection; pruning will be skipped."
            }
        }
        if ($resolvedRelease.RequestedLatest) {
            $tempMarker = "$autoUpdateVersion.tmp.$PID"
            [System.IO.File]::WriteAllText($tempMarker, $releaseName)
            Move-Item -LiteralPath $tempMarker -Destination $autoUpdateVersion -Force
        } else {
            if (Test-Path -LiteralPath $autoUpdateVersion) {
                Remove-Item -LiteralPath $autoUpdateVersion -Force -ErrorAction Stop
            }
        }

        if ($daemonOnly) { return }
        Update-VisibleKonexCommand -VisibleBinDir $visibleBinDir -CurrentDir $currentDir -StandaloneRoot $standaloneRoot
    }
} finally {
    Remove-Item -Recurse -Force $tempDir -ErrorAction SilentlyContinue
}
if ($guardRejected -or $daemonOnly) { return }

$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not (Path-Contains -PathValue $userPath -Entry $visibleBinDir)) {
    if ([string]::IsNullOrWhiteSpace($userPath)) {
        $newUserPath = $visibleBinDir
    } else {
        $newUserPath = "$visibleBinDir;$userPath"
    }

    [Environment]::SetEnvironmentVariable("Path", $newUserPath, "User")
    Write-Step "PATH updated for future PowerShell sessions."
} elseif (Path-Contains -PathValue $env:Path -Entry $visibleBinDir) {
    Write-Step "$visibleBinDir is already on PATH."
} else {
    Write-Step "PATH is already configured for future PowerShell sessions."
}

if (-not (Path-Contains -PathValue $env:Path -Entry $visibleBinDir)) {
    if ([string]::IsNullOrWhiteSpace($env:Path)) {
        $env:Path = $visibleBinDir
    } else {
        $env:Path = "$visibleBinDir;$env:Path"
    }
}

if ($noOp) { return }
Write-Step "Current PowerShell session: konex"
Write-Step "Future PowerShell windows: open a new PowerShell window and run: konex"
Write-Host "Konex CLI $resolvedVersion installed successfully."

$konexCommand = Join-Path $visibleBinDir "konex.exe"
if (Prompt-YesNo "Start Konex now?") {
    Write-Step "Launching Konex"
    & $konexCommand
}
