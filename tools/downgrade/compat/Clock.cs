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
    //   -compat-clock-settle <s>  the wait after a wake before the clocks are set again (default 5,
    //                             at most 600)
    // Sleep and resume (docs/vita.md): the system restores its own clocks as it wakes, and in Mother
    // Russia Bleeds' port a clock set in the middle of that was the suspect of a hang of the whole
    // console (game, Settings and Wi-Fi). Unity's PS Vita player sends nothing before a sleep and only
    // OnApplicationFocus(true) after it, so a wake is that event, or a frame that came 4 s or more
    // after the one before by the wall clock or realtimeSinceStartup (GapSeconds). Either starts a
    // hold: no scePower call for Settle seconds by realtimeSinceStartup, which runs on after a wake and
    // never steps (the wall clock can step, a time sync once Wi-Fi is back, and stood still in Vita3K).
    // A new wake extends a hold but never shortens it. The app can also be suspended part way through a
    // pass, so each pass notes both clocks at its start and makes no set once either is over a second on
    // (Stale); it starts a hold instead. A suspend between that test and the native call can't be ruled
    // out from C#. Lines:
    // COMPAT_POWER at each wake, focus or pause event and cut pass, and at the first pass after a hold.
    // Main thread only.
    public static class Clock
    {
        const float Interval = 2f;
        const int CpuMhz = 444, GpuMhz = 222;
        const double DefaultSettle = 5.0, MaxSettle = 600.0;
        // A frame this many seconds after the one before (by either clock) counts as a wake.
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
        // Whether a hold is on and its end (realtimeSinceStartup), whether a pass was held since the
        // last set, and both clocks at the start of the current pass.
        static bool holding, held;
        static float holdUntil, passRealtime;
        static DateTime passWall;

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

        // Starts the hold, or extends it: no scePower call for Settle seconds from now. A hold already
        // running is never cut short, also when -compat-clock-settle was lowered since it started.
        static void Hold()
        {
            float until = Time.realtimeSinceStartup + (float)settle;
            if (!holding || until > holdUntil) holdUntil = until;
            holding = true;
        }

        // Whether the hold is on at `now` (realtimeSinceStartup, which never steps back).
        static bool Holding(float now)
        {
            if (!holding) return false;
            if (now < holdUntil) return true;
            holding = false;
            return false;
        }

        // The current pass started over a second ago by either clock: the app was suspended in it. A
        // suspend between this test and the native call itself can't be ruled out from C#.
        static bool Stale()
        {
            return (DateTime.UtcNow - passWall).TotalSeconds > 1 || Time.realtimeSinceStartup - passRealtime > 1f;
        }

        // ClockHost's OnApplicationFocus and OnApplicationPause: the PS Vita player's only word of a
        // wake is focus on. Every focus on and unpause holds, one at the start included: a wake before
        // the first frame can't be told from the start, and a hold then only delays the first raise.
        internal static void Event(string what, bool resumed)
        {
            if (resumed) Hold();
            Debug.Log("COMPAT_POWER " + what + " at " + Now() + " (t=" + Seconds(Time.realtimeSinceStartup) + ")" +
                      (resumed ? ": no clock set for " + Seconds(settle) + " s" : ""));
        }

        // Every frame: a frame GapSeconds or more after the one before, by the wall clock or by
        // realtimeSinceStartup, starts a hold. Which of the two runs on through a suspend isn't known
        // for the console; in Vita3K realtimeSinceStartup did (a 15 s docker pause: a 15 s step) and
        // DateTime didn't move. A long loading frame holds too, which costs nothing. The line gives both.
        static void Watch(DateTime wall, float realtime)
        {
            if (watching)
            {
                double gap = (wall - lastFrame).TotalSeconds;
                double step = realtime - lastRealtime;
                if (gap >= GapSeconds || step >= GapSeconds)
                {
                    Hold();
                    Debug.Log("COMPAT_POWER main thread back after " + Seconds(gap) + " s by the wall clock, " + Seconds(step) +
                              " s by realtimeSinceStartup, at " + Now() + " (frame " + Time.frameCount + "): no clock set for " + Seconds(settle) + " s");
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
            passWall = wall;
            passRealtime = now;
            // The flags are read again whenever the probe hands over its own (Platform.NewArgs).
            if (Platform.NewArgs(ref configuredFor))
            {
                cpuTarget = Mhz("-compat-cpu-mhz", CpuMhz);
                gpuTarget = Mhz("-compat-gpu-mhz", GpuMhz);
                double value;
                // 0 to MaxSettle; anything else (Infinity, NaN, 1e100) is the default.
                settle = double.TryParse(Platform.ArgValue("-compat-clock-settle"), NumberStyles.Float, CultureInfo.InvariantCulture, out value) &&
                         value >= 0 && value <= MaxSettle ? value : DefaultSettle;
            }
            if (Holding(now))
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
