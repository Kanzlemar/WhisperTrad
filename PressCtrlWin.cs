using System;
using System.Runtime.InteropServices;
using System.Threading;

// PressCtrlWin - injects Ctrl down, Win down, Win up, Ctrl up to trigger hotkeys.
class PressCtrlWin
{
    [DllImport("user32.dll")] static extern uint MapVirtualKey(uint uCode, uint uMapType);
    [DllImport("user32.dll", SetLastError = true)] static extern uint SendInput(uint n, INPUT[] i, int cb);

    [StructLayout(LayoutKind.Explicit, Size = 40)]
    struct INPUT { [FieldOffset(0)] public uint type; [FieldOffset(8)] public KEYBDINPUT ki; }
    [StructLayout(LayoutKind.Sequential)]
    struct KEYBDINPUT { public ushort wVk; public ushort wScan; public uint dwFlags; public uint time; public UIntPtr dwExtraInfo; }
    const uint INPUT_KEYBOARD = 1;
    const uint KEYEVENTF_KEYUP = 0x0002;

    static void Key(int vk, bool up)
    {
        INPUT i = new INPUT();
        i.type = INPUT_KEYBOARD;
        i.ki.wVk = (ushort)vk;
        i.ki.wScan = (ushort)MapVirtualKey((uint)vk, 0);
        i.ki.dwFlags = up ? KEYEVENTF_KEYUP : 0;
        i.ki.dwExtraInfo = (UIntPtr)0x54534349; // 'TSCI'
        SendInput(1, new INPUT[] { i }, Marshal.SizeOf(typeof(INPUT)));
    }

    static void Main()
    {
        Key(0x11, false);   // Ctrl down
        Thread.Sleep(30);
        Key(0x5B, false);   // Win down
        Thread.Sleep(30);
        Key(0x5B, true);    // Win up
        Thread.Sleep(30);
        Key(0x11, true);    // Ctrl up
        Thread.Sleep(30);
        Console.WriteLine("sent Ctrl+Win");
    }
}