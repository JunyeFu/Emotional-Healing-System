"""Run current U-01 C# sources in an isolated, installed Unity 2022 Editor."""
import argparse
import asyncio
import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / 'agent/modules/unity/SRP-Weather-Visual/Assets/U01/Runtime'
UNITY = Path('D:/UnityEngine/2022.3.62f3/Editor/Unity.exe')
HARNESS = r'''
using System;
using System.Collections.Generic;
using System.IO;
using SRP.U01;
using UnityEditor;
using UnityEngine;

public static class SRPConsumerProbe
{
    [Serializable] private sealed class Case
    { public string name; public string kind; public string schema; public string raw; public bool accepted; }
    [Serializable] private sealed class Cases
    { public string scope; public Case[] cases; public string[] control_trace; public LegacyTrace[] legacy_control_traces; public MirrorCase[] mirror_cases; }
    [Serializable] private sealed class MirrorCase
    { public string name; public string[] controls; public bool accepted; public bool confirm_rendered; }
    [Serializable] private sealed class LegacyTrace
    { public string schema; public string expected_last_module; public string[] controls; }
    [Serializable] private sealed class Report
    {
        public string scope = "ISOLATED_UNITY_2022_EDITOR_CONSUMER_ONLY";
        public string editor_version;
        public int checked_cases;
        public int mirrored_controls;
        public int legacy_mirrored_controls;
        public int mirror_cases;
        public int training_receipt_checks;
        public List<string> errors = new List<string>();
    }
    private static string Argument(string name)
    {
        var args = Environment.GetCommandLineArgs();
        return args[Array.IndexOf(args, name) + 1];
    }
    public static void Run()
    {
        var report = new Report { editor_version = Application.unityVersion };
        try
        {
            var input = JsonUtility.FromJson<Cases>(File.ReadAllText(Argument("-srpConsumerCases")));
            foreach (var item in input.cases)
            {
                string error;
                bool accepted = item.kind == "control"
                    ? ProtocolCodec.TryParseControl(item.raw, item.schema, out _, out error)
                    : ProtocolCodec.TryParseTelemetry(item.raw, item.schema, out _, out error);
                report.checked_cases++;
                if (accepted != item.accepted) report.errors.Add(item.name + ": accepted=" + accepted + ", error=" + error);
            }
            var schema = JsonUtility.FromJson<ControlEventDto>(input.control_trace[0]).schema_version;
            var mirror = new SessionMirror(schema);
            foreach (var raw in input.control_trace)
            {
                if (!ProtocolCodec.TryParseControl(raw, schema, out var control, out var error))
                    throw new Exception("TRACE_PARSE:" + error);
                var result = mirror.ApplyControl(control, raw);
                if (!result.Accepted) throw new Exception("TRACE_APPLY:" + result.ErrorCode);
                if (control.event_type == "training")
                    typeof(SessionMirror).GetMethod("ConfirmTrainingRendered").Invoke(mirror, new object[] { control.event_id });
                report.mirrored_controls++;
            }
            foreach (var variant in input.mirror_cases ?? Array.Empty<MirrorCase>())
            {
                var candidate = new SessionMirror(schema);
                var accepted = true;
                foreach (var raw in variant.controls)
                {
                    if (!ProtocolCodec.TryParseControl(raw, schema, out var control, out _) ||
                        !candidate.ApplyControl(control, raw).Accepted) { accepted = false; break; }
                    if (control.event_type == "training" && variant.confirm_rendered)
                        typeof(SessionMirror).GetMethod("ConfirmTrainingRendered").Invoke(candidate, new object[] { control.event_id });
                }
                report.mirror_cases++;
                if (accepted != variant.accepted) report.errors.Add("MIRROR:" + variant.name);
            }
            if (mirror.Status != MirrorStatus.Completed || mirror.ModulePosition != 3 || mirror.ModuleId != "snow")
                throw new Exception("TRACE_FINAL_STATE");
            if (schema == "2.4")
            {
                var displayMirror = new SessionMirror(schema);
                ProtocolCodec.TryParseControl(input.control_trace[0], schema, out var prepare, out _);
                displayMirror.ApplyControl(prepare, input.control_trace[0]);
                ProtocolCodec.TryParseControl(input.control_trace[1], schema, out var intro, out _);
                var result = displayMirror.ApplyControl(intro, input.control_trace[1]);
                var gate = new TrainingReceiptGate("SYNTHETIC-CALLBACK-TEST");
                gate.Register(intro, result, displayMirror, 10);
                if (gate.TryConfirm(intro.event_id, displayMirror, 10, 1, out _)) throw new Exception("SAME_FRAME_CONFIRMED");
                report.training_receipt_checks++;
                if (!gate.TryConfirm(intro.event_id, displayMirror, 11, 2, out var receipt) ||
                    receipt.kind != "presented" || receipt.block_index != 0) throw new Exception("RECEIPT_IDENTITY");
                report.training_receipt_checks++;
                if (!gate.TryConfirm(intro.event_id, displayMirror, 12, 3, out var repeated) ||
                    ProtocolCodec.ToJson(receipt) != ProtocolCodec.ToJson(repeated)) throw new Exception("RECEIPT_REISSUED");
                report.training_receipt_checks++;
                if (gate.TryConfirm("UNKNOWN", displayMirror, 13, 4, out _)) throw new Exception("UNKNOWN_DISPLAY_CONFIRMED");
                report.training_receipt_checks++;
            }
            foreach (var legacy in input.legacy_control_traces)
            {
                var previous = new SessionMirror(legacy.schema);
                foreach (var raw in legacy.controls)
                {
                    if (!ProtocolCodec.TryParseControl(raw, legacy.schema, out var control, out var error))
                        throw new Exception("LEGACY_PARSE:" + legacy.schema + ":" + error);
                    if (!previous.ApplyControl(control, raw).Accepted) throw new Exception("LEGACY_APPLY:" + legacy.schema);
                    report.legacy_mirrored_controls++;
                }
                if (previous.Status != MirrorStatus.Completed || previous.ModuleId != legacy.expected_last_module)
                    throw new Exception("LEGACY_FINAL_STATE:" + legacy.schema);
            }
        }
        catch (Exception error) { report.errors.Add(error.GetType().Name + ": " + error.Message); }
        File.WriteAllText(Argument("-srpConsumerReport"), JsonUtility.ToJson(report, true));
        EditorApplication.Exit(report.errors.Count == 0 ? 0 : 1);
    }
    public static void RunLive()
    {
        var report = new Report { editor_version = Application.unityVersion,
            scope = "ISOLATED_UNITY_2022_REAL_TCP_SYNTHETIC_CONTROL_NO_RENDERING" };
        try
        {
            var mirror = new SessionMirror("2.3");
            using var client = new ReliableControlClient("2.3", "SYNTHETIC-CONSUMER-PROBE",
                int.Parse(Argument("-srpControlPort")));
            client.Start();
            var timer = System.Diagnostics.Stopwatch.StartNew();
            while (mirror.Status != MirrorStatus.Completed && timer.ElapsedMilliseconds < 30000)
            {
                if (!client.TryDequeue(out var raw)) { System.Threading.Thread.Sleep(5); continue; }
                if (!ProtocolCodec.TryParseControl(raw, "2.3", out var control, out var error))
                    throw new Exception("LIVE_PARSE:" + error);
                var applied = mirror.ApplyControl(control, raw);
                if (!applied.Accepted) throw new Exception("LIVE_APPLY:" + applied.ErrorCode);
                var now = (long)(System.Diagnostics.Stopwatch.GetTimestamp() *
                    (1000000000.0 / System.Diagnostics.Stopwatch.Frequency));
                var ack = DeliveryFactory.CreateAck(control, applied, now, now, Time.frameCount);
                if (!client.Send(ProtocolCodec.ToJson(ack))) throw new Exception("LIVE_ACK_SEND_FAILED");
                report.mirrored_controls++;
            }
            if (mirror.Status != MirrorStatus.Completed || report.mirrored_controls != 19)
                throw new Exception("LIVE_CONTROL_INCOMPLETE");
        }
        catch (Exception error) { report.errors.Add(error.GetType().Name + ": " + error.Message); }
        File.WriteAllText(Argument("-srpConsumerReport"), JsonUtility.ToJson(report, true));
        EditorApplication.Exit(report.errors.Count == 0 ? 0 : 1);
    }
}
'''


async def live_control(command, output, run_name):
    sys.path[:0] = [str(ROOT / 'agent/modules'), str(ROOT / 'agent/modules/randomization'),
                   str(ROOT / 'agent/modules/data-governance')]
    from srp_governance.registry import DedupRegistry, Stage
    from srp_randomization import (RandomizationStore, SnapshotGateEvidenceVerifier,
                                   AllocationRequest, GateEvidence, generate_williams_list)
    from srp_randomization.gate import X01AssignmentGate
    from srp_session_core import SessionCore, RuntimeDependencies, OperatorRequest, load_breath_protocol_config
    from srp_session_core.gates import G02ExposureGate
    from srp_session_core.transport import ControlServer, SessionRuntimeHost
    from srp_session_store import DurableManifestStore, RecordingSessionCore, ReplayReader, SessionReplayer
    data = output / run_name
    registry = DedupRegistry(database_path=data / 'g02.sqlite', key_provider=lambda: b'T' * 32,
                             allowed_actors={'data-admin'})
    reserved = registry.check_and_reserve('+8613912345678', Stage.STAGE_1, 'data-admin')
    allocations = RandomizationStore(data / 'x01.sqlite', evidence_verifier=SnapshotGateEvidenceVerifier())
    plan = generate_williams_list(('unstratified',), 8, b'SYNTHETIC-WILLIAMS-V2-SEED', block_sizes=(8,))
    allocations.import_list(plan, actor_role='custodian')
    request = AllocationRequest('SYNTHETIC-LIVE-REQUEST', 'stage_1', 'unstratified', reserved.reservation_id, '2.0')
    evidence = tuple(GateEvidence(gate, reserved.reservation_id, 'SYNTHETIC-' + gate, True)
                     for gate in ('eligibility', 'device_readiness', 'dedup_reservation'))
    receipt = allocations.allocate_and_reveal(request, evidence, actor_role='allocator')
    manifest = json.loads((ROOT / 'agent/modules/srp_session_core/fixtures/golden/four-module-trace-v1.json').read_text())['manifest']
    config = load_breath_protocol_config()
    manifest.update(schema_version='2.3', session_id='S-SYNTHETIC-UNITY-LIVE-CONTROL', randomization_version='2.0',
                    allocation_index=receipt.allocation_index, randomization_stratum=receipt.stratum,
                    randomization_block=receipt.block, randomization_list_hash=receipt.randomization_list_hash,
                    weather_sequence=list(receipt.weather_sequence), assignment_arm=receipt.arm,
                    cue_mode='abstract_pacer' if receipt.arm == 'fixed_open_loop' else 'scene_native',
                    breath_protocol_config_version=config.breath_protocol_config_version,
                    breath_protocol_config_hash=config.config_hash)
    store = DurableManifestStore.development(data / 'recording')
    deps = RuntimeDependencies.development()
    deps.manifest_store = store
    deps.assignment_gate = X01AssignmentGate(allocations)
    deps.exposure_gate = G02ExposureGate(registry, 'data-admin')
    core = RecordingSessionCore(SessionCore(dependencies=deps), store)
    clock = [0]
    server = ControlServer(core, port=0, now_ns=lambda: clock[0])
    server.expect_schema_version('2.3')
    await server.start()
    host = SessionRuntimeHost(core, server)
    process = await asyncio.create_subprocess_exec(
        *command, '-srpControlPort', str(server.bound_port), cwd=ROOT,
        stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    exited = asyncio.create_task(process.wait())
    connected = asyncio.create_task(server._unity_connected.wait())
    closed = False
    try:
        done, _ = await asyncio.wait((exited, connected), return_when=asyncio.FIRST_COMPLETED)
        if connected not in done:
            raise RuntimeError('UNITY_EXITED_BEFORE_HELLO')
        await host.prepare(manifest, receipt.to_assignment_bundle(manifest['session_id'], 0), 0)
        clock[0] = 1
        training = await host.record_condition_training_exposure('SYNTHETIC-TRAINING-LIVE-CONTROL', 1)
        clock[0] = 2
        await host.apply_operator_request(OperatorRequest('SYNTHETIC-LIVE-START', 'start'), 2)
        clock[0] = 800_000_000_002
        update = await host.advance(clock[0])
        if update.snapshot.status.value != 'COMPLETED':
            raise RuntimeError('CORE_END_ACK_NOT_COMPLETED')
        clock[0] += 1
        summary = core.finish('SYNTHETIC_DONE', clock[0])
        store.archive.seal(summary, clock[0])
        store.archive.close()
        closed = True
        reader = ReplayReader.open(data / 'recording', manifest['session_id'])
        report = {'scope': 'REAL_UNITY_CSHARP_TCP_P01_P02_SYNTHETIC_NO_RENDERING_OR_DEVICE',
                  'arm': receipt.arm, 'core_status': summary.status.value,
                  'training_receipt_recorded': bool(training.gate_receipts),
                  'archive_valid': reader.verify().valid,
                  'replay_valid': SessionReplayer(reader).replay_core().valid,
                  'unity_exit': await exited}
        (output / (run_name + '-host-result.json')).write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report))
        return 0 if report['archive_valid'] and report['replay_valid'] and report['unity_exit'] == 0 else 1
    finally:
        connected.cancel()
        await server.close()
        if process.returncode is None:
            process.terminate()
            await process.wait()
        if store.archive is not None and not closed:
            store.archive.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output-root', required=True, type=Path)
    parser.add_argument('--run-name', required=True)
    parser.add_argument('--live-control', action='store_true')
    parser.add_argument('--schema-version', choices=('2.3', '2.4'), default='2.3')
    args = parser.parse_args()
    if args.live_control and args.schema_version != '2.3':
        raise ValueError('The original headless live-control probe covers only 2.3')
    output = args.output_root.resolve()
    if not output.is_relative_to(ROOT / 'agent/local') or not re.fullmatch('[a-z0-9-]+', args.run_name):
        raise ValueError('Use a project-local output and a simple run name')
    if not UNITY.is_file():
        raise FileNotFoundError(UNITY)
    contract = ROOT / 'agent/modules/communication/contracts'
    fixtures = contract / f'consumer-fixtures/v{args.schema_version}/unity/cases.json'
    expected = runpy.run_path(str(contract / f'generate_v{args.schema_version.replace(".", "")}_consumer_fixtures.py'))['build']()
    if json.loads(fixtures.read_text(encoding='utf-8')) != expected:
        raise ValueError('STALE_CONSUMER_FIXTURES_REGENERATE')
    project = output / 'unity-2022-consumer-probe'
    runtime = project / 'Assets/Runtime'
    editor = project / 'Assets/Editor'
    for path in (runtime, editor, project / 'Packages', project / 'ProjectSettings'):
        path.mkdir(parents=True, exist_ok=True)
    for source in SOURCE.glob('*.cs'):
        shutil.copyfile(source, runtime / source.name)
    (editor / 'SRPConsumerProbe.cs').write_text(HARNESS, encoding='utf-8')
    (project / 'Packages/manifest.json').write_text(json.dumps({'dependencies': {
        'com.unity.modules.jsonserialize': '1.0.0', 'com.unity.modules.imgui': '1.0.0',
        'com.unity.modules.screencapture': '1.0.0', 'com.unity.modules.imageconversion': '1.0.0',
        'com.unity.modules.particlesystem': '1.0.0'}}), encoding='utf-8')
    (project / 'ProjectSettings/ProjectVersion.txt').write_text('m_EditorVersion: 2022.3.62f3\n', encoding='utf-8')
    report = output / (args.run_name + '-result.json')
    log = output / (args.run_name + '-unity.log')
    if report.exists() or log.exists():
        raise FileExistsError('Preserve earlier runs; use a new run name')
    command = [str(UNITY), '-batchmode', '-nographics', '-projectPath', str(project),
               '-executeMethod', 'SRPConsumerProbe.RunLive' if args.live_control else 'SRPConsumerProbe.Run',
               '-srpConsumerCases', str(fixtures), '-srpConsumerReport', str(report), '-logFile', str(log)]
    if args.live_control:
        exit_code = asyncio.run(live_control(command, output, args.run_name))
    else:
        exit_code = subprocess.run(command, cwd=ROOT, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW).returncode
    print('Unity exit', exit_code, 'report', report.relative_to(ROOT))
    if report.exists():
        print(report.read_text(encoding='utf-8'))
    raise SystemExit(exit_code)


if __name__ == '__main__':
    main()
