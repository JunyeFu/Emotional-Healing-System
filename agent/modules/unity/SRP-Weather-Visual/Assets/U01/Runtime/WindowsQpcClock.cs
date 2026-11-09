using System;
using System.Runtime.InteropServices;
using UnityEngine;

namespace SRP.U01
{
    // Only the explicit loopback development path uses this shared, same-boot counter.
    public static class WindowsQpcClock
    {
        [DllImport("kernel32.dll")] private static extern bool QueryPerformanceCounter(out long counter);
        [DllImport("kernel32.dll")] private static extern bool QueryPerformanceFrequency(out long frequency);
        public static long Frequency { get; }

        static WindowsQpcClock()
        {
            if (Application.platform != RuntimePlatform.WindowsEditor && Application.platform != RuntimePlatform.WindowsPlayer)
                throw new PlatformNotSupportedException("Same-host Windows QPC required");
            if (!QueryPerformanceFrequency(out var frequency) || frequency <= 0 || !QueryPerformanceCounter(out _))
                throw new InvalidOperationException("QPC clock unavailable");
            Frequency = frequency;
        }

        public static long NowNs()
        {
            if (!QueryPerformanceCounter(out var ticks)) throw new InvalidOperationException("QPC read failed");
            return checked(ticks / Frequency * 1_000_000_000L + ticks % Frequency * 1_000_000_000L / Frequency);
        }
    }
}
