// The Drifter's part of the build entry point (pipeline.py build: -executeMethod DowngradeBuild.Build).
// The build itself is the kit's DowngradeBuild.cs (vitakit/assets/unity), staged into the project beside this file.
public static partial class DowngradeBuild
{
    // Homebrew title: XXYYYY-<9 char title ID>_00-<16 char label>.
    const string VitaContentId = "IV0000-DRFT00001_00-THEDRIFTERVITA00";

    static partial void PortConfigure()
    {
        ContentId = VitaContentId;
        ShortTitle = "The Drifter";
    }
}
