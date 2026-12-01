using System;
using System.Globalization;
using System.Runtime.InteropServices;
using UnityEngine;

// Clocks: the PS Vita's CPU and GPU clocks.
// Part of DrifterCompat; see Compat2018.cs.
namespace DrifterCompat
{
    // The player's start applies the project's power mode (C, asset_rules.py PLATFORM_SETTING_RULES),
    // which sets the ARM cores to 333 MHz and the GPU to 166, whatever was set before. At 333 MHz
    // FMOD's mixer can fall behind and the sound crackles (docs/vita.md, "Clocks"). The DrifterClock
    // plugin (Media/Plugins/DrifterClock.suprx, tools/downgrade/native/clock) calls the system's
    // scePowerSet*ClockFrequency, which the SDK's stubs lack. Every 2 s this raises a clock that is
    // below its target again: the power mode puts the GPU back to 166 MHz about 13 s after the start,
    // and a suspend resets both. Only raised, so a higher clock (PSVshell's 500) stays; a manual
    // PSVshell setting overrides what the game sets.
    //   -compat-cpu-mhz <n>       the ARM clock to keep (default 444, the most an application may set;
    //                             0 leaves the power mode's 333)
    //   -compat-gpu-mhz <n>       the GPU core clock to keep, 111, 166 or 222 (default 222; 0 leaves it)
    //   -compat-clock-settle <s>  the wait after a wake before the clocks are set again (default 5)
    // Sleep and resume (docs/vita.md): the system restores its own clocks as it wakes, and in Mother
    // Russia Bleeds' port a clock set in the middle of that was the suspect of a hang of the whole
    // console (game, Settings and Wi-Fi). Unity's PS Vita player sends nothing before a sleep and only
    // OnApplicationFocus(true) after it, so a wake is that event, or a frame that came 4 s or more
    // after the one before by the wall clock (GapSeconds). Either starts a hold: no scePower call for
    // Settle seconds. A hold whose end is more than Settle ahead (the wall clock stepped back, a time
    // sync once Wi-Fi is back) starts again from then. The app can also be suspended part way through
    // a pass, so each pass notes the wall clock at its start and makes no set once that is over a
    // second old (Stale); it starts a hold instead. Lines: COMPAT_POWER at each wake, focus or pause event
    // and cut pass, and at the first pass after a hold.
    // Main thread only.
    public static class Clock
    {
        const float Interval = 2f;
        const int CpuMhz = 444, GpuMhz = 222;
        const double DefaultSettle = 5.0;
        // A frame this many seconds after the one before (by the wall clock) counts as a wake.
        const double GapSeconds = 4.0;
        static int cpuTarget, gpuTarget;
        static double settle = DefaultSettle;
        static string[] configuredFor;
        static float next;
        static bool missing;

        // Wake watch: the last frame's wall clock and realtimeSinceStartup.
        static DateTime lastFrame;
        static float lastRealtime;
        static bool watching;
        // The hold's end (DateTime.UtcNow ticks; 0: no hold), whether a pass was held since the last
        // set, and the wall clock at the start of the current pass (ticks).
        static long holdUntil;
        static bool held;
        static long passStarted;

        [DllImport("DrifterClock")] static extern int DrifterClockSetArm(int mhz);
        [DllImport("DrifterClock")] static extern int DrifterClockGetArm();
        [DllImport("DrifterClock")] static extern int DrifterClockSetGpu(int mhz);
        [DllImport("DrifterClock")] static extern int DrifterClockGetGpu();

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void Install()
        {
            if (Application.platform != RuntimePlatform.PSP2) return;
            try { Debug.Log("Clock: CPU " + DrifterClockGetArm() + " MHz, GPU " + DrifterClockGetGpu() + " MHz at start"); }
            catch (Exception e)
            {
                Debug.Log("Clock: no DrifterClock plugin (" + e.GetType().Name + ")");
                return;
            }
            // The first poll is in the first frame, after the probe (a diag build's) has handed over
            // its flags in the first scene's LoadingScreen.OnEnable.
            var host = new GameObject("Clock");
            host.hideFlags = HideFlags.HideAndDontSave;
            UnityEngine.Object.DontDestroyOnLoad(host);
            host.AddComponent<ClockHost>();
        }

        static string Now()
        {
            return DateTime.Now.ToString("HH:mm:ss", CultureInfo.InvariantCulture);
        }

        static string Seconds(double value)
        {
            return value.ToString("0.0", CultureInfo.InvariantCulture);
        }

        // Starts (or restarts) the hold: no scePower call for Settle seconds from now.
        static void Hold()
        {
            holdUntil = DateTime.UtcNow.AddSeconds(settle).Ticks;
        }

        // Whether the hold is on at `now` (UtcNow ticks). An end more than Settle ahead means the wall
        // clock stepped back since: the hold starts again from now, neither ended early nor stretched.
        static bool Holding(long now)
        {
            if (holdUntil == 0) return false;
            long span = (long)(settle * TimeSpan.TicksPerSecond);
            if (holdUntil - now > span)
            {
                holdUntil = now + span;
                return true;
            }
            if (now < holdUntil) return true;
            holdUntil = 0;
            return false;
        }

        // The current pass started over a second ago by the wall clock: the app was suspended in it.
        static bool Stale()
        {
            return DateTime.UtcNow.Ticks - passStarted > TimeSpan.TicksPerSecond;
        }

        // ClockHost's OnApplicationFocus and OnApplicationPause: the PS Vita player's only word of a
        // wake is focus on. Unity's own focus event at the start, before the first frame, starts no hold.
        internal static void Event(string what, bool resumed)
        {
            bool hold = resumed && watching;
            if (hold) Hold();
            Debug.Log("COMPAT_POWER " + what + " at " + Now() + " (t=" + Seconds(Time.realtimeSinceStartup) + ")" +
                      (hold ? ": no clock set for " + Seconds(settle) + " s" : ""));
        }

        // Every frame: a frame GapSeconds or more after the one before by the wall clock starts a hold.
        // The line gives realtimeSinceStartup's step too: as long as the wall clock's when it ran on
        // through the gap (a long loading frame, or a suspend it doesn't pause for), shorter when it
        // stopped (a suspend it pauses for). Both hold, since the two can't be told apart from here.
        static void Watch(DateTime wall, float realtime)
        {
            if (watching)
            {
                double gap = (wall - lastFrame).TotalSeconds;
                double step = realtime - lastRealtime;
                if (gap >= GapSeconds)
                {
                    Hold();
                    Debug.Log("COMPAT_POWER main thread back after " + Seconds(gap) + " s at " + Now() + " (frame " + Time.frameCount +
                              ", realtimeSinceStartup +" + Seconds(step) + " s): no clock set for " + Seconds(settle) + " s");
                }
            }
            watching = true;
            lastFrame = wall;
            lastRealtime = realtime;
        }

        internal static void Poll()
        {
            DateTime wall = DateTime.UtcNow;
            float now = Time.realtimeSinceStartup;
            Watch(wall, now);
            if (missing || now < next) return;
            next = now + Interval;
            passStarted = wall.Ticks;
            // The flags are read again whenever the probe hands over its own (Platform.NewArgs).
            if (Platform.NewArgs(ref configuredFor))
            {
                cpuTarget = Mhz("-compat-cpu-mhz", CpuMhz);
                gpuTarget = Mhz("-compat-gpu-mhz", GpuMhz);
                double value;
                settle = double.TryParse(Platform.ArgValue("-compat-clock-settle"), NumberStyles.Float, CultureInfo.InvariantCulture, out value) &&
                         value >= 0 ? value : DefaultSettle;
            }
            if (Holding(wall.Ticks))
            {
                held = true;
                return;
            }
            if (held)
            {
                held = false;
                Debug.Log("COMPAT_POWER hold over at " + Now() + ", checking the clocks");
            }
            try
            {
                cpuTarget = Raise("CPU", false, cpuTarget);
                gpuTarget = Raise("GPU", true, gpuTarget);
            }
            catch (Exception e)
            {
                missing = true;
                Debug.Log("Clock: " + e.GetType().Name + ": " + e.Message);
            }
        }

        static int Mhz(string flag, int fallback)
        {
            int mhz;
            return int.TryParse(Platform.ArgValue(flag), out mhz) ? mhz : fallback;
        }

        // Sets a clock that is below the target and logs the change; returns the target to keep, 0 to
        // stop (a clock the system doesn't take would be set and logged every 2 s). A pass a suspend
        // cut (Stale) sets nothing and starts a hold.
        static int Raise(string name, bool gpu, int target)
        {
            if (target <= 0) return 0;
            int before = gpu ? DrifterClockGetGpu() : DrifterClockGetArm();
            if (before >= target) return target;
            if (Stale())
            {
                if (!held) Debug.Log("COMPAT_POWER clock pass cut by a suspend at " + Now() + ": no clock set for " + Seconds(settle) + " s");
                Hold();
                held = true;
                return target;
            }
            int result = gpu ? DrifterClockSetGpu(target) : DrifterClockSetArm(target);
            int after = gpu ? DrifterClockGetGpu() : DrifterClockGetArm();
            Debug.Log("Clock: " + name + " " + before + " -> " + after + " MHz" + (result != 0 ? " (error 0x" + result.ToString("X8") + ")" : ""));
            return after >= target ? target : after > before ? after : 0;
        }
    }

    // Clock's poll every frame, and the focus events Unity sends to a MonoBehaviour (Platform.IsFocused
    // answers the game's reads, not these).
    public class ClockHost : MonoBehaviour
    {
        void Update()
        {
            Clock.Poll();
        }

        void OnApplicationFocus(bool focus)
        {
            Clock.Event(focus ? "focus on" : "focus off", focus);
        }

        void OnApplicationPause(bool pause)
        {
            Clock.Event(pause ? "pause on" : "pause off", !pause);
        }
    }
}
