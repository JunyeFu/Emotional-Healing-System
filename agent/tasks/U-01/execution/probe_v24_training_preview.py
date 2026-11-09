"""Build and serve an isolated real Unity text-preview window; no weather/device acceptance."""
import argparse
import asyncio
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from probe_v23_consumers import ROOT, SOURCE, UNITY

BOOT = r'''
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using SRP.U01;
using UnityEngine;

public sealed class SRPTrainingPreviewBoot : MonoBehaviour
{
    [Serializable] private sealed class Config
    { public int control_port; public int width; public int height; public int display_count; public string output; }
    [Serializable] private sealed class Capture
    { public int block; public int frame; public string event_id; public string path; public int width; public int height; }
    [Serializable] private sealed class Report
    {
        public string scope = "REAL_UNITY_2022_PLAYER_TEXT_PREVIEW_NO_WEATHER_OR_DEVICES";
        public string engine_version; public int process_id; public int accepted_controls;
        public string mirror_status; public string bridge_failure;
        public List<Capture> captures = new List<Capture>();
        public List<string> errors = new List<string>();
    }
    private Config config;
    private Report report;
    private U01RuntimeBridge bridge;
    private ConditionTrainingPanel panel;
    private IEnumerator Start()
    {
        Application.runInBackground = true;
        report = new Report { engine_version = Application.unityVersion, process_id = System.Diagnostics.Process.GetCurrentProcess().Id };
        config = JsonUtility.FromJson<Config>(File.ReadAllText(Path.Combine(Path.GetDirectoryName(Application.dataPath), "training-preview.json")));
        Screen.SetResolution(config.width, config.height, false);
        yield return null;
        var layout = new List<DisplayInfo>();
        Screen.GetDisplayLayout(layout);
        if (layout.Count != config.display_count || layout.Count != 1)
        { report.errors.Add("DISPLAY_LAYOUT_CHANGED_RECHECK_TARGET"); Finish(1); yield break; }
        var display = layout[0]; // One live, primary-marked monitor was checked before this launch.
        yield return Screen.MoveMainWindowTo(display, new Vector2Int(
            Math.Max(0, (display.workArea.width - config.width) / 2), Math.Max(0, (display.workArea.height - config.height) / 2)));
        var camera = new GameObject("Preview camera").AddComponent<Camera>();
        camera.clearFlags = CameraClearFlags.SolidColor;
        camera.backgroundColor = Color.black;
        var root = new GameObject("Actual U01 text preview");
        root.SetActive(false);
        bridge = root.AddComponent<U01RuntimeBridge>();
        bridge.ConfigureTextPreviewConnection(config.control_port);
        panel = root.AddComponent<ConditionTrainingPanel>();
        bridge.ControlAccepted += message => report.accepted_controls++;
        root.SetActive(true);
        var timer = System.Diagnostics.Stopwatch.StartNew();
        string lastCapture = null;
        while (timer.Elapsed.TotalSeconds < 240)
        {
            yield return new WaitForEndOfFrame();
            if (panel.Visible && panel.LastRenderedEventId != null && panel.LastRenderedEventId != lastCapture)
            {
                lastCapture = panel.LastRenderedEventId;
                var path = Path.Combine(config.output, "training-" + bridge.Mirror.TrainingBlockIndex + ".png");
                var texture = ScreenCapture.CaptureScreenshotAsTexture();
                File.WriteAllBytes(path, texture.EncodeToPNG());
                Destroy(texture);
                report.captures.Add(new Capture { block = bridge.Mirror.TrainingBlockIndex, frame = Time.frameCount,
                    event_id = lastCapture, path = path, width = Screen.width, height = Screen.height });
            }
            if (bridge.Mirror.Status == MirrorStatus.Completed)
            {
                if (report.captures.Count != 8) report.errors.Add("DISPLAY_CAPTURE_COUNT");
                if (!string.IsNullOrEmpty(bridge.LastFailure)) report.errors.Add(bridge.LastFailure);
                Finish(report.errors.Count == 0 ? 0 : 1);
                yield break;
            }
            if (bridge.Mirror.Status == MirrorStatus.Aborted)
            { report.errors.Add("MIRROR_ABORTED"); Finish(1); yield break; }
        }
        report.errors.Add("PREVIEW_TEST_TIMEOUT"); Finish(1);
    }
    private void OnGUI()
    {
        if (panel != null && !panel.Visible)
            GUI.Label(new Rect(20, 20, Screen.width - 40, 40), "Development protocol preview; no weather experience or devices.");
    }
    private void Finish(int code)
    {
        report.mirror_status = bridge != null ? bridge.Mirror.Status.ToString() : "NOT_STARTED";
        report.bridge_failure = bridge != null ? bridge.LastFailure : null;
        File.WriteAllText(Path.Combine(config.output, "player-result.json"), JsonUtility.ToJson(report, true));
        Application.Quit(code);
    }
}
'''

BUILDER = r'''
using System;
using System.IO;
using UnityEditor;
using UnityEditor.Build.Reporting;
using UnityEditor.SceneManagement;
using UnityEngine;
public static class SRPTrainingPreviewBuild
{
    public static void Run()
    {
        var args = Environment.GetCommandLineArgs();
        var target = args[Array.IndexOf(args, "-srpPreviewExecutable") + 1];
        EditorSceneManager.NewScene(NewSceneSetup.EmptyScene);
        new GameObject("Preview boot").AddComponent<SRPTrainingPreviewBoot>();
        const string scene = "Assets/TrainingPreview.unity";
        EditorSceneManager.SaveScene(UnityEngine.SceneManagement.SceneManager.GetActiveScene(), scene);
        PlayerSettings.productName = "SRP Teaching Preview";
        PlayerSettings.companyName = "SRP Development";
        PlayerSettings.runInBackground = true;
        PlayerSettings.fullScreenMode = FullScreenMode.Windowed;
        PlayerSettings.defaultScreenWidth = 1280;
        PlayerSettings.defaultScreenHeight = 720;
        PlayerSettings.resizableWindow = false;
        var report = BuildPipeline.BuildPlayer(new BuildPlayerOptions {
            scenes = new[] { scene }, locationPathName = target,
            target = BuildTarget.StandaloneWindows64, options = BuildOptions.None });
        File.WriteAllText(Path.Combine(Path.GetDirectoryName(target), "build-result.json"),
            "{\"result\":\"" + report.summary.result + "\",\"bytes\":" + report.summary.totalSize + "}");
        EditorApplication.Exit(report.summary.result == BuildResult.Succeeded ? 0 : 1);
    }
}
'''


def build(output, run_name):
    log = output / ((run_name or 'v24-player-build') + '.log')
    if log.exists():
        raise FileExistsError('Preserve the prior build log; choose a new run name')
    project = output / 'unity-2022-consumer-probe'
    for folder in ('Assets/Runtime', 'Assets/Editor', 'Assets/Preview', 'Packages', 'ProjectSettings'):
        (project / folder).mkdir(parents=True, exist_ok=True)
    for source in SOURCE.glob('*.cs'):
        shutil.copyfile(source, project / 'Assets/Runtime' / source.name)
    packages = ('jsonserialize', 'imgui', 'screencapture', 'imageconversion')
    for package in packages:
        if not (UNITY.parent / f'Data/Resources/PackageManager/BuiltInPackages/com.unity.modules.{package}/package.json').is_file():
            raise FileNotFoundError('Required locally installed module: ' + package)
    (project / 'Packages/manifest.json').write_text(json.dumps({'dependencies': {
        'com.unity.modules.' + package: '1.0.0' for package in packages}}), encoding='utf-8')
    (project / 'Assets/Preview/SRPTrainingPreviewBoot.cs').write_text(BOOT, encoding='utf-8')
    (project / 'Assets/Editor/SRPTrainingPreviewBuild.cs').write_text(BUILDER, encoding='utf-8')
    player = output / 'training-preview-player/SRP-Training-Preview.exe'
    player.parent.mkdir(exist_ok=True)
    result = subprocess.run([str(UNITY), '-batchmode', '-nographics', '-projectPath', str(project),
        '-executeMethod', 'SRPTrainingPreviewBuild.Run', '-srpPreviewExecutable', str(player),
        '-logFile', str(log)], cwd=ROOT,
        stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError('Unity build failed; inspect ' + str(log))
    print('BUILT', player, flush=True)


async def serve(args, output):
    sys.path[:0] = [str(ROOT / 'agent/modules'), str(ROOT / 'agent/modules/randomization'),
                   str(ROOT / 'agent/modules/data-governance')]
    from srp_governance.registry import DedupRegistry, Stage
    from srp_randomization import AllocationRequest, GateEvidence, RandomizationStore, SnapshotGateEvidenceVerifier, generate_williams_list
    from srp_randomization.gate import X01AssignmentGate
    from srp_session_core import OperatorRequest, RuntimeDependencies, SessionCore, load_breath_protocol_config
    from srp_session_core.gates import G02ExposureGate
    from srp_session_core.transport import ControlServer, SessionRuntimeHost
    from srp_session_store import DurableManifestStore, RecordingSessionCore, ReplayReader, SessionReplayer

    data = output / args.run_name
    data.mkdir()  # Preserve previous failures and successful runs.
    registry = DedupRegistry(database_path=data / 'g02.sqlite', key_provider=lambda: b'T' * 32, allowed_actors={'data-admin'})
    reserved = registry.check_and_reserve('+8613912345678', Stage.STAGE_1, 'data-admin')
    allocations = RandomizationStore(data / 'x01.sqlite', evidence_verifier=SnapshotGateEvidenceVerifier())
    plan = generate_williams_list(('unstratified',), 8, b'SYNTHETIC-UNITY-PREVIEW-V24', block_sizes=(8,), randomization_version='2.1')
    allocations.import_list(plan, actor_role='custodian')
    selected = next(row for row in plan.records if row.arm == args.arm)
    for row in plan.records[:selected.allocation_index]:
        reservation = reserved.reservation_id if row == selected else f'RSV-SYNTHETIC-FILLER-{row.allocation_index}'
        request = AllocationRequest(f'SYNTHETIC-{row.allocation_index}', 'stage_1', 'unstratified', reservation, '2.1')
        receipt = allocations.allocate_and_reveal(request, tuple(GateEvidence(gate, reservation, 'SYNTHETIC-' + gate, True)
            for gate in ('eligibility', 'device_readiness', 'dedup_reservation', 'pre_measurement')), actor_role='allocator')
    manifest = json.loads((ROOT / 'agent/modules/srp_session_core/fixtures/golden/four-module-trace-v1.json').read_text())['manifest']
    breath = load_breath_protocol_config()
    manifest.update(schema_version='2.4', session_id='S-SYNTHETIC-UNITY-' + args.run_name.upper(),
        randomization_version='2.1', allocation_index=receipt.allocation_index, randomization_stratum=receipt.stratum,
        randomization_block=receipt.block, randomization_list_hash=receipt.randomization_list_hash,
        assignment_arm=receipt.arm, weather_sequence=list(receipt.weather_sequence),
        cue_mode='abstract_pacer' if receipt.arm == 'fixed_open_loop' else 'scene_native',
        pre_measurement_receipt_id=receipt.pre_measurement_receipt_id,
        breath_protocol_config_version=breath.breath_protocol_config_version, breath_protocol_config_hash=breath.config_hash)
    material = json.loads((ROOT / 'agent/tasks/U12-03/outputs/teaching-v2-candidate.json').read_text(encoding='utf-8'))
    store = DurableManifestStore.development(data / 'recording')
    deps = RuntimeDependencies.development()
    deps.manifest_store, deps.assignment_gate, deps.exposure_gate = store, X01AssignmentGate(allocations), G02ExposureGate(registry, 'data-admin')
    core = RecordingSessionCore(SessionCore(dependencies=deps), store)
    offset = [0]
    now = lambda: time.monotonic_ns() + offset[0]
    server = ControlServer(core, port=0, now_ns=now)
    server.expect_schema_version('2.4')
    port_log = Path('D:/Agent/全局端口注册表.md')
    with port_log.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write(f'\n2026-11-06 SRP {args.run_name}：仅本机文字预览验证，Python控制TCP由OS动态分配空闲端口；Player只连回环TCP，不监听UDP，不占用5010/5006，不接设备或外部服务，结束关闭。\n')
    await server.start()
    with port_log.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write(f'2026-11-06 SRP {args.run_name}：实际任务监听127.0.0.1 TCP {server.bound_port}，仅本次Player文字预览控制。\n')
    config = dict(control_port=server.bound_port, width=args.width, height=args.height, display_count=1, output=str(data))
    (output / 'training-preview-player/training-preview.json').write_text(json.dumps(config), encoding='utf-8')
    (data / 'preview-config.json').write_text(json.dumps(config), encoding='utf-8')
    print('READY_FOR_PLAYER', output / 'training-preview-player/SRP-Training-Preview.exe', 'TCP', server.bound_port, flush=True)
    host = SessionRuntimeHost(core, server)
    started = time.monotonic_ns()
    try:
        await asyncio.wait_for(server._unity_connected.wait(), 90)
        await host.prepare(manifest, receipt.to_assignment_bundle(manifest['session_id'], now()), now())
        await host.begin_condition_training(material, now())
        async def wait_for(predicate):
            while not predicate():
                if core.snapshot().status.value == 'ABORTED':
                    raise RuntimeError('CORE_ABORTED')
                await asyncio.sleep(.005)
        await asyncio.wait_for(wait_for(lambda: core.training_progress()['first_presented_ns'] is not None), 10)
        for index in range(7):
            progress = core.training_progress()
            print('DISPLAYED', index, progress['block_id'], progress['evidence_mode'], flush=True)
            await asyncio.sleep(max(0, (progress['next_deadline_ns'] - now()) / 1_000_000_000))
            await host.advance_condition_training(now())
            await asyncio.wait_for(wait_for(lambda: core.training_progress()['completed' if index == 6 else 'block_presented']), 10)
        await host.apply_operator_request(OperatorRequest('SYNTHETIC-CORE-START', 'start'), now())
        offset[0] += 800_000_000_000  # Only the core clock is accelerated; no weather rendering claim.
        await host.advance(now())
        summary = core.finish('SYNTHETIC_PREVIEW_DONE', now())
        store.archive.seal(summary, now())
        store.archive.close()
        reader = ReplayReader.open(data / 'recording', manifest['session_id'])
        replay = SessionReplayer(reader).replay_core()
        await asyncio.wait_for(wait_for(lambda: (data / 'player-result.json').exists()), 10)
        player = json.loads((data / 'player-result.json').read_text())
        occlusion = data / 'observed-failure.json'
        completed = next(event for event in reversed(core.core.session_event_log)
                         if event.event_type == 'condition_training_completed')
        sizes = sorted({(capture['width'], capture['height']) for capture in player['captures']})
        result = dict(scope='ISOLATED_REAL_TEXT_RENDER_ONLY_SYNTHETIC_INPUT_NO_WEATHER_OR_DEVICES',
            arm=args.arm, wall_seconds=(time.monotonic_ns() - started) / 1e9,
            teaching_clock='REAL_MONOTONIC', core_clock='SYNTHETIC_800_SECOND_JUMP',
            teaching_elapsed_seconds=(completed.observed_monotonic_ns - core.training_progress()['first_presented_ns']) / 1e9,
            rendered_sizes=sizes,
            core_status=core.snapshot().status.value, evidence_mode=core.training_progress()['evidence_mode'],
            replay_valid=replay.valid, captured_blocks=len(player['captures']), player_errors=player['errors'])
        result['desktop_observation'] = 'OBSERVED_OCCLUDED' if occlusion.exists() else 'NOT_ESTABLISHED_BY_FRAME_CAPTURE'
        (data / 'host-result.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
        print('RESULT', json.dumps(result), flush=True)
        if not replay.valid or player['errors'] or len(player['captures']) != 8 or sizes != [(args.width, args.height)]:
            raise RuntimeError('PREVIEW_VERIFICATION_FAILED')
        if occlusion.exists():
            raise RuntimeError('DESKTOP_WINDOW_OCCLUDED_NO_VISUAL_ACCEPTANCE')
    finally:
        await server.close()
        if store.archive is not None:
            store.archive.close()
        with port_log.open('a', encoding='utf-8', newline='\n') as stream:
            stream.write(f'2026-11-06 SRP {args.run_name}：TCP {server.bound_port or config["control_port"]}任务监听已关闭；Player进程由后续实际退出核对，文字预览未启动UDP。\n')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output-root', required=True, type=Path)
    parser.add_argument('--build-only', action='store_true')
    parser.add_argument('--run-name')
    parser.add_argument('--arm', choices=('fixed_open_loop', 'native_bounded_adaptive'))
    parser.add_argument('--width', type=int, default=1280)
    parser.add_argument('--height', type=int, default=720)
    args = parser.parse_args()
    output = args.output_root.resolve()
    if not output.is_relative_to(ROOT / 'agent/local'):
        raise ValueError('Use project-local artifacts')
    if args.build_only:
        if args.run_name and not re.fullmatch('[a-z0-9-]+', args.run_name):
            raise ValueError('Use a simple build run name')
        build(output, args.run_name)
    else:
        if not args.arm or not args.run_name or not re.fullmatch('[a-z0-9-]+', args.run_name):
            raise ValueError('Specify a new run name and condition')
        asyncio.run(serve(args, output))


if __name__ == '__main__':
    main()
