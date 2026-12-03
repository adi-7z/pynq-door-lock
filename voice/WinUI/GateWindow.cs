using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.UI.Text;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Windows.Graphics;

namespace VoiceGate;

public sealed class GateWindow : Window
{
	private readonly StackPanel panel = new StackPanel
	{
		Spacing = 9.0,
		MaxWidth = 376.0,
		Margin = new Thickness(20, 12, 20, 14)
	};

	private readonly TextBlock status = new TextBlock
	{
		TextWrapping = TextWrapping.Wrap
	};

	private readonly CancellationTokenSource lifetime = new CancellationTokenSource();

	private string[] names = Array.Empty<string>();

	private string[] devices = Array.Empty<string>();

	private string? microphone;

	private bool busy;
    private System.Collections.Generic.Dictionary<string,string> prompts = new();

	public GateWindow()
	{
		base.Title = "Door Lock"; if (AppWindow.Presenter is Microsoft.UI.Windowing.OverlappedPresenter presenter) { presenter.IsResizable = false; presenter.IsMaximizable = false; }
		AppWindow.SetIcon(Path.Combine(AppContext.BaseDirectory, "Door.ico"));
        var dark = Windows.UI.Color.FromArgb(255, 32, 33, 35);
        var bar = AppWindow.TitleBar;
        bar.BackgroundColor = bar.ButtonBackgroundColor = bar.InactiveBackgroundColor = bar.ButtonInactiveBackgroundColor = dark;
        bar.ForegroundColor = bar.ButtonForegroundColor = Microsoft.UI.Colors.White;
        bar.ButtonHoverBackgroundColor = Windows.UI.Color.FromArgb(255, 61, 63, 67);
		base.SystemBackdrop = new MicaBackdrop();
		base.Content = new ScrollViewer
		{
			Background = new SolidColorBrush(dark), RequestedTheme = ElementTheme.Dark, Content = panel
		};
		base.Closed += delegate
		{
			lifetime.Cancel();
		};
		panel.Loaded += async delegate
		{
			await Home();
		};
	}

	private void Screen(string title)
	{
		var scale = panel.XamlRoot?.RasterizationScale ?? 1;
        int height = title switch { "Profiles" => Math.Min(410, 150 + 42 * names.Length), "Unlocked" => 160, "New profile" => 650, _ => 475 };
        AppWindow.ResizeClient(new SizeInt32((int)Math.Ceiling(360 * scale), (int)Math.Ceiling(height * scale)));
        panel.Children.Clear();
		panel.Children.Add(new TextBlock
		{
			Text = title,
			FontSize = 25.0,
			FontWeight = FontWeights.SemiBold
		});
		status.Text = "";
	}

	private Button Button(string title, Action click, bool accent = false)
	{
		Button button = new Button
		{
			Content = title,
			HorizontalAlignment = HorizontalAlignment.Stretch
		};
		if (accent)
		{
			button.Style = (Style)Application.Current.Resources["AccentButtonStyle"];
		}
		button.Click += delegate
		{
			click();
		};
		return button;
	}

	private async Task Home()
	{
		Screen("Profiles");
		panel.Children.Add(status);
		try
		{
			JsonElement jsonElement = await Request(new
			{
				action = "list"
			});
			prompts = jsonElement.GetProperty("prompts").Deserialize<System.Collections.Generic.Dictionary<string,string>>()!;
            names = jsonElement.GetProperty("names").Deserialize<string[]>();
			devices = jsonElement.GetProperty("devices").Deserialize<string[]>();
			AppWindow.ResizeClient(new SizeInt32((int)(360 * panel.XamlRoot.RasterizationScale), (int)(Math.Min(410,150+42*names.Length)*panel.XamlRoot.RasterizationScale))); var heading = panel.Children[0];
            panel.Children.RemoveAt(0);
            var header = new Grid();
            header.Children.Add(heading);
            var edit = Button("Edit", async () => await AuthorizeEdit());
            edit.HorizontalAlignment = HorizontalAlignment.Right;
            header.Children.Add(edit);
            panel.Children.Insert(0,header);
            string[] array = names;
			foreach (string name in array)
			{
				var profileButton = Button(name, () => Form(name));
                profileButton.Content = ProfileLabel(name);
                profileButton.HorizontalContentAlignment = HorizontalAlignment.Stretch;
                Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(profileButton, name);
                panel.Children.Add(profileButton);
			}
			panel.Children.Add(Button("New profile", delegate
			{
				Form(null);
			}, names.Length == 0));
		}
		catch (Exception ex)
		{
			if (!lifetime.IsCancellationRequested)
			{
				status.Text = ex.Message;
			}
		}
	}

    private static Grid ProfileLabel(string name)
    {
        uint[] palette = { 0xA2D9D0, 0xE5B7DA, 0xB1C8F3, 0xF0C593, 0xB9D99B, 0xCCBCF0 };
        uint hash = 2166136261;
        foreach (char ch in name) hash = unchecked((hash ^ ch) * 16777619);
        uint rgb = palette[hash % palette.Length];
        var words = name.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries);
        string Initial(string word) => System.Globalization.StringInfo.GetNextTextElement(word).ToUpperInvariant();
        var initials = Initial(words[0]) + (words.Length > 1 ? Initial(words[^1]) : "");
        var label = new Grid { ColumnSpacing = 9 };
        label.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        label.ColumnDefinitions.Add(new ColumnDefinition());
        label.Children.Add(new Border { Width = 24, Height = 24, CornerRadius = new CornerRadius(12),
            Background = new SolidColorBrush(Windows.UI.Color.FromArgb(255,(byte)(rgb >> 16),(byte)(rgb >> 8),(byte)rgb)),
            Child = new TextBlock { Text = initials, FontSize = 11, FontWeight = FontWeights.SemiBold,
                Foreground = new SolidColorBrush(Microsoft.UI.Colors.Black),
                HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center } });
        var text = new TextBlock { Text = name, VerticalAlignment = VerticalAlignment.Center,
            TextTrimming = TextTrimming.CharacterEllipsis };
        Grid.SetColumn(text,1);
        label.Children.Add(text);
        return label;
    }

    private async Task AuthorizeEdit()
    {
        var view = (ScrollViewer)Content;
        view.IsEnabled = false;
        try
        {
            var system = Environment.SystemDirectory;
            using var approval = Process.Start(new ProcessStartInfo(Path.Combine(system,"cmd.exe"), "/d /c exit 0")
            {
                UseShellExecute = true, Verb = "runas", WorkingDirectory = system,
                WindowStyle = ProcessWindowStyle.Hidden
            }) ?? throw new IOException("Administrator approval unavailable.");
            await approval.WaitForExitAsync();
            if (approval.ExitCode == 0) EditProfiles(names.ToList());
        }
        catch (System.ComponentModel.Win32Exception ex) when (ex.NativeErrorCode == 1223)
        { status.Text = "Edit cancelled."; }
        catch (Exception ex) { status.Text = ex.Message; }
        finally { view.IsEnabled = true; }
    }

    private void EditProfiles(System.Collections.Generic.List<string> order)
    {
        Screen("Edit profiles");
        foreach (var profile in order)
        {
            var row = new Grid { ColumnSpacing = 4 };
            row.ColumnDefinitions.Add(new ColumnDefinition());
            for (int i=0;i<3;i++) row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.Children.Add(ProfileLabel(profile));
            int index = order.IndexOf(profile);
            void Move(int to) { order.RemoveAt(index); order.Insert(to,profile); EditProfiles(order); }
            var up = Button("↑", () => Move(index-1));
            var down = Button("↓", () => Move(index+1));
            up.IsEnabled = index>0; down.IsEnabled = index+1<order.Count;
            var remove = Button("Remove", () => { order.RemoveAt(index); EditProfiles(order); });
            int col=1;
            foreach (var control in new[]{up,down,remove}) { Grid.SetColumn(control,col++); row.Children.Add(control); }
            panel.Children.Add(row);
            panel.Children.Add(Button("Edit spoken answer", async () =>
            {
                var prompt = new TextBox { Header="Prompt", MaxLength=100, Text=prompts.GetValueOrDefault(profile,"") };
                var answer = new TextBox { Header="New spoken answer", MaxLength=100 };
                var fields = new StackPanel { Spacing=8 };
                fields.Children.Add(prompt); fields.Children.Add(answer);
                var dialog = new ContentDialog { Title=profile, Content=fields, XamlRoot=panel.XamlRoot,
                    PrimaryButtonText="Save answer", CloseButtonText="Cancel" };
                if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
                try { await Request(new {action="challenge",name=profile,prompt=prompt.Text,answer=answer.Text});
                    prompts[profile]=prompt.Text.Trim(); status.Text="Spoken answer saved."; }
                catch(Exception ex) { status.Text=ex.Message; }
            }));
        }
        panel.Children.Add(Button("Save changes", async () =>
        {
            var view = (ScrollViewer)Content;
            view.IsEnabled = false;
            try { await Request(new {action="manage", original=names, ordered=order}); await Home(); }
            catch(Exception ex) { status.Text=ex.Message; }
            finally { view.IsEnabled=true; }
        }, true));
        panel.Children.Add(Button("Cancel", async () => await Home()));
        panel.Children.Add(status);
    }

	private void Form(string? selected)
	{
		bool create = selected == null;
		Screen(create ? "New profile" : selected);
		TextBox name = new TextBox
		{
			Header = "Profile name",
			MaxLength = 48
		};
		var prompt = new TextBox { Header="Security question", MaxLength=100 };
        var answer = new TextBox { Header="Spoken answer", MaxLength=100 };
        if (create)
		{
			panel.Children.Add(name); panel.Children.Add(prompt); panel.Children.Add(answer);
		}
		if (!create) panel.Children.Add(new TextBlock { Text=prompts.GetValueOrDefault(selected!, "Set a spoken answer in Edit."), TextWrapping=TextWrapping.Wrap });
        panel.Children.Add(new TextBlock { Text = create ? "Choose PIN" : "PIN" });
        var display = new Grid();
        var pin = new PasswordBox { MaxLength = 8, Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent),
            PasswordRevealMode = PasswordRevealMode.Hidden };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(pin, "PIN");
        display.Children.Add(pin);
        panel.Children.Add(display);
        var pad = new Grid { RowSpacing = 5, ColumnSpacing = 6, HorizontalAlignment = HorizontalAlignment.Center };
        for (int i = 0; i < 2; i++) { pad.RowDefinitions.Add(new RowDefinition()); pad.ColumnDefinitions.Add(new ColumnDefinition()); }
        foreach (char digit in "0123")
        {
            var key = Button(digit.ToString(), () => { if (pin.Password.Length < 8) pin.Password += digit; });
            key.Width = 86; key.Height = 38; key.FontSize = 19;
            Grid.SetRow(key,(digit-'0')/2); Grid.SetColumn(key,(digit-'0')%2);
            pad.Children.Add(key);
        }
        panel.Children.Add(pad);
        var erase = Button("Backspace", () => { if (pin.Password.Length > 0) pin.Password = pin.Password[..^1]; });
        erase.HorizontalAlignment = HorizontalAlignment.Center;
        panel.Children.Add(erase);
        ComboBox mic = new ComboBox
		{
			Header = "Microphone",
			ItemsSource = devices,
			HorizontalAlignment = HorizontalAlignment.Stretch
		};
		mic.SelectedIndex = Math.Max(0, Array.IndexOf<string>(devices, microphone));
		panel.Children.Add(mic);
		ProgressBar meter = new ProgressBar
		{
			Maximum = 80.0
		};
		panel.Children.Add(meter);
		Button submit = Button(create ? "Record & save" : "Sign in", delegate
		{
		}, accent: true);
		Button item = Button("Back", async delegate
		{
			await Home();
		});
		panel.Children.Add(submit);
		panel.Children.Add(item);
		panel.Children.Add(status);
		pin.PasswordChanged += delegate
		{
			Validate();
		};
		prompt.TextChanged += (_,_) => Validate();
        answer.TextChanged += (_,_) => Validate();
        name.TextChanged += delegate
		{
			Validate();
		};
		mic.SelectionChanged += delegate
		{
			Validate();
		};
		Validate();
		if (devices.Length == 0)
		{
			status.Text = "Connect a microphone, then reopen this profile.";
		}
		submit.Click += async delegate
		{
			if (busy)
			{
				return;
			}
			busy = true;
			microphone = (string)mic.SelectedItem;
			string profileName = selected ?? name.Text.Trim();
			((ScrollViewer)base.Content).IsEnabled = false;
			status.Text = "Opening microphone…";
			int ticks = 0;
			try
			{
				await Request(new
				{
					action = (create ? "create" : "login"),
					name = profileName,
					pin = pin.Password,
					prompt = prompt.Text, answer = answer.Text, device = microphone
				}, delegate(double level)
				{
					meter.Value = Math.Clamp(level + 80.0, 0.0, 80.0);
					ticks++;
					status.Text = ((ticks >= 50) ? "Checking recording…" : $"Recording · {5 - (ticks - 1) / 10}s");
				});
				if (create)
				{
					await Home();
					status.Text = "Profile saved.";
				}
				else
				{
					Screen("Unlocked");
					panel.Children.Add(new TextBlock
					{
						Text = profileName,
						FontSize = 18.0
					});
					panel.Children.Add(Button("Lock", async delegate
					{
						await Home();
					}, accent: true));
				}
			}
			catch (Exception ex)
			{
				if (!lifetime.IsCancellationRequested)
				{
					status.Text = ex.Message;
				}
			}
			finally
			{
				if (!lifetime.IsCancellationRequested)
				{
					busy = false;
					pin.Password = "";
					meter.Value = 0.0;
					((ScrollViewer)base.Content).IsEnabled = true;
					Validate();
				}
			}
		};
		void Validate()
		{
			submit.IsEnabled = !busy && mic.SelectedItem != null && (!create || (name.Text.Trim().Length > 0 && prompt.Text.Trim().Length > 0 && answer.Text.Trim().Length > 0)) && pin.Password.Length is >= 1 and <= 8 && pin.Password.All((char ch) => ch >= '0' && ch <= '3');
		}
	}

	private async Task<JsonElement> Request(object request, Action<double>? meter = null)
	{
		var bundled = Path.Combine(AppContext.BaseDirectory, "engine", "python.exe");
        DirectoryInfo directoryInfo = new DirectoryInfo(File.Exists(bundled) ? Path.GetDirectoryName(bundled)! : AppContext.BaseDirectory);
		while (directoryInfo != null && !File.Exists(Path.Combine(directoryInfo.FullName, "profiles.py")))
		{
			directoryInfo = directoryInfo.Parent;
		}
		if (directoryInfo?.Parent == null)
		{
			throw new IOException("Voice engine missing.");
		}
		ProcessStartInfo processStartInfo = new ProcessStartInfo(File.Exists(bundled) ? bundled : Path.Combine(directoryInfo.Parent.FullName, ".venv", "Scripts", "python.exe"))
		{
			WorkingDirectory = directoryInfo.FullName,
			UseShellExecute = false,
			CreateNoWindow = true,
			RedirectStandardInput = true,
			RedirectStandardOutput = true,
			RedirectStandardError = true,
			StandardInputEncoding = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false),
			StandardOutputEncoding = Encoding.UTF8
		};
		processStartInfo.ArgumentList.Add("-X");
		processStartInfo.ArgumentList.Add("utf8");
		processStartInfo.ArgumentList.Add("profiles.py");
		Process process = Process.Start(processStartInfo) ?? throw new IOException("Voice engine unavailable.");
		try
		{
			using (lifetime.Token.Register(delegate
			{
				try
				{
					if (!process.HasExited)
					{
						process.Kill(entireProcessTree: true);
					}
				}
				catch (InvalidOperationException)
				{
				}
			}))
			{
				Task<string> errors = process.StandardError.ReadToEndAsync();
				await process.StandardInput.WriteLineAsync(JsonSerializer.Serialize(request));
				process.StandardInput.Close();
				JsonElement result = default(JsonElement);
				while (true)
				{
					string text = await process.StandardOutput.ReadLineAsync();
					if (text == null)
					{
						break;
					}
					using JsonDocument jsonDocument = JsonDocument.Parse(text);
					if (jsonDocument.RootElement.TryGetProperty("level", out var value))
					{
						meter?.Invoke(value.GetDouble());
					}
					else
					{
						result = jsonDocument.RootElement.Clone();
					}
				}
				await process.WaitForExitAsync();
				string text2 = await errors;
				lifetime.Token.ThrowIfCancellationRequested();
				if (process.ExitCode != 0 || result.ValueKind == JsonValueKind.Undefined)
				{
					throw new IOException("Voice engine stopped. " + text2.Trim());
				}
				if (result.TryGetProperty("error", out var value2))
				{
					throw new IOException(value2.GetString());
				}
				return result;
			}
		}
		finally
		{
			if (process != null)
			{
				((IDisposable)process).Dispose();
			}
		}
	}
}
