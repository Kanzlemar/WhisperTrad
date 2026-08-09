using System;
using System.Runtime.InteropServices;
using System.Threading;

// SendUnicode - waits 5s, then types a hardcoded test string into the focused
// window via SendInput KEYEVENTF_UNICODE (character-level, no Ctrl+V, no IME).
class SendUnicode
{
    [DllImport("user32.dll", SetLastError = true)] static extern uint SendInput(uint n, INPUT[] i, int cb);

    [StructLayout(LayoutKind.Explicit, Size = 40)]
    struct INPUT { [FieldOffset(0)] public uint type; [FieldOffset(8)] public KEYBDINPUT ki; }
    [StructLayout(LayoutKind.Sequential)]
    struct KEYBDINPUT { public ushort wVk; public ushort wScan; public uint dwFlags; public uint time; public UIntPtr dwExtraInfo; }
    const uint INPUT_KEYBOARD = 1;
    const uint KEYEVENTF_UNICODE = 0x0004;
    const uint KEYEVENTF_KEYUP = 0x0002;

    static void Char(char c, bool up)
    {
        INPUT i = new INPUT();
        i.type = INPUT_KEYBOARD;
        i.ki.wVk = 0;
        i.ki.wScan = c;
        i.ki.dwFlags = KEYEVENTF_UNICODE | (up ? KEYEVENTF_KEYUP : 0);
        i.ki.dwExtraInfo = (UIntPtr)0x58544144; // 'XTAD'
        SendInput(1, new INPUT[] { i }, Marshal.SizeOf(typeof(INPUT)));
    }

    static void Send(string text)
    {
        foreach (char c in text)
        {
            Char(c, false);
            Thread.Sleep(5);
            Char(c, true);
            Thread.Sleep(5);
        }
    }

    static void Main(string[] args)
    {
        string text = args.Length > 0 ? string.Join(" ", args) : "abc123 你好我唔知";
        Console.WriteLine("sending in 5s: [" + text + "]");
        Thread.Sleep(5000);
        Send(text);
        Console.WriteLine("sent " + text.Length + " chars");
    }
}