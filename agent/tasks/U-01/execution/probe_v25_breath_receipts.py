"""Isolated Unity-2022 codec/mirror/callback probe; no rendering or TCP claim."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys

from probe_v23_consumers import ROOT, SOURCE, UNITY

HARNESS = r'''
using System;
using System.IO;
using System.Collections.Generic;
using UnityEditor;
using UnityEngine;
using SRP.U01;
public static class SRPBoundedReceiptProbe
{
    [Serializable] private sealed class Case { public string name; public string raw; public bool accepted; }
    [Serializable] private sealed class Input { public string[] controls; public string[] pause; public Case[] cases; }
    [Serializable] private sealed class Report
    {
        public string scope = "UNITY_2022_NATIVE_CODEC_MIRROR_CALLBACK_ONLY_NO_DRAW_OR_TCP";
        public string editor_version; public int parsed_cases; public int mirrored_controls;
        public int callback_checks; public List<string> receipts = new List<string>();
        public List<string> errors = new List<string>();
    }
    private static string Arg(string key) { var a=Environment.GetCommandLineArgs(); return a[Array.IndexOf(a,key)+1]; }
    public static void Run()
    {
        var report=new Report { editor_version=Application.unityVersion };
        try
        {
            var input=JsonUtility.FromJson<Input>(File.ReadAllText(Arg("-srpBoundedCases")));
            foreach(var c in input.cases)
            {
                var ok=ProtocolCodec.TryParseControl(c.raw,"2.5",out _,out var err);
                report.parsed_cases++;
                if(ok!=c.accepted) report.errors.Add(c.name+":"+ok+":"+err);
            }
            var mirror=new SessionMirror("2.5");
            ControlEventDto last=null; ApplyResult applied=default;
            foreach(var raw in input.controls)
            {
                if(!ProtocolCodec.TryParseControl(raw,"2.5",out var c,out var err)) throw new Exception("PARSE:"+err);
                applied=mirror.ApplyControl(c,raw);
                if(!applied.Accepted) throw new Exception("MIRROR:"+applied.ErrorCode);
                if(c.event_type=="training" && !mirror.ConfirmTrainingRendered(c.event_id)) throw new Exception("TRAINING_CALLBACK");
                last=c; report.mirrored_controls++;
            }
            var type=typeof(SessionMirror).Assembly.GetType("SRP.U01.BreathReceiptGate",true);
            var gate=Activator.CreateInstance(type,new object[]{"SYNTHETIC-UNITY"});
            var register=type.GetMethod("Register"); var confirm=type.GetMethod("TryConfirm");
            register.Invoke(gate,new object[]{last,applied,mirror,10});
            object[] args={last.event_id,"inhale_1",mirror,10,100L,null};
            if((bool)confirm.Invoke(gate,args)) throw new Exception("SAME_FRAME_CONFIRMED");
            report.callback_checks++;
            args[1]="UNKNOWN"; args[3]=11;
            if((bool)confirm.Invoke(gate,args)) throw new Exception("UNKNOWN_STEP_CONFIRMED");
            report.callback_checks++;
            args[1]="inhale_1";
            if(!(bool)confirm.Invoke(gate,args)) throw new Exception("FIRST_FRAME_REJECTED");
            var receipt=args[5];
            receipt.GetType().GetField("evidence_mode").SetValue(receipt,"synthetic");
            var serialize=typeof(ProtocolCodec).GetMethod("ToJson",new[]{receipt.GetType()});
            var first=(string)serialize.Invoke(null,new[]{receipt}); report.receipts.Add(first);
            report.callback_checks++;
            args[3]=12; args[4]=200L;
            if(!(bool)confirm.Invoke(gate,args) || first!=(string)serialize.Invoke(null,new[]{args[5]})) throw new Exception("REISSUED_RECEIPT");
            report.callback_checks++;
            foreach(var raw in input.pause)
            {
                if(!ProtocolCodec.TryParseControl(raw,"2.5",out var c,out var err)) throw new Exception("PAUSE_PARSE:"+err);
                var result=mirror.ApplyControl(c,raw);
                if(!result.Accepted) throw new Exception("PAUSE_APPLY:"+result.ErrorCode);
                register.Invoke(gate,new object[]{c,result,mirror,12});
                if(c.event_type=="breath_control")
                {
                    object[] withdrawal={c.event_id,null,mirror,13,300L,null};
                    if(!(bool)confirm.Invoke(gate,withdrawal)) throw new Exception("WITHDRAWAL_NOT_REPORTED");
                    withdrawal[5].GetType().GetField("evidence_mode").SetValue(withdrawal[5],"synthetic");
                    report.receipts.Add((string)serialize.Invoke(null,new[]{withdrawal[5]}));
                    report.callback_checks++;
                    withdrawal[1]="withdrawn"; withdrawal[3]=14;
                    if((bool)confirm.Invoke(gate,withdrawal)) throw new Exception("UNKNOWN_STEP_ALIASED_WITHDRAWAL_CACHE");
                    report.callback_checks++;
                }
            }
            args[1]="exhale_1"; args[3]=14; args[4]=400L;
            if((bool)confirm.Invoke(gate,args)) throw new Exception("INTERRUPTED_PLAN_CONFIRMED");
            report.callback_checks++;
        }
        catch(Exception e) { report.errors.Add(e.GetType().Name+":"+e.Message); }
        File.WriteAllText(Arg("-srpBoundedReport"),JsonUtility.ToJson(report,true));
        EditorApplication.Exit(report.errors.Count==0?0:1);
    }
}
'''


def build_fixture(output, arm):
    sys.path.insert(0, str(ROOT / 'agent/modules'))
    from tests.session_core.conftest import manifest_factory
    from tests.session_core.test_bounded_session import candidate, development_core, begin_core, breath_events, update, NS
    from srp_session_core import OperatorRequest
    scratch = output / 'fixture-inputs'
    scratch.mkdir()
    manifest, assignment = candidate(manifest_factory.__wrapped__(), arm)
    core, assignment = development_core(scratch, assignment)
    start = begin_core(core, manifest, assignment)
    plan = breath_events(core.advance(start + 25 * NS))[0]
    if arm == 'native_bounded_adaptive':
        plan = breath_events(update(core, start + 25 * NS))[0]
    controls = list(core.control_log)
    pause = core.apply_operator_request(OperatorRequest('SYNTHETIC-PAUSE', 'pause'), start + 26 * NS)
    cases = [{'name': 'valid_cycle', 'raw': json.dumps(plan), 'accepted': True}]
    for field, value in [('candidate_only', False), ('scale', -1), ('module_position', 4),
                         ('steps', [None])]:
        bad = deepcopy(plan)
        bad['payload'][field] = value
        cases.append({'name': 'invalid_' + field, 'raw': json.dumps(bad), 'accepted': False})
    for name, mutate in [('float_step_time', lambda p: p['steps'][0].update(duration_ns=3e9)),
                         ('step_phase', lambda p: p['steps'][0].update(phase='exhale')),
                         ('duplicate_step', lambda p: p['steps'][1].update(step_id='inhale_1'))]:
        bad = deepcopy(plan)
        mutate(bad['payload'])
        cases.append({'name': name, 'raw': json.dumps(bad), 'accepted': False})
    return dict(scope='SYNTHETIC_FIXTURE_ACTUAL_CORE_NOT_DISPLAY_OR_REAL_ALLOCATION',
        controls=[json.dumps(c) for c in controls], pause=[json.dumps(c) for c in pause.control_events], cases=cases)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output-root', type=Path, required=True)
    parser.add_argument('--run-name', required=True)
    parser.add_argument('--arm', choices=('fixed_open_loop', 'native_bounded_adaptive'), default='fixed_open_loop')
    args = parser.parse_args()
    output = args.output_root.resolve()
    project = ROOT / 'agent/local/artifacts/advisor-consumers-20261106/unity-2022-consumer-probe'
    if not output.is_relative_to(ROOT / 'agent/local') or not args.run_name.replace('-', '').isalnum():
        raise ValueError('Use project-local artifacts and a simple run name')
    output.mkdir(parents=True, exist_ok=True)
    fixture = output / 'cases.json'
    if not fixture.exists():
        fixture.write_text(json.dumps(build_fixture(output, args.arm), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    report, log = output / (args.run_name + '.json'), output / (args.run_name + '.log')
    if report.exists() or log.exists():
        raise FileExistsError('Preserve earlier runs')
    for source in SOURCE.glob('*.cs'):
        shutil.copyfile(source, project / 'Assets/Runtime' / source.name)
    (project / 'Assets/Editor/SRPBoundedReceiptProbe.cs').write_text(HARNESS, encoding='utf-8')
    result = subprocess.run([str(UNITY), '-batchmode', '-nographics', '-projectPath', str(project),
        '-executeMethod', 'SRPBoundedReceiptProbe.Run', '-srpBoundedCases', str(fixture),
        '-srpBoundedReport', str(report), '-logFile', str(log)], cwd=ROOT,
        stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    print('Unity exit', result.returncode)
    if report.exists():
        print(report.read_text(encoding='utf-8'))
    if result.returncode == 0:
        verify_receipts(report)
    raise SystemExit(result.returncode)


def verify_receipts(report):
    sys.path.insert(0, str(ROOT / 'agent/modules'))
    from communication.runtime_contract_v25 import validate_and_filter
    content = json.loads(Path(report).read_text(encoding='utf-8'))
    if content['errors']:
        raise ValueError('Native report contains failures')
    for raw in content['receipts']:
        validate_and_filter('breath_receipt', json.loads(raw))
    print('Python validates', len(content['receipts']), 'native callback packets')


if __name__ == '__main__':
    main()
