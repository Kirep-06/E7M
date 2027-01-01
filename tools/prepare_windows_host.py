"""Adapt the pinned MFAAvalonia source checkout before publishing the Windows bundle."""

import subprocess
from pathlib import Path
from shutil import copyfile
from sys import argv


def replace(source: str, old: str, new: str, count: int = 1) -> str:
    if source.count(old) != count:
        raise ValueError(f"Unexpected MFAAvalonia source for {old!r}")
    return source.replace(old, new)


def prepare(root: Path) -> None:
    # CI checks out the pinned host. Also support extracted source archives.
    revision = "8646e0c34fa1fc52cd32505bc2020bae7da9d76a"
    if (root / ".git").exists():
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        if head != revision:
            raise ValueError(f"Expected MFAAvalonia v2.16.6 ({revision}), got {head}")

    patches = Path(__file__).resolve().parent / "patches"
    for name in (
        "mfa-hourly-timer.patch",
        "mfa-history-logs.patch",
        "mfa-host-wait.patch",
        "mfa-cli-adb.patch",
        "mfa-login-queue.patch",
        "mfa-mumu-dedup.patch",
        "mfa-anno.patch",
    ):
        subprocess.run(["git", "apply", "--no-index", str(patches / name)], cwd=root, check=True)

    # Match Android's server selector without renaming other resource settings.
    localization = root / "MFAAvalonia/Assets/Localization"
    for suffix, old, new in (
        ("", "资源类型", "服务器"),
        (".zh-Hant", "資源類型", "伺服器"),
        (".en-US", "Resources Type", "Server"),
        (".ja-JP", "リソース種別", "サーバー"),
        (".ko-KR", "리소스 유형", "서버"),
    ):
        path = localization / f"Strings{suffix}.resx"
        source = path.read_text(encoding="utf-8")
        key = '<data name="ResourceOption" xml:space="preserve">'
        before, separator, after = source.partition(key)
        if not separator or not after.lstrip().startswith(f"<value>{old}</value>"):
            raise ValueError(f"Unexpected ResourceOption in {path}")
        path.write_text(before + separator + after.replace(old, new, 1), encoding="utf-8")

    # The desktop apphost and Avalonia's embedded fallback share this icon.
    copyfile(Path(__file__).with_name("E7M.ico"), root / "MFAAvalonia/Assets/logo.ico")
    helper = root / "MFAAvalonia/Helper"
    # MFA can load the interface before the settings singleton exists. Reuse
    # its About loader on first construction without resolving the singleton recursively.
    processor = root / "MFAAvalonia/Extensions/MaaFW/MaaProcessor.cs"
    code = replace(
        processor.read_text(encoding="utf-8"),
        "_ = LoadContactAndDescriptionAsync(value);",
        """if (Instances.IsResolved<SettingsViewModel>())
                    _ = LoadContactAndDescriptionAsync(value, Instances.SettingsViewModel);""",
    )
    processor.write_text(
        replace(
            code,
            """async private static Task LoadContactAndDescriptionAsync(MaaInterface maaInterface)
    {
        var projectDir = AppPaths.DataRoot;

        if (!Instances.IsResolved<SettingsViewModel>())
        {
            return;
        }

        var settingsViewModel = Instances.SettingsViewModel;""",
            """internal static async Task LoadContactAndDescriptionAsync(
        MaaInterface maaInterface, SettingsViewModel settingsViewModel)
    {
        var projectDir = AppPaths.DataRoot;""",
        ),
        encoding="utf-8",
    )
    view_model = root / "MFAAvalonia/ViewModels/Pages/SettingsViewModel.cs"
    view_model.write_text(
        replace(
            view_model.read_text(encoding="utf-8"),
            "ApplyInterfaceMetadata(MaaProcessor.Interface);",
            """ApplyInterfaceMetadata(MaaProcessor.Interface);
        if (MaaProcessor.Interface is { } current)
            _ = MaaProcessor.LoadContactAndDescriptionAsync(current, this);""",
        ),
        encoding="utf-8",
    )

    # Include the Go Agent's log only when the user selects custom logs.
    exporter = helper / "FileLogExporter.cs"
    code = replace(
        exporter.read_text(encoding="utf-8"),
        "if (options.IncludeCustomLog)\n        {",
        """if (options.IncludeCustomLog)
        {
            var goLog = Path.Combine(debugDir, "go-service.log");
            if (File.Exists(goLog))
                candidateFiles.Add(goLog);
""",
    )
    # Without a framework log MFA falls back to all .log files under debug.
    exporter.write_text(
        replace(
            code,
            '&& !fileName.StartsWith("custom.log", StringComparison.OrdinalIgnoreCase)',
            '''&& !fileName.Equals("go-service.log", StringComparison.OrdinalIgnoreCase)
                   && !fileName.StartsWith("custom.log", StringComparison.OrdinalIgnoreCase)''',
        ),
        encoding="utf-8",
    )

    urls = helper / "MFAUrls.cs"
    urls.write_text(
        replace(
            urls.read_text(encoding="utf-8"),
            "https://mirrorchyan.com?rid=MFAAvalonia&source=mfaa-software",
            "https://mirrorchyan.com/zh/projects?rid=E7M&source=e7m_win",
        ),
        encoding="utf-8",
    )

    checker = helper / "VersionChecker.cs"
    code = replace(checker.read_text(encoding="utf-8"), 'string userAgent = "MFA"', 'string userAgent = "e7m_win"')
    code = replace(
        code,
        'GetDownloadUrlFromMirror("v0.0.0", "MFAAvalonia", CDK()',
        'GetDownloadUrlFromMirror("v0.0.0", "E7M", CDK()',
    )
    # GitHub Releases also carry source archives and an Android APK.
    code = replace(
        code,
        ": orderedAssets.FirstOrDefault(a => a.Url != null);",
        """: orderedAssets.FirstOrDefault(a =>
                            a.Url != null
                            && a.Name?.EndsWith(".zip", StringComparison.OrdinalIgnoreCase) == true
                            && GetAssetPriority(a.Name, osPlatform, osFamily, cpuArch) > 0);""",
    )
    # Preserve E7M v1.3.4's policy (tools/mfaavalonia-build.patch) for every caller, including queued updates.
    for signature in (
        "public static async Task CheckForMFAUpdatesAsync(bool isGithub = true)",
        "public async static Task UpdateMFA(bool isGithub, bool noDialog = false)",
        "public async static Task UpdateMaaFw()",
    ):
        start = code.index(signature + "\n    {")
        end = code.index("\n    }", start) + len("\n    }")
        code = replace(
            code,
            code[start:end],
            signature.replace("async ", "")
            + """
    {
        LoggerHelper.Info("请使用 E7M 整包资源更新。");
        return Task.CompletedTask;
    }""",
        )
    checker.write_text(code, encoding="utf-8")

    # GlobalConfigPath is the parent of ConfigDirectory. Keep both legacy schedules and profiles untouched.
    paths = helper / "AppPaths.cs"
    paths.write_text(
        replace(
            paths.read_text(encoding="utf-8"),
            'Path.Combine(InstallRoot, "config")',
            'Path.Combine(InstallRoot, "E7M-v2", "config")',
            count=3,
        ),
        encoding="utf-8",
    )
    config = root / "MFAAvalonia/Configuration/ConfigurationManager.cs"
    code = replace(
        config.read_text(encoding="utf-8"),
        "var initial = new Dictionary<string, object>();",
        """var initial = new Dictionary<string, object>();
            var legacy = Path.Combine(AppPaths.InstallRoot, "config", "config.json");
            if (File.Exists(legacy))
            {
                var old = JsonHelper.LoadJson<Dictionary<string, object>?>(legacy, null);
                if (old != null)
                {
                    foreach (var key in new[] { ConfigurationKeys.CurrentLanguage, ConfigurationKeys.BaseTheme,
                                 ConfigurationKeys.DownloadCDK })
                        if (old.TryGetValue(key, out var text) && text is string)
                            initial[key] = text;
                    if (old.TryGetValue(ConfigurationKeys.DownloadSourceIndex, out var source)
                        && int.TryParse(source?.ToString(), out var index) && index is 0 or 1)
                        initial[ConfigurationKeys.DownloadSourceIndex] = index;
                }
            }""",
    )
    config.write_text(code, encoding="utf-8")

    # A legacy opt-out must survive both early telemetry initialization and later settings changes.
    telemetry = helper / "TelemetryService.cs"
    telemetry.write_text(
        replace(
            telemetry.read_text(encoding="utf-8"),
            'var path = Path.Combine(dataRoot, "appsettings.json");',
            """var path = AppPaths.GlobalConfigPath;
            if (!File.Exists(path)) path = Path.Combine(dataRoot, "appsettings.json");""",
        ),
        encoding="utf-8",
    )
    settings = root / "MFAAvalonia/Configuration/GlobalConfiguration.cs"
    settings.write_text(
        replace(
            settings.read_text(encoding="utf-8"),
            'File.WriteAllText(configPath, "{}");',
            """var oldPath = Path.Combine(AppPaths.InstallRoot, "appsettings.json");
                var initial = new Dictionary<string, string>();
                if (File.Exists(oldPath))
                {
                    var old = JsonHelper.LoadJson<Dictionary<string, string>?>(oldPath, null);
                    if (old?.TryGetValue(ConfigurationKeys.HelpImproveSoftware, out var value) == true
                        && bool.TryParse(value, out var enabled))
                        initial[ConfigurationKeys.HelpImproveSoftware] = enabled.ToString();
                }
                File.WriteAllText(configPath, JsonSerializer.Serialize(initial));""",
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    prepare(Path(argv[1]))
