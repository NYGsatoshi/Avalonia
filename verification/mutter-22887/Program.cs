using System;
using System.Linq;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.ApplicationLifetimes;
using Avalonia.Input;
using Avalonia.Input.Platform;
using Avalonia.Themes.Fluent;

public sealed class ProbeApp : Application
{
    public static string? Expected;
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
                // The controller releases this gate only after Mutter confirms
                // focus on this particular probe window.
                var gate = Environment.GetEnvironmentVariable("MUTTER_PROBE_GATE")
                    ?? throw new InvalidOperationException("Missing compositor focus gate");
                var focusDeadline = DateTime.UtcNow.AddSeconds(25);
                while (!File.Exists(gate))
                {
                    if (DateTime.UtcNow >= focusDeadline)
                        throw new TimeoutException("Compositor focus was not acknowledged");
                    await Task.Delay(50);
                }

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
                Console.WriteLine($"CLIPBOARD_BASE64 {Convert.ToBase64String(Encoding.UTF8.GetBytes(actual ?? string.Empty))}");
                if (string.IsNullOrEmpty(actual) || (Expected is not null && actual != Expected))
                    throw new InvalidOperationException($"Clipboard mismatch; expected [{Expected}]");

                textBox.Paste();
                deadline = DateTime.UtcNow.AddSeconds(10);
                while (string.IsNullOrEmpty(textBox.Text) && DateTime.UtcNow < deadline)
                    await Task.Delay(50);
                Console.WriteLine($"TextBox: [{textBox.Text}]");
                Console.WriteLine($"TEXTBOX_BASE64 {Convert.ToBase64String(Encoding.UTF8.GetBytes(textBox.Text ?? string.Empty))}");
                if (textBox.Text != actual)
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
        ProbeApp.Expected = args[0] == "--observe" ? null : args[0];
        return AppBuilder.Configure<ProbeApp>()
            .UsePlatformDetect()
            .UseWayland()
            .With(new WaylandPlatformOptions { AppId = "wayland-clipboard-probe", EnableReconnects = false })
            .StartWithClassicDesktopLifetime(Array.Empty<string>());
    }
}
