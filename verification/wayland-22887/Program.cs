using System;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.ApplicationLifetimes;
using Avalonia.Input;
using Avalonia.Input.Platform;
using Avalonia.Themes.Fluent;

public sealed class ProbeApp : Application
{
    public static string Expected = "";
    public override void Initialize() => Styles.Add(new FluentTheme());

    public override void OnFrameworkInitializationCompleted()
    {
        if (ApplicationLifetime is not IClassicDesktopStyleApplicationLifetime lifetime)
            throw new InvalidOperationException("The clipboard probe requires the desktop application lifetime.");
        var textBox = new TextBox();
        var window = new Window { Title = "Wayland Clipboard Probe", Width = 420, Height = 180, Content = textBox };
        lifetime.MainWindow = window;
        window.Opened += async (_, _) =>
        {
            try
            {
                var clipboard = window.Clipboard ?? throw new InvalidOperationException("No clipboard");
                var deadline = DateTime.UtcNow.AddSeconds(15);
                while (!(await clipboard.GetDataFormatsAsync()).Contains(DataFormat.Text))
                {
                    if (DateTime.UtcNow >= deadline)
                        throw new TimeoutException("No text offer received");
                    await Task.Delay(100);
                }
                var actual = await clipboard.TryGetTextAsync();
                Console.WriteLine($"Clipboard: [{actual}]");
                if (actual != Expected)
                    throw new InvalidOperationException($"Clipboard mismatch; expected [{Expected}]");

                textBox.Paste();
                deadline = DateTime.UtcNow.AddSeconds(10);
                while (string.IsNullOrEmpty(textBox.Text) && DateTime.UtcNow < deadline)
                    await Task.Delay(50);
                Console.WriteLine($"TextBox: [{textBox.Text}]");
                if (textBox.Text != Expected)
                    throw new InvalidOperationException($"TextBox mismatch; expected [{Expected}]");

                Console.WriteLine("PROBE_PASS");
                lifetime.Shutdown(0);
            }
            catch (Exception error)
            {
                Console.Error.WriteLine(error);
                lifetime.Shutdown(1);
            }
        };
        base.OnFrameworkInitializationCompleted();
    }
}

internal static class Program
{
    [STAThread]
    public static int Main(string[] args)
    {
        if (args.Length != 1)
            throw new ArgumentException("Expected one exact clipboard value");
        ProbeApp.Expected = args[0];
        return AppBuilder.Configure<ProbeApp>()
            .UsePlatformDetect()
            .UseWayland()
            .With(new WaylandPlatformOptions { AppId = "wayland-clipboard-probe", EnableReconnects = false })
            .StartWithClassicDesktopLifetime(Array.Empty<string>());
    }
}
