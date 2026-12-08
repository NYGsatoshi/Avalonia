using System;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.ApplicationLifetimes;
using Avalonia.Input;
using Avalonia.Media;
using Avalonia.Themes.Fluent;
using Avalonia.Threading;

public sealed class ProbeApp : Application
{
    public static string Expected = "";
    private static readonly DataFormat<byte[]> Custom = DataFormat.CreateBytesApplicationFormat("example");

    public override void Initialize() => Styles.Add(new FluentTheme());

    public override void OnFrameworkInitializationCompleted()
    {
        if (ApplicationLifetime is not IClassicDesktopStyleApplicationLifetime lifetime)
            throw new InvalidOperationException("The probe requires a desktop lifetime");
        var target = new Border
        {
            Background = Brushes.DarkSlateBlue,
            Child = new TextBlock { Text = "Drop target" }
        };
        var window = new Window
        {
            Title = "Avalonia 22887 Drop Target",
            Width = 420,
            Height = 300,
            Content = target
        };
        DragDrop.SetAllowDrop(target, true);
        DragDrop.AddDragEnterHandler(target, (_, e) =>
        {
            e.DragEffects = e.DataTransfer.Contains(DataFormat.Text) &&
                e.DataTransfer.Contains(Custom) ? DragDropEffects.Copy : DragDropEffects.None;
            Console.WriteLine($"DRAG_ENTER {e.DragEffects}");
            e.Handled = true;
        });
        DragDrop.AddDragOverHandler(target, (_, e) =>
        {
            e.DragEffects = e.DataTransfer.Contains(DataFormat.Text) &&
                e.DataTransfer.Contains(Custom) ? DragDropEffects.Copy : DragDropEffects.None;
            e.Handled = true;
        });
        DragDrop.AddDropHandler(target, async (_, e) =>
        {
            try
            {
                // Read synchronously while the cross-process offer is live.
                var text = e.DataTransfer.TryGetText();
                var bytes = e.DataTransfer.TryGetValue(Custom);
                if (text != Expected)
                    throw new InvalidOperationException($"Drop text mismatch; expected [{Expected}], actual [{text}]");
                if (bytes is null || !bytes.SequenceEqual(new byte[] { 0, 1, 128, 255 }))
                    throw new InvalidOperationException("Drop custom binary data mismatch");
                Console.WriteLine($"DROP_TEXT_BASE64 {Convert.ToBase64String(Encoding.UTF8.GetBytes(text))}");
                Console.WriteLine($"DROP_CUSTOM_HEX {Convert.ToHexString(bytes)}");
                e.DragEffects = DragDropEffects.Copy;
                e.Handled = true;
                // Give the Wayland thread time to deliver wl_data_offer.finish
                // before shutting down the test window.
                await Task.Delay(500);
                Console.WriteLine("DROP_PASS");
                lifetime.Shutdown(0);
            }
            catch (Exception error)
            {
                Console.Error.WriteLine(error);
                e.DragEffects = DragDropEffects.None;
                e.Handled = true;
                lifetime.Shutdown(1);
            }
        });
        window.Opened += (_, _) => Console.WriteLine("TARGET_READY");
        DispatcherTimer.RunOnce(() =>
        {
            Console.Error.WriteLine("Timed out waiting for a real drop");
            lifetime.Shutdown(1);
        }, TimeSpan.FromSeconds(35));
        lifetime.MainWindow = window;
        base.OnFrameworkInitializationCompleted();
    }
}

internal static class Program
{
    [STAThread]
    public static int Main(string[] args)
    {
        if (args.Length != 1)
            throw new ArgumentException("Expected drop text");
        ProbeApp.Expected = args[0];
        return AppBuilder.Configure<ProbeApp>()
            .UsePlatformDetect()
            .UseWayland()
            .With(new WaylandPlatformOptions { AppId = "avalonia-22887-drop-target", EnableReconnects = false })
            .StartWithClassicDesktopLifetime(Array.Empty<string>());
    }
}
