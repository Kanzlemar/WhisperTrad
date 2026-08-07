using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using System.Drawing;
using System.IO;
using System.Text;
using System.Threading;
using System.Collections.Concurrent;

// WisprTrad - converts Wispr Flow's injected (Simplified Chinese) clipboard paste
// into Traditional Chinese before it is pasted. Flow works by saving the clipboard,
// putting text on it, sending a synthetic Ctrl+V via SendInput, then restoring the
// old clipboard ~460ms later. This shim hooks the injected Ctrl+V, converts the
// clipboard text to Traditional (via a persistent OpenCC Python process), then lets
// the paste proceed. Physical Ctrl+V is left untouched.

class WisprTrad
{
    const int WH_KEYBOARD_LL = 13;
    const int WM_KEYDOWN = 0x0100;
    const int WM_KEYUP = 0x0101;
    const int WM_SYSKEYDOWN = 0x0104;
    const int WM_SYSKEYUP = 0x0105;

    const uint LLKHF_INJECTED = 0x00000010;
    const uint LLKHF_LOWER_IL_INJECTED = 0x00000002;

    const int VK_V = 0x56;
    const int VK_CONTROL = 0x11;
    const int VK_LCONTROL = 0xA2;
    const int VK_RCONTROL = 0xA3;
    const int VK_SHIFT = 0x10;
    const int VK_LSHIFT = 0xA0;
    const int VK_RSHIFT = 0xA1;

    static bool _ctrlDown = false;
    static bool _shiftDown = false;

    static readonly string _logPath = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "WisprTrad", "shim.log");
    static bool _log = Environment.GetEnvironmentVariable("WISPRTRAD_LOG") != "0";

    static readonly ConcurrentQueue<string> _logQueue = new ConcurrentQueue<string>();

    static void Log(string s)
    {
        if (!_log) return;
        _logQueue.Enqueue(DateTime.Now.ToString("HH:mm:ss.fff") + " " + s);
    }

    static void LogWriterLoop()
    {
        while (true)
        {
            try
            {
                if (!_logQueue.IsEmpty)
                {
                    var sb = new StringBuilder();
                    string line;
                    while (_logQueue.TryDequeue(out line)) sb.AppendLine(line);
                    Directory.CreateDirectory(Path.GetDirectoryName(_logPath));
                    File.AppendAllText(_logPath, sb.ToString());
                }
            }
            catch { }
            Thread.Sleep(250);
        }
    }

    static readonly UIntPtr SENTINEL = (UIntPtr)0x57545452; // 'WTTR'

    [StructLayout(LayoutKind.Sequential)]
    struct KBDLLHOOKSTRUCT { public uint vkCode; public uint scanCode; public uint flags; public uint time; public UIntPtr dwExtraInfo; }

    delegate IntPtr LowLevelKeyboardProc(int nCode, IntPtr wParam, IntPtr lParam);

    [DllImport("user32.dll", SetLastError = true)] static extern IntPtr SetWindowsHookEx(int idHook, LowLevelKeyboardProc lpfn, IntPtr hMod, uint dwThreadId);
    [DllImport("user32.dll", SetLastError = true)] static extern bool UnhookWindowsHookEx(IntPtr hhk);
    [DllImport("user32.dll")] static extern IntPtr CallNextHookEx(IntPtr hhk, int nCode, IntPtr wParam, IntPtr lParam);
    [DllImport("kernel32.dll")] static extern IntPtr GetModuleHandle(string lpModuleName);
    [DllImport("user32.dll")] static extern uint SendInput(uint nInputs, INPUT[] pInputs, int cbSize);
    [DllImport("user32.dll")] static extern uint MapVirtualKey(uint uCode, uint uMapType);

    [StructLayout(LayoutKind.Explicit, Size = 40)]
    struct INPUT { [FieldOffset(0)] public uint type; [FieldOffset(8)] public KEYBDINPUT ki; }
    [StructLayout(LayoutKind.Sequential)]
    struct KEYBDINPUT { public ushort wVk; public ushort wScan; public uint dwFlags; public uint time; public UIntPtr dwExtraInfo; }
    const uint INPUT_KEYBOARD = 1;
    const uint KEYEVENTF_KEYUP = 0x0002;
    const uint KEYEVENTF_EXTENDEDKEY = 0x0001;

    static IntPtr _hook = IntPtr.Zero;
    static LowLevelKeyboardProc _proc = HookCallback;
    static bool _enabled = true;
    static bool _swallowNextVUp = false;
    static NotifyIcon _tray;

    static string _pythonPath = "C:\\Python314\\python.exe";
    static string _converterPath = Path.Combine(
        Path.GetDirectoryName(System.Reflection.Assembly.GetExecutingAssembly().Location),
        "converter.py");
    static ConverterClient _converter;

    static INPUT MakeKey(int vk, bool up)
    {
        INPUT i = new INPUT();
        i.type = INPUT_KEYBOARD;
        i.ki.wVk = (ushort)vk;
        i.ki.wScan = (ushort)MapVirtualKey((uint)vk, 0);
        i.ki.dwFlags = (up ? KEYEVENTF_KEYUP : 0);
        i.ki.time = 0;
        i.ki.dwExtraInfo = SENTINEL;
        return i;
    }

    static void SendCtrlV()
    {
        INPUT[] inputs = new INPUT[] {
            MakeKey(VK_CONTROL, false),
            MakeKey(VK_V, false),
            MakeKey(VK_V, true),
            MakeKey(VK_CONTROL, true),
        };
        uint sent = SendInput((uint)inputs.Length, inputs, Marshal.SizeOf(typeof(INPUT)));
        Log("  SendInput sent " + sent + "/" + inputs.Length);
    }

    static string GetClipboardText()
    {
        try
        {
            if (Clipboard.ContainsText())
                return Clipboard.GetText();
        }
        catch { }
        return null;
    }

    static void SetClipboardText(string text)
    {
        try
        {
            Clipboard.SetText(text);
        }
        catch { }
    }

    static IntPtr HookCallback(int nCode, IntPtr wParam, IntPtr lParam)
    {
        if (nCode >= 0)
        {
            int msg = wParam.ToInt32();
            KBDLLHOOKSTRUCT k = (KBDLLHOOKSTRUCT)Marshal.PtrToStructure(lParam, typeof(KBDLLHOOKSTRUCT));

            if (k.dwExtraInfo == SENTINEL)
                return CallNextHookEx(_hook, nCode, wParam, lParam);

            bool down = (msg == WM_KEYDOWN || msg == WM_SYSKEYDOWN);
            bool up = (msg == WM_KEYUP || msg == WM_SYSKEYUP);
            int vk = (int)k.vkCode;

            if (vk == VK_CONTROL || vk == VK_LCONTROL || vk == VK_RCONTROL) { if (down) _ctrlDown = true; else if (up) _ctrlDown = false; }
            else if (vk == VK_SHIFT || vk == VK_LSHIFT || vk == VK_RSHIFT) { if (down) _shiftDown = true; else if (up) _shiftDown = false; }

            bool injected = (k.flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED)) != 0;
            if (_enabled && injected && vk == VK_V)
            {
                if (down)
                {
                    if (_ctrlDown && !_shiftDown)
                    {
                        Log("injected Ctrl+V down (likely Wispr Flow)");
                        string text = GetClipboardText();
                        if (!string.IsNullOrEmpty(text) && ContainsChinese(text))
                        {
                            string converted = null;
                            try { converted = _converter.Convert(text); } catch (Exception ex) { Log("convert FAILED: " + ex.Message); }
                            if (!string.IsNullOrEmpty(converted) && converted != text)
                            {
                                SetClipboardText(converted);
                                Log("converted " + text.Length + " -> " + converted.Length + " chars");
                            }
                        }
                        // swallow Flow's injected Ctrl+V, then re-send our own (tagged
                        // SENTINEL so the hook ignores it) so the converted text is pasted.
                        _swallowNextVUp = true;
                        SendCtrlV();
                        return (IntPtr)1; // swallow the injected Ctrl+V down
                    }
                }
                else if (up && _swallowNextVUp)
                {
                    _swallowNextVUp = false;
                    return (IntPtr)1;
                }
            }
        }
        return CallNextHookEx(_hook, nCode, wParam, lParam);
    }

    static bool ContainsChinese(string s)
    {
        foreach (char c in s)
        {
            if (c >= 0x4E00 && c <= 0x9FFF) return true;
            if (c >= 0x3400 && c <= 0x4DBF) return true;
        }
        return false;
    }

    static void SetEnabled(bool on, ToolStripMenuItem item)
    {
        _enabled = on;
        _swallowNextVUp = false;
        item.Checked = on;
        _tray.Text = "WisprTrad (" + (on ? "on" : "off") + ")";
    }

    [STAThread]
    static void Main(string[] args)
    {
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] == "--python" && i + 1 < args.Length) _pythonPath = args[i + 1];
            if (args[i] == "--nolog") _log = false;
        }

        var logThread = new Thread(LogWriterLoop);
        logThread.IsBackground = true;
        logThread.Start();

        _converter = new ConverterClient(_pythonPath, _converterPath);
        try { _converter.Start(); } catch (Exception ex) { Log("converter start FAILED: " + ex.Message); }

        _hook = SetWindowsHookEx(WH_KEYBOARD_LL, _proc, GetModuleHandle(null), 0);
        if (_hook == IntPtr.Zero)
        {
            MessageBox.Show("Failed to install keyboard hook (error " + Marshal.GetLastWin32Error() + ").");
            return;
        }
        Log("=== WisprTrad started, hook=" + _hook + " pid=" + Process.GetCurrentProcess().Id + " ===");

        System.Windows.Forms.Timer rehook = new System.Windows.Forms.Timer();
        rehook.Interval = 60000;
        rehook.Tick += delegate(object s, EventArgs e)
        {
            if (_hook != IntPtr.Zero) UnhookWindowsHookEx(_hook);
            _hook = SetWindowsHookEx(WH_KEYBOARD_LL, _proc, GetModuleHandle(null), 0);
            if (_hook == IntPtr.Zero) Log("rehook FAILED err=" + Marshal.GetLastWin32Error());
        };
        rehook.Start();

        _tray = new NotifyIcon();
        _tray.Icon = SystemIcons.Application;
        _tray.Visible = true;
        _tray.Text = "WisprTrad (on)";

        ContextMenuStrip menu = new ContextMenuStrip();
        ToolStripMenuItem toggle = new ToolStripMenuItem("Enabled");
        toggle.Checked = true;
        toggle.Click += delegate(object s, EventArgs e) { SetEnabled(!_enabled, toggle); };
        menu.Items.Add(toggle);
        ToolStripMenuItem exit = new ToolStripMenuItem("Exit");
        exit.Click += delegate(object s, EventArgs e)
        {
            try { _converter.Stop(); } catch { }
            Application.Exit();
        };
        menu.Items.Add(exit);
        _tray.ContextMenuStrip = menu;

        Application.ApplicationExit += delegate(object s, EventArgs e)
        {
            if (_hook != IntPtr.Zero) UnhookWindowsHookEx(_hook);
            _tray.Visible = false;
        };
        Application.Run();
    }
}

// Minimal client to a persistent python process (converter.py) using a
// length-prefixed framing over stdin/stdout.
class ConverterClient
{
    readonly string _pythonPath;
    readonly string _script;
    Process _proc;
    Stream _stdin;
    Stream _stdout;
    readonly object _lock = new object();

    public ConverterClient(string pythonPath, string script)
    {
        _pythonPath = pythonPath;
        _script = script;
    }

    public void Start()
    {
        var psi = new ProcessStartInfo(_pythonPath, "\"" + _script + "\"");
        psi.UseShellExecute = false;
        psi.RedirectStandardInput = true;
        psi.RedirectStandardOutput = true;
        psi.CreateNoWindow = true;
        _proc = Process.Start(psi);
        _stdin = _proc.StandardInput.BaseStream;
        _stdout = _proc.StandardOutput.BaseStream;
    }

    public string Convert(string text)
    {
        lock (_lock)
        {
            byte[] data = Encoding.UTF8.GetBytes(text);
            byte[] head = BitConverter.GetBytes((uint)data.Length);
            _stdin.Write(head, 0, 4);
            _stdin.Write(data, 0, data.Length);
            _stdin.Flush();

            byte[] rhead = new byte[4];
            int got = 0;
            while (got < 4)
            {
                int r = _stdout.Read(rhead, got, 4 - got);
                if (r <= 0) throw new IOException("converter closed");
                got += r;
            }
            uint n = BitConverter.ToUInt32(rhead, 0);
            byte[] rbuf = new byte[n];
            got = 0;
            while (got < n)
            {
                int r = _stdout.Read(rbuf, got, (int)n - got);
                if (r <= 0) throw new IOException("converter closed");
                got += r;
            }
            return Encoding.UTF8.GetString(rbuf);
        }
    }

    public void Stop()
    {
        try { _proc.Kill(); } catch { }
        try { _proc.Dispose(); } catch { }
    }
}