using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text.RegularExpressions;
using UnityEngine;

// Bridges vita-port-kit's PowerWatch.cs and Trophies.cs into The Drifter's compat library
// (which keeps its own Platform/Clock/DrifterDiag instead of kit:compat/Helpers, ProbeFiles and Diag):
// provides ProbeFiles.Args and DrifterFlags for the kit's rendered sources, and starts PowerWatch
// then Trophies at BeforeSceneLoad on PS Vita.
// Part of DrifterCompat; see Compat2018.cs.
namespace DrifterCompat
{
    static class ProbeFiles
    {
        const string VitaArgsPath = "ux0:data/drifter/args.txt";
        static string[] cached;

        // Command line plus ux0:data/drifter/args.txt (read-only so DrifterDiag can still read it)
        // and any probe args already handed over.
        internal static string[] Args
        {
            get
            {
                if (cached != null) return cached;
                var list = new List<string>(Environment.GetCommandLineArgs());
                if (Application.platform == RuntimePlatform.PSP2)
                {
                    try
                    {
                        if (File.Exists(VitaArgsPath))
                        {
                            string text = File.ReadAllText(VitaArgsPath);
                            foreach (Match m in Regex.Matches(text, "\"([^\"]*)\"|(\\S+)"))
                                list.Add(m.Groups[1].Success ? m.Groups[1].Value : m.Groups[2].Value);
                        }
                    }
                    catch (Exception)
                    {
                    }
                }
                if (Platform.ProbeArgs != null && Platform.ProbeArgs.Length > 0)
                    list.AddRange(Platform.ProbeArgs);
                return cached = list.ToArray();
            }
        }
    }

    // Minimal subset of vita-port-kit's KitFlags (rendered as DrifterFlags) used by kit:compat/PowerWatch.cs
    // and kit:compat/Trophies.cs. DrifterCompat defines its own Hierarchy class, so kit:compat/Helpers.cs is not included.
    static class DrifterFlags
    {
        internal static bool Vita { get { return Application.platform == RuntimePlatform.PSP2; } }

        internal static string Value(string[] args, string flag)
        {
            int index = Array.IndexOf(args, flag);
            return index >= 0 && index + 1 < args.Length ? args[index + 1] : null;
        }

        internal static bool On(string[] args, string flag, string on = "on")
        {
            string value = Value(args, flag);
            return value != null ? value == on : Vita;
        }

        internal static float Number(string[] args, string flag, float fallback)
        {
            string text = Value(args, flag);
            float value;
            return text != null && float.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out value) ? value : fallback;
        }
    }

    static class TrophiesBootstrap
    {
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void Install()
        {
            if (Application.platform != RuntimePlatform.PSP2) return;
            try { PowerWatch.Install(); }
            catch (Exception e) { Debug.Log("DRIFTER_POWER install failed: " + e.GetType().Name + ": " + e.Message); }
            try { Trophies.Install(); }
            catch (Exception e) { Debug.Log("DRIFTER_TROPHY install failed: " + e.GetType().Name + ": " + e.Message); }
        }
    }
}
