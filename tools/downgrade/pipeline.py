"""Translate the installed PC build of The Drifter into a Unity 2018.2 project and player.

    uv run tools/downgrade/pipeline.py all

Stages, each runnable alone:
  rip      AssetRipper exports the game as a project serialized for the target version.
  project  Assemble work/drifter-<version>[-vita]: rewrite assemblies, prune plugins, decompile
           shaders over AssetRipper's dummies, add the build script.
  build    Build the player. The PS Vita player is built without running Unity (vitakit.builder);
           --unity, and every Windows player, imports and builds it with the editor in batch mode.
  package  PS Vita: turn the build into a VPK. For the PS Vita, all also packages it.
  clean    Delete this port's PS Vita work files and unpacked build, leaving the VPK and the
           shared tools in %LOCALAPPDATA%\\vita-port-kit.
  deploy   PS Vita: package, then upload the VPK to the console (DRIFTER_VITA_HOST, see common.py).

The game installation is only read. Outputs go to work/, builds/ and artifacts/.

The rules live beside this file: asset_rules.py (scenes, prefabs, textures, audio, settings),
shader_rules.py (decompiled shaders and their rewrites), DowngradeAssemblies.cs with rewriter/*.cs
(game code) and Compat2018.cs with compat/*.cs (the DrifterCompat runtime the rewritten code calls).
Generic helpers, StubAssembly.cs, the editor build script base, the clock plugin and the builder
come from vita-port-kit (vitakit). Other scripts use this module's names, and those it imports from
common.py, as pipeline.<name>; the rules are imported from their own modules.
"""

import argparse
import hashlib
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import fastnoise
from asset_rules import (
    atlas_overlay,
    audio_overlay,
    glyph_overlay,
    link_xml,
    missing_class_overlay,
    mixer_overlay,
    name_overlay,
    native_plugin_overlay,
    packed_sprite_overlay,
    pixel_camera_overlay,
    powerquest_overlay,
    render_texture_overlay,
    settings_overlay,
    template_overlay,
    texture_overlay,
    upstream_overlay,
)
from common import (
    ARTIFACTS,
    ASSETRIPPER,  # noqa: F401
    CECIL,
    CSC,
    DEFAULT_GAME,
    EDITORS,
    EXTERNAL,  # noqa: F401
    HERE,
    ROOT,
    TARGET,
    VITA_HOST,
    WORK,
    YAML_FILES,
    delete,
    editor_data,
    env,
    finish_deleting,
    game_data,  # noqa: F401
    log,
    meta_guid,
    meta_of,
    mono_cecil,
    run,
    stable_meta,
    vita_host,
)
from rich.text import Text
from shader_rules import shader_overlay
from vitakit.downgrade import doctor, progress
from vitakit.downgrade.pipeline import (
    PACKAGE_CHUNK,  # noqa: F401
    PLUGIN_META,
    Pipeline,
    compile_csharp,
    package_vita,
    patcher_usse,  # noqa: F401
    reproducible_assembly,  # noqa: F401
    source,
    sync_tree,
    title_id,
    vita_app_files,  # noqa: F401
    write_if_changed,
)

# ---------------------------------------------------------------- rip and kit wiring

RIP_SETTINGS = {
    'DefaultVersion': '0.0.0a0',
    'BundledAssetsExportMode': 'DirectExport',
    'ScriptContentLevel': 'Level2',
    'AudioExportFormat': 'Default',
    'ImageExportFormat': 'Png',
    'LightmapTextureExportFormat': 'Yaml',
    'SpriteExportMode': 'Yaml',
    'ShaderExportMode': 'Dummy',
    'TextExportMode': 'Parse',
    'ScriptLanguageVersion': 'AutoSafe',
    'ScriptExportMode': 'DllExportWithoutRenaming',
    'PreferOriginalTextureExtension': '',
}
RIP_STAMP = 'drifter-rip.txt'


class Drifter(Pipeline):
    """The Drifter's kit Pipeline bridge: used by build.py (rip_is_current) and here for the kit's
    editor scripts, native clock plugin and AssetRipper export."""

    rip_settings = RIP_SETTINGS
    kit_editor_scripts = ['unity/DowngradeBuild.cs']  # noqa: RUF012
    native_plugins_built = {'clock': []}  # noqa: RUF012
    native_clock_sources = ('clock.c',)


PIPELINE = Drifter()


def rip_stamp(game: Path, version: str):
    return PIPELINE.rip_stamp(game, version)


def rip_is_current(game: Path, out: Path, version: str):
    return PIPELINE.rip_is_current(game, out, version)


def rip(game: Path, out: Path, version: str):
    return PIPELINE.rip(game, out, version)


# ---------------------------------------------------------------- project


# Engine assemblies of each target platform. Vita modules can be empty shells
# (UnityEngine.VideoModule), so the game is rewritten against them; types they
# lack go to the shim like any other missing API.
PLATFORM_ENGINE = {'vita': Path('PlaybackEngines') / 'PSP2Player' / 'Managed'}


def engine_library(version, out: Path, sources, modules=()):
    """Compile a C# 5 library from source files against the editor's unityaot class libraries,
    UnityEngine's core module and the given UnityEngine modules (e.g. 'AudioModule')."""
    check_parts()
    data = editor_data(version)
    bcl = data / 'MonoBleedingEdge' / 'lib' / 'mono' / 'unityaot'
    engine = data / 'Managed' / 'UnityEngine'
    compile_csharp(
        [
            CSC,
            '/nologo',
            '/noconfig',
            '/target:library',
            '/nostdlib+',
            '/unsafe',
            *(f'/r:{bcl / name}' for name in ('mscorlib.dll', 'System.dll', 'System.Core.dll')),
            *(f'/r:{engine / f"UnityEngine.{name}.dll"}' for name in ('CoreModule', *modules)),
            f'/out:{out}',
            *sources,
        ]
    )


# The C# sources split into parts, each list in the order of the single file it was split from
# (its first file explains the parts; the order keeps the compiled output as it was):
# DrifterCompat and the UnityEngine modules it uses, the parity probe and the assembly rewriter.
COMPAT_SOURCES = [
    HERE / 'Compat2018.cs',
    *(
        HERE / 'compat' / f'{name}.cs'
        for name in (
            'Saves',
            'StoredSaves',
            'FastFields',
            'Engine',
            'UnloadedRoomRefs',
            'Noise',
            'Platform',
            'Crt',
            'CrtCompare',
            'ApiShims',
            'ScriptCache',
            'Audio',
            'ScriptCosts',
            'PathMath',
            'RepeatedCalls',
            'Walking',
            'Allocs',
            'Scriptables',
            'EffectSprites',
            'EffectShapes',
            'Clock',
        )
    ),
]
COMPAT_MODULES = ['ParticleSystemModule', 'AnimationModule', 'AudioModule', 'TextRenderingModule', 'Physics2DModule']
DIAG_SOURCES = [HERE / 'diag' / f'{name}.cs' for name in ('Diag', 'Checks', 'Experiments', 'Remote', 'Run', 'Timers')]
REWRITER_SOURCES = [
    HERE / 'DowngradeAssemblies.cs',
    *(
        HERE / 'rewriter' / f'{name}.cs'
        for name in ('Patches', 'ScriptCosts', 'Walking', 'Allocs', 'Gameplay', 'Controls', 'Redirect')
    ),
]
# Every .cs file in these folders belongs to one of the lists (InjectDiag.cs is the probe's injector).
PART_FOLDERS = {
    HERE / 'compat': COMPAT_SOURCES,
    HERE / 'diag': [*DIAG_SOURCES, HERE / 'diag' / 'InjectDiag.cs'],
    HERE / 'rewriter': REWRITER_SOURCES,
}


def check_parts():
    """Stops if a part is missing from its list: the compile would leave it out without a word."""
    unlisted = sorted(
        f'{path.parent.name}/{path.name}'
        for folder, listed in PART_FOLDERS.items()
        for path in folder.glob('*.cs')
        if path not in listed
    )
    if unlisted:
        sys.exit(f'sources missing from COMPAT_SOURCES, DIAG_SOURCES or REWRITER_SOURCES: {", ".join(unlisted)}')


def compile_tools(version, platform):
    data = editor_data(version)
    bcl = data / 'MonoBleedingEdge' / 'lib' / 'mono' / 'unityaot'
    engine = data / 'Managed' / 'UnityEngine'
    bin_dir = WORK / 'bin'
    bin_dir.mkdir(parents=True, exist_ok=True)
    cecil = bin_dir / CECIL.name  # beside the tools, which load it at run time
    if not cecil.exists() or cecil.read_bytes() != mono_cecil().read_bytes():
        shutil.copy2(mono_cecil(), cecil)
    compat = bin_dir / 'DrifterCompat.dll'
    engine_library(version, compat, COMPAT_SOURCES, COMPAT_MODULES)
    rewriter = bin_dir / 'DowngradeAssemblies.exe'
    compile_csharp([CSC, '/nologo', f'/r:{cecil}', f'/out:{rewriter}', *REWRITER_SOURCES])
    compile_csharp([CSC, '/nologo', f'/r:{cecil}', f'/out:{bin_dir / "StubAssembly.exe"}', source('StubAssembly.cs')])
    target_engine = data / PLATFORM_ENGINE[platform] if platform in PLATFORM_ENGINE else engine
    return compat, rewriter, [bcl, target_engine, data / 'UnityExtensions' / 'Unity' / 'GUISystem']


def referenced_guids(assets: Path):
    """GUIDs referenced from serialized YAML assets."""
    pattern = re.compile(rb'guid: ([0-9a-f]{32})')
    found = set()
    for path in assets.rglob('*'):
        if path.suffix in YAML_FILES and path.is_file():
            found.update(m.decode() for m in pattern.findall(path.read_bytes()))
    return found


def plugin_meta(guid):
    return PLUGIN_META.format(guid=guid)


# Managed wrappers of native libraries a platform lacks; their methods become no-ops
# returning defaults, so the game's own "not available" paths run instead.
STUBBED_ON = {'vita': ['com.rlabrecque.steamworks.net']}


def assembly_overlay(exported: Path, version: str, platform: str, diag: bool):
    """The rewritten game assemblies and the plugins they use, with DrifterCompat (and the parity probe
    built in for diag), in Assets/Plugins. Returns (overlay, the exported plugin files they replace,
    the assemblies)."""
    plugins = exported / 'Assets' / 'Plugins'
    plugins_relative = Path('Assets') / 'Plugins'
    overlay, excluded = {}, set()

    # Plugins referenced by assets are roots alongside the game's own code.
    guids = referenced_guids(exported / 'Assets')
    roots = ['Assembly-CSharp', 'Assembly-CSharp-firstpass']
    original_meta = {}
    for dll in plugins.glob('*.dll'):
        meta = meta_of(dll)
        original_meta[dll.stem] = meta.read_bytes()
        excluded.update({plugins_relative / dll.name, plugins_relative / meta.name})
        if meta_guid(meta) in guids and dll.stem not in roots:
            roots.append(dll.stem)
    log('Assembly roots: ' + ', '.join(roots))

    compat, rewriter, references = compile_tools(version, platform)
    rewritten = WORK / f'assemblies-{version}'
    if rewritten.exists():
        shutil.rmtree(rewritten)
    run([rewriter, plugins, rewritten, compat, ','.join(roots), *references])
    for name in STUBBED_ON.get(platform, []):
        target = rewritten / f'{name}.dll'
        if target.exists():
            stubbed = target.with_name(target.stem + '.stub.dll')
            run([WORK / 'bin' / 'StubAssembly.exe', target, stubbed])
            stubbed.replace(target)
    if diag:
        inject_probe(rewritten, [compat.parent, *references])
    assembly_names = {'Recovered.Drifter': 'Assembly-CSharp', 'Recovered.PowerTools': 'Assembly-CSharp-firstpass'}
    for dll in [*rewritten.glob('*.dll'), compat]:
        source_name = assembly_names.get(dll.stem, dll.stem)
        meta = original_meta.get(source_name) or plugin_meta(hashlib.md5(dll.stem.encode()).hexdigest()).encode()
        overlay[plugins_relative / dll.name] = dll.read_bytes()
        overlay[meta_of(plugins_relative / dll.name)] = meta
    log('Plugins: ' + ', '.join(sorted(p.name for p in overlay if p.suffix == '.dll')))
    return overlay, excluded, [*rewritten.glob('*.dll'), compat]


def asset_overlay(exported: Path, game: Path, version: str, platform: str, diag: bool, assemblies: list):
    """The rules for the exported assets and settings (asset_rules.py, shader_rules.py), in order: a rule
    reads the files the rules before it changed. Returns (overlay, exported paths left out)."""
    overlay, excluded = {}, set()
    overlay.update(shader_overlay(exported, game, version))
    # Windows players use the one-pass CRT filter only behind test flags (-crt-single-pass,
    # crt_compare.py), so only their diag builds include it.
    if platform == 'windows' and not diag:
        for name in ('CrtSinglePass.shader', 'CrtSinglePass.shader.meta'):
            overlay.pop(Path('Assets') / 'Resources' / name, None)
    # Under a step from here on: the rules below run no tool that writes to the terminal (USCSandbox's
    # first build, in shader_overlay, does).
    with progress.step('Asset rules'):
        upstream, replaced = upstream_overlay(exported)
        for path in replaced:
            overlay.pop(path, None)
        overlay.update(upstream)
        excluded.update(replaced)
        overlay.update(settings_overlay(exported, platform))
        if platform == 'windows':
            overlay.update(native_plugin_overlay(game))
        overlay.update(atlas_overlay(exported, game))
        overlay.update(render_texture_overlay(exported, platform))
        overlay.update(audio_overlay(exported, platform))
        overlay.update(mixer_overlay(exported, platform))
        overlay.update(template_overlay(exported, overlay))
        overlay.update(powerquest_overlay(exported, overlay))
        overlay.update(missing_class_overlay(exported, overlay, platform))
        overlay.update(pixel_camera_overlay(exported, overlay, platform))
        overlay[Path('Assets') / 'link.xml'] = link_xml(assemblies, platform).encode()
        overlay[Path('Assets') / 'link.xml.meta'] = stable_meta('asset', 'link.xml', 'TextScriptImporter').encode()
        overlay.update(texture_overlay(exported, game, platform))
        overlay.update(packed_sprite_overlay(exported, overlay))
        moved, renamed = name_overlay(exported, game, overlay)
        overlay.update(moved)
        excluded.update(renamed)
    return overlay, excluded


def editor_scripts():
    """The pipeline's editor scripts (the port's remainder plus the kit's DowngradeBuild.cs)."""
    return PIPELINE.editor_scripts()


def pipeline_overlay(platform: str, diag: bool):
    """Files of the pipeline's own: the compat rules' shaders and noise texture, the Vita's glyphs and
    the editor scripts."""
    overlay = {}
    # Shaders the compat rules use (shaders/), in Resources for Shader.Find, with fixed GUIDs.
    for path in (HERE / 'shaders').glob('*.shader'):
        target = Path('Assets') / 'Resources' / path.name
        overlay[target] = path.read_bytes()
        overlay[meta_of(target)] = stable_meta('shader', path.name, 'ShaderImporter').encode()
    # The fast noise path's texture (fastnoise.py, Compat FastNoise) as raw texels.
    noise = Path('Assets') / 'Resources' / f'{fastnoise.RESOURCE_NAME}.bytes'
    overlay[noise] = fastnoise.texels()
    overlay[meta_of(noise)] = stable_meta('asset', noise.name, 'TextScriptImporter').encode()
    overlay.update(glyph_overlay(platform, diag))
    overlay.update(editor_scripts())
    return overlay


def assemble(rip_dir: Path, project: Path, version: str, game: Path, platform: str, diag: bool):
    exported = rip_dir / 'ExportedProject'
    plugins, plugin_files, assemblies = assembly_overlay(exported, version, platform, diag)
    assets, excluded = asset_overlay(exported, game, version, platform, diag, assemblies)
    overlay = {**plugins, **assets, **pipeline_overlay(platform, diag)}
    excluded |= plugin_files

    log(f'Synchronizing {project}')
    with progress.step(f'Synchronizing {project.name}'):
        for part in ('Assets', 'ProjectSettings', 'Packages'):
            sync_tree(
                exported / part,
                project / part,
                {k.relative_to(part): v for k, v in overlay.items() if k.parts[0] == part},
                {k.relative_to(part) for k in excluded if k.parts[0] == part},
            )


def steam_app_id(game: Path):
    """The Steam app ID from the library manifest that owns this install folder."""
    for manifest in game.parent.parent.glob('appmanifest_*.acf'):
        text = manifest.read_text(encoding='utf-8', errors='replace')
        if re.search(rf'"installdir"\s+"{re.escape(game.name)}"', text, re.I):
            return re.search(r'"appid"\s+"(\d+)"', text).group(1)
    return None


# ---------------------------------------------------------------- build


def inject_probe(assemblies: Path, references: list):
    """Build the parity probe (diag/Diag.cs) into the game assembly. diag.py injects it
    into player copies instead, which needs managed DLLs; IL2CPP players have none."""
    import diag

    dll, injector = diag.compile_diag(WORK / 'diag' / 'pipeline')
    diag.inject(injector, assemblies / 'Recovered.Drifter.dll', dll, *references)
    shutil.copy2(dll, assemblies / dll.name)


CACHE_SERVER = ('127.0.0.1', 8126)
CACHE_SERVER_PACKAGE = 'unity-cache-server@6.4.0'


def cache_server():
    """A local Unity Cache Server, so imports already done for the same file, settings
    and platform are fetched instead of repeated: Unity 2018 imports one asset at a
    time, and the Vita audio encode alone takes about an hour. Started in the
    background on first use and left running; needs Node.js. Returns host:port or None."""
    address = f'{CACHE_SERVER[0]}:{CACHE_SERVER[1]}'
    try:
        socket.create_connection(CACHE_SERVER, timeout=1).close()
        return address
    except OSError:
        pass
    node, npm = shutil.which('node'), shutil.which('npm')
    if not node or not npm:
        log('Node.js not found; building without a cache server')
        return None
    package = WORK / 'unity-cache-server'
    main = package / 'node_modules' / 'unity-cache-server' / 'main.js'
    if not main.exists():
        run([npm, 'install', '--prefix', package, CACHE_SERVER_PACKAGE, '--no-audit', '--no-fund'])
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    with (ARTIFACTS / 'cache-server.log').open('a') as server_log:
        subprocess.Popen(
            [
                node,
                '-r',
                str(source('node_util_compat.js')),
                str(main),
                '--host',
                CACHE_SERVER[0],
                '--port',
                str(CACHE_SERVER[1]),
                '--cache-path',
                str(WORK / 'unity-cache'),
                '--log-level',
                '3',
            ],
            stdin=subprocess.DEVNULL,
            stdout=server_log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        )
    for _ in range(50):
        time.sleep(0.2)
        try:
            socket.create_connection(CACHE_SERVER, timeout=1).close()
            log(f'Started a Unity Cache Server on {address} (cache in {WORK / "unity-cache"})')
            return address
        except OSError:
            pass
    log('The cache server did not start; see ' + str(ARTIFACTS / 'cache-server.log'))
    return None


def build(
    project: Path,
    version: str,
    output: Path,
    game: Path,
    backend: str = 'mono',
    platform: str = 'windows',
    diag: bool = False,
    development: bool = False,
    jobs: int | None = None,
):
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    unity = EDITORS / version / 'Editor' / 'Unity.exe'
    log_path = ARTIFACTS / (f'build-{version}-{platform}-{backend}' + ('-diag' if diag else '') + '.log')
    # The build entry point must match this script even if only the build stage reruns. Only the
    # scripts: the editor rewrites .meta files it imports, and a rewritten one would import again.
    for relative, content in editor_scripts().items():
        if relative.suffix == '.cs':
            write_if_changed(project / relative, content)
    app = ['-vitaTitleId', VITA_TITLE_ID, '-vitaAppVersion', PIPELINE.app_version()] if platform == 'vita' else []
    server = cache_server()
    target = 'PSP2' if platform == 'vita' else 'Win64'
    if server:
        # Clips the editor would import are imported by several editors at once into the cache.
        import import_jobs

        import_jobs.prewarm(project, unity, target, server, import_jobs.default_jobs() if jobs is None else jobs)
    started = time.time()
    log_path.unlink(missing_ok=True)  # the step would show the last build's last line
    player_name = 'PS Vita' if platform == 'vita' else 'Windows'
    with progress.following(f'Unity: building the {player_name} player', log_path):
        result = subprocess.run(
            [
                str(unity),
                '-batchmode',
                '-nographics',
                '-projectPath',
                str(project),
                '-executeMethod',
                'DowngradeBuild.Build',
                '-buildOutput',
                str(output),
                '-scriptingBackend',
                backend,
                '-buildTarget',
                target,
                *app,
                *(['-CacheServerIPAddress', server] if server else []),
                *(['-developmentBuild'] if development else []),
                '-logFile',
                str(log_path),
            ]
        )
    log(f'Unity exited {result.returncode} after {time.time() - started:.0f}s; log {log_path}')
    summarize_log(log_path)
    if result.returncode != 0:
        sys.exit(result.returncode)
    # Unity can report success after a failed IL2CPP step; check for the player, and for
    # IL2CPP's failure in the log (a failed link leaves the previous build's game module).
    player = next(output.glob('*.self'), None) if platform == 'vita' else (output if output.exists() else None)
    if player is None:
        sys.exit(f'Unity reported success but wrote no player at {output}')
    # The previous build's player stays in place, and the executables are copies that keep
    # the editor's dates, so check a data file every build writes.
    written = (
        output / 'Media' / 'globalgamemanagers'
        if platform == 'vita'
        else output.parent / f'{output.stem}_Data' / 'globalgamemanagers'
    )
    if not written.exists() or written.stat().st_mtime < started:
        sys.exit(f'Unity reported success but did not write {written}')
    if 'BuilderFailedException' in log_path.read_text(encoding='utf-8', errors='replace'):
        sys.exit(f'Unity reported success but IL2CPP failed; see {log_path}')
    # Without this, steam_api relaunches the player through Steam and exits, as the
    # original does. Lets both run side by side for comparison.
    app_id = steam_app_id(game) if platform == 'windows' else None
    if app_id:
        (output.parent / 'steam_appid.txt').write_text(app_id + '\n')


# Build log lines worth a look; the summary prints each distinct one with its count, the first
# SUMMARY_LINES of them, cut at SUMMARY_WIDTH characters.
LOG_KEYS = re.compile(
    r'DOWNGRADE_BUILD|error CS\d+|Exception|Build Finished|Aborting batchmode|'
    r'Compilation failed|Unable to parse|could not be loaded|is missing'
)
SUMMARY_LINES, SUMMARY_WIDTH = 80, 300


def summarize_log(log_path: Path):
    if not log_path.exists():  # Unity stopped before it wrote one
        return
    text = log_path.read_text(encoding='utf-8', errors='replace')
    counts = Counter(line.strip() for line in text.splitlines() if LOG_KEYS.search(line))
    for line, count in list(counts.items())[:SUMMARY_LINES]:
        print(f'  {count:5d}x {line[:SUMMARY_WIDTH]}')


# ---------------------------------------------------------------- vita packaging

VITA_TITLE_ID = title_id()  # matches the content ID set in DowngradeBuild.cs
VITA_FTP = (VITA_HOST, 1337)  # VitaShell FTP server
VITA_COMMANDS = (VITA_HOST, 1338)  # vitacompanion command server


def native_plugins(output: Path):
    """The PS Vita native plugins, built with the SDK (vitakit's clock plugin), into Media/Plugins."""
    PIPELINE.native_plugins(output)


def deploy_vita(vpk: Path):
    """Upload the VPK to ux0:data/ over VitaShell FTP, to be installed in VitaShell. (Updates of
    an installed app go through vita.py sync or install instead.)"""
    import ftplib

    host = vita_host()
    with ftplib.FTP() as ftp:
        ftp.connect(host, 1337, timeout=30)
        ftp.login()
        ftp.cwd('ux0:/data/')
        with vpk.open('rb') as handle:
            ftp.storbinary(f'STOR {vpk.name}', handle, blocksize=1 << 16)
    log(f'Uploaded to ux0:data/{vpk.name}; install it with VitaShell, then: launch {VITA_TITLE_ID}')


def work_files(version):
    """What all leaves besides the PS Vita VPK: the export, the project, the rules' and the builder's
    work folders, and the unpacked build. A project the editor imported (pipeline.py build --unity, up
    to 100 minutes) is kept. Shared tools in %LOCALAPPDATA%\\vita-port-kit stay."""
    project = WORK / f'drifter-{version}-vita'
    return [
        WORK / f'rip-{version}',
        *([] if (project / 'Library').exists() else [project]),
        WORK / f'assemblies-{version}',
        WORK / 'bin',
        WORK / 'kit-assets',
        WORK / 'shaders',
        WORK / 'upstream',
        WORK / 'livearea',
        WORK / 'builder',
        WORK / 'native',
        build_dir(version, 'il2cpp', 'vita'),
    ]


def clean(version):
    """Delete this port's PS Vita work files and unpacked build, leaving the VPK and the shared tools."""
    log('Deleting the work files and the unpacked PS Vita build')
    targets = work_files(version)
    finish_deleting(*{path.parent for path in targets})
    deleted, left = 0, []
    for path in progress.track(targets, 'Deleting'):
        size, kept = delete(path)
        deleted, left = deleted + size, left + kept
    log(f'Deleted the work files and the unpacked build ({deleted / 2**30:.1f} GB)')
    if left:
        shown = ', '.join(str(p) for p in left[:3]) + (f' and {len(left) - 3} more' if len(left) > 3 else '')
        log(
            f'{len(left)} are open in another program and stay: {shown}. To delete them later, close it and run: '
            'uv run tools/downgrade/pipeline.py clean'
        )


# ---------------------------------------------------------------- preflight checks


def preflight(stage, platform, backend, game: Path, version=TARGET, unity=False):
    """Stop before a stage whose requirements are missing, using vitakit.downgrade.doctor's checks."""
    for name in ('SCE_PSP2_SDK_DIR', 'SCE_ROOT_DIR'):
        value, stale = env(name)
        if value and stale:
            os.environ[name] = value
    target = 'vita' if platform == 'vita' else ('il2cpp' if backend == 'il2cpp' else 'windows')
    project = WORK / (f'drifter-{version}' + ('-vita' if platform == 'vita' else ''))
    stages = {'all': ('rip', 'project', 'build')}.get(stage, (stage,))
    editor_free = platform == 'vita' and version == TARGET and not unity
    checks = []
    if 'rip' in stages:
        checks += [doctor.check_game(game), doctor.check_assetripper()]
    if 'project' in stages:
        if 'rip' not in stages:
            checks.append(doctor.check_game(game))
            exported = WORK / f'rip-{version}' / 'ExportedProject' / 'ProjectSettings' / 'ProjectVersion.txt'
            checks.append(
                doctor.Check(
                    'AssetRipper export',
                    exported.exists(),
                    str(exported.parents[1]),
                    'uv run tools/downgrade/pipeline.py rip',
                )
            )
        checks += [doctor.check_csc(), doctor.check_dotnet()]
        checks.append(
            doctor.check_editor_data(version, vita=platform == 'vita')
            if editor_free
            else doctor.check_editor('editor', version)
        )
    if 'build' in stages:
        if 'project' not in stages:
            checks.append(
                doctor.Check(
                    'Assembled project',
                    project.exists(),
                    str(project),
                    'uv run tools/downgrade/pipeline.py project' + (' --platform vita' if platform == 'vita' else ''),
                )
            )
        if editor_free:
            checks += [
                doctor.check_editor_data(version, vita=True),
                doctor.check_vc_runtime(),
                *doctor.check_vita_sdk(unity=False),
            ]
        else:
            checks.append(doctor.check_editor('editor', version))
            if target == 'il2cpp':
                checks += [doctor.check_editor('il2cpp', version), doctor.check_visual_cpp()]
            elif target == 'vita':
                checks += [doctor.check_editor('vita', version), *doctor.check_vita_sdk(unity=True)]
    if stage in ('rip', 'project', 'build', 'all'):
        if platform == 'vita' or target == 'il2cpp':
            checks += [doctor.check_folder([target]), doctor.check_il2cpp_paths(version, vita=platform == 'vita')]
        checks.append(doctor.check_space((target,)))
    if stage == 'deploy':
        host = doctor.check_vita_host()
        host.required = True
        checks.append(host)
    unique = {}
    for check in checks:
        unique.setdefault(check.name, check)
    lines, failed = doctor.summarize(list(unique.values()))
    if failed:
        progress.errors.print(f'pipeline.py {stage}: {failed} requirement(s) missing:')
        for line in lines:
            progress.errors.print(line)
        progress.errors.print(
            Text(
                f'Full checklist: {doctor.setup_command()} doctor --target {target}. '
                'Skip these checks with --skip-checks.'
            )
        )
        sys.exit(1)


# ---------------------------------------------------------------- main


def build_dir(version: str, backend: str, platform: str = 'windows', diag: bool = False, unity: bool = False):
    """unity: a PS Vita player the editor built (--unity), kept apart from the one built without it."""
    suffix = '-diag' if diag else ''
    if platform == 'vita':
        return ROOT / 'builds' / (f'drifter-{version}-vita' + ('-unity' if unity else '') + suffix)
    return ROOT / 'builds' / (f'drifter-{version}' + ('-il2cpp' if backend == 'il2cpp' else '') + suffix)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        'stage',
        choices=['rip', 'project', 'build', 'all', 'package', 'deploy', 'clean'],
        help='package: make the Vita VPK; deploy: also upload it to the Vita (both imply --platform vita); '
        "clean: delete this port's Vita work files and unpacked build, leaving the VPK",
    )
    parser.add_argument('--game', type=Path, default=DEFAULT_GAME)
    parser.add_argument('--version', default=TARGET, help='Unity 2018.2 patch release to target')
    parser.add_argument(
        '--backend',
        choices=['mono', 'il2cpp'],
        default='mono',
        help='scripting backend of the Windows player (the Vita target is IL2CPP only)',
    )
    parser.add_argument(
        '--platform',
        choices=['windows', 'vita'],
        default='windows',
        help='vita needs the Unity PS Vita build module and Sony SDK installed',
    )
    parser.add_argument(
        '--diag',
        action='store_true',
        help='build the parity probe into the player (for diag.py/sweep.py --build on IL2CPP); '
        'outputs to a separate -diag folder. Rerun project without it to remove the probe',
    )
    parser.add_argument(
        '--development',
        action='store_true',
        help="build: Unity's development player, which fills the engine's profiler markers "
        '(the probe logs them in its heartbeat); slower than a release player',
    )
    parser.add_argument(
        '--import-jobs',
        type=int,
        metavar='N',
        help='build: editors that import audio at once through the cache server before the build '
        '(default: three per four hardware threads; 1 imports in the build editor alone)',
    )
    parser.add_argument(
        '--unity',
        action='store_true',
        help='build, package, deploy: the PS Vita player built by the Unity editor, into a separate -unity folder. '
        f'Without it the Vita player for {TARGET} is built without running Unity (vitakit.builder: no license, '
        "no import; it reads Unity's extracted files and the SDK's tools). Windows players always use the editor",
    )
    parser.add_argument(
        '--skip-checks', action='store_true', help="don't check the stage's requirements first (preflight)"
    )
    args = parser.parse_args()
    if not args.version.startswith('2018.2.'):
        parser.error('the compatibility rules are written for Unity 2018.2')
    if args.stage == 'clean':
        clean(args.version)
        return
    rip_dir = WORK / f'rip-{args.version}'
    if args.platform == 'vita' or args.stage in ('package', 'deploy'):
        args.platform, args.backend = 'vita', 'il2cpp'
    # The editor-free build makes the PS Vita player of the target version; anything else needs the editor.
    unity = args.unity or args.platform != 'vita' or args.version != TARGET
    if not unity and (args.development or args.import_jobs):
        parser.error('--development and --import-jobs are for the editor build: add --unity')
    if not args.skip_checks:
        preflight(args.stage, args.platform, args.backend, args.game, args.version, unity)
    project = WORK / (f'drifter-{args.version}' + ('-vita' if args.platform == 'vita' else ''))
    output = build_dir(args.version, args.backend, args.platform, args.diag, unity)
    if args.platform == 'windows':
        output = output / 'TheDrifter.exe'
    # `all` reuses an export of the same game files with the same AssetRipper and settings
    # (the Windows and Vita projects come from the same one); the rip stage always exports.
    if args.stage == 'rip' or (args.stage == 'all' and not rip_is_current(args.game, rip_dir, args.version)):
        rip(args.game, rip_dir, args.version)
    elif args.stage == 'all':
        log(f'Reusing the export in {rip_dir}: same game files, AssetRipper and settings')
    # The project folder is the same with or without the probe, the build folder is not:
    # remember which the project has, so a build never lands in the other folder.
    marker = project / 'ProjectSettings' / 'downgrade-diag.txt'
    if args.stage in ('project', 'all'):
        assemble(rip_dir, project, args.version, args.game, args.platform, args.diag)
        marker.write_text(str(args.diag), encoding='utf-8')
    if args.stage in ('build', 'all') and marker.exists() and marker.read_text(encoding='utf-8') != str(args.diag):
        sys.exit(
            f'{project} was assembled with diag={marker.read_text(encoding="utf-8")}; run the project stage '
            f'again or build with the same --diag'
        )
    if args.stage in ('build', 'all') and not unity:
        from vitakit.builder import make

        make.make(output)
    elif args.stage in ('build', 'all'):
        build(
            project,
            args.version,
            output,
            args.game,
            args.backend,
            args.platform,
            args.diag,
            args.development,
            args.import_jobs,
        )
    if args.stage in ('build', 'all') and args.platform == 'vita':
        native_plugins(output)
    if args.stage in ('package', 'deploy') or (args.stage == 'all' and args.platform == 'vita'):
        vpk = package_vita(build_dir(args.version, 'il2cpp', 'vita', args.diag, unity))
        if args.stage == 'deploy':
            deploy_vita(vpk)


if __name__ == '__main__':
    main()
