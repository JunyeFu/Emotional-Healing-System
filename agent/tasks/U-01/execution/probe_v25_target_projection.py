"""Native projection/clock checks and actual offscreen particles; fixture time, no LIVE claim."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import time

from probe_v23_consumers import ROOT, SOURCE, UNITY
from probe_v25_breath_receipts import build_fixture

HARNESS = r'''
using System;
using System.IO;
using System.Collections.Generic;
using System.Reflection;
using UnityEditor;
using UnityEngine;
using SRP.U01;
public static class SRPTargetProjectionProbe
{
    [Serializable] private sealed class Input { public string[] controls; public string[] pause; public string[] b_controls; }
    [Serializable] private sealed class Report
    {
        public string scope="UNITY_2022_ACTUAL_OFFSCREEN_TARGET_PARTICLES_SYNTHETIC_PLAN_TIME_NO_TCP_OR_SCREEN_ACCEPTANCE";
        public string engine_version; public int checks; public long clock_ns; public long qpc_frequency;
        public long stopwatch_ns; public long stopwatch_frequency;
        public List<string> captures=new List<string>(); public List<string> errors=new List<string>();
    }
    private static string Arg(string key) { var a=Environment.GetCommandLineArgs(); return a[Array.IndexOf(a,key)+1]; }
    private static void Check(bool ok,string message,Report report) { report.checks++; if(!ok) throw new Exception(message); }
    public static void Run()
    {
        var report=new Report { engine_version=Application.unityVersion };
        try
        {
            var mirror=new SessionMirror("2.5");
            var input=JsonUtility.FromJson<Input>(File.ReadAllText(Arg("-srpTargetCases")));
            foreach(var raw in input.controls)
            {
                Check(ProtocolCodec.TryParseControl(raw,"2.5",out var c,out var error),"PARSE:"+error,report);
                Check(mirror.ApplyControl(c,raw).Accepted,"MIRROR",report);
                if(c.event_type=="training") mirror.ConfirmTrainingRendered(c.event_id);
            }
            var asm=typeof(SessionMirror).Assembly;
            var projection=asm.GetType("SRP.U01.BoundedTargetProjection",true);
            var sample=projection.GetMethod("Sample");
            var plan=mirror.BoundedControl.payload;
            object At(long time) => sample.Invoke(null,new object[]{mirror,time});
            object Get(object frame,string name) => frame.GetType().GetField(name).GetValue(frame);
            bool Visible(object frame) => (bool)Get(frame,"Visible");
            var start=plan.planned_start_ns;
            Check(!Visible(At(start-1)),"EARLY_VISIBLE",report);
            var first=At(start);
            Check(Visible(first) && (string)Get(first,"StepId")=="inhale_1","FIRST_STEP",report);
            Check(Math.Abs((double)Get(first,"Progress"))<1e-9,"FIRST_PROGRESS",report);
            var mid=At(start+plan.steps[0].duration_ns/2);
            Check(Math.Abs((double)Get(mid,"Progress")-.5)<1e-9,"MID_PROGRESS",report);
            var boundary=At(plan.steps[1].planned_start_ns);
            Check((string)Get(boundary,"StepId")=="hold_1","BOUNDARY_STEP",report);
            Check(Math.Abs((double)Get(boundary,"Radius")-1)<1e-9,"HOLD_RADIUS",report);
            Check(!Visible(At(plan.planned_end_ns)),"EXPIRED_VISIBLE",report);
            mirror.ApplyTelemetry(new TelemetryFrameDto { session_id=mirror.SessionId, frame_seq=0,
                module_id=mirror.ModuleId, module_position=mirror.ModulePosition, segment=mirror.Segment,
                actual_phase="exhale", actual_progress=.9f, actual_confidence=.1f, recovery_value=.9f });
            Check((double)Get(At(start),"Radius")== (double)Get(first,"Radius"),"A_X_LEAK",report);
            var clock=asm.GetType("SRP.U01.WindowsQpcClock",true);
            report.clock_ns=(long)clock.GetMethod("NowNs").Invoke(null,null);
            report.qpc_frequency=(long)clock.GetProperty("Frequency").GetValue(null);
            report.stopwatch_frequency=System.Diagnostics.Stopwatch.Frequency;
            report.stopwatch_ns=(long)(System.Diagnostics.Stopwatch.GetTimestamp() * (1e9 / report.stopwatch_frequency));
            Check(report.clock_ns>0 && report.qpc_frequency>0,"QPC_UNAVAILABLE",report);
            var camera=new GameObject("Target-only offscreen camera").AddComponent<Camera>();
            camera.orthographic=true; camera.orthographicSize=2.5f;
            camera.transform.position=new Vector3(0,0,-10); camera.clearFlags=CameraClearFlags.SolidColor;
            camera.backgroundColor=Color.black; camera.cullingMask=1<<29;
            var texture=new RenderTexture(640,480,24); camera.targetTexture=texture;
            var root=new GameObject("Actual candidate target particles"); root.layer=29;
            var renderer=root.AddComponent(asm.GetType("SRP.U01.BoundedTargetParticles",true));
            var render=renderer.GetType().GetMethod("RenderAt");
            var times=new[]{start,start+plan.steps[0].duration_ns/2,plan.steps[1].planned_start_ns,plan.planned_end_ns};
            for(int index=0;index<times.Length;index++)
            {
                render.Invoke(renderer,new object[]{mirror,times[index]}); camera.Render();
                RenderTexture.active=texture; var image=new Texture2D(640,480,TextureFormat.RGB24,false);
                image.ReadPixels(new Rect(0,0,640,480),0,0); image.Apply();
                int bright=0; foreach(var pixel in image.GetPixels32()) if(pixel.g>80 && pixel.b>80) bright++;
                var path=Path.Combine(Arg("-srpTargetOutput"),"target-"+index+".png");
                File.WriteAllBytes(path,image.EncodeToPNG()); report.captures.Add(path);
                Check(index==3?bright==0:bright>50,"PARTICLE_PIXELS:"+index+":"+bright,report);
                UnityEngine.Object.DestroyImmediate(image);
            }
            var b=new SessionMirror("2.5");
            foreach(var raw in input.b_controls)
            {
                ProtocolCodec.TryParseControl(raw,"2.5",out var c,out _);
                Check(b.ApplyControl(c,raw).Accepted,"B_MIRROR",report);
                if(c.event_type=="training") b.ConfirmTrainingRendered(c.event_id);
            }
            Check(!Visible(sample.Invoke(null,new object[]{b,b.BoundedControl.payload.planned_start_ns})),"B_ABSTRACT_RING_VISIBLE",report);
            render.Invoke(renderer,new object[]{b,b.BoundedControl.payload.planned_start_ns}); camera.Render();
            RenderTexture.active=texture; var bImage=new Texture2D(640,480,TextureFormat.RGB24,false);
            bImage.ReadPixels(new Rect(0,0,640,480),0,0); bImage.Apply();
            int bBright=0; foreach(var p in bImage.GetPixels32()) if(p.g>80 && p.b>80) bBright++;
            Check(bBright==0,"B_ABSTRACT_RING_PIXELS",report);
            var bPath=Path.Combine(Arg("-srpTargetOutput"),"target-b-excluded.png");
            File.WriteAllBytes(bPath,bImage.EncodeToPNG()); report.captures.Add(bPath);
            UnityEngine.Object.DestroyImmediate(bImage);
            foreach(var raw in input.pause)
            {
                ProtocolCodec.TryParseControl(raw,"2.5",out var c,out _);
                Check(mirror.ApplyControl(c,raw).Accepted,"PAUSE_MIRROR",report);
            }
            Check(!Visible(At(start+1000000000L)),"PAUSED_VISIBLE",report);
            UnityEngine.Object.DestroyImmediate(root); UnityEngine.Object.DestroyImmediate(camera.gameObject);
            RenderTexture.active=null; UnityEngine.Object.DestroyImmediate(texture);
        }
        catch(Exception e) { report.errors.Add(e.ToString()); }
        File.WriteAllText(Arg("-srpTargetReport"),JsonUtility.ToJson(report,true));
        EditorApplication.Exit(report.errors.Count==0?0:1);
    }
}
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output-root', type=Path, required=True)
    parser.add_argument('--run-name', required=True)
    args = parser.parse_args()
    output = args.output_root.resolve()
    if not output.is_relative_to(ROOT / 'agent/local') or not args.run_name.replace('-', '').isalnum():
        raise ValueError('Use project-local output and a simple name')
    output.mkdir(parents=True, exist_ok=True)
    cases = output / 'cases.json'
    if not cases.exists():
        cases.write_text(json.dumps(build_fixture(output, 'fixed_open_loop'), indent=2)+'\n', encoding='utf-8')
    extended = output / 'projection-cases-v2.json'
    if not extended.exists():
        b_root = output / 'b-inputs'
        b_root.mkdir()
        content = json.loads(cases.read_text(encoding='utf-8'))
        content['b_controls'] = build_fixture(b_root, 'native_bounded_adaptive')['controls']
        extended.write_text(json.dumps(content, indent=2)+'\n', encoding='utf-8')
    cases = extended
    report, log = output / (args.run_name+'.json'), output / (args.run_name+'.log')
    if report.exists() or log.exists():
        raise FileExistsError('Preserve earlier runs')
    project = ROOT / 'agent/local/artifacts/advisor-consumers-20261106/unity-2022-consumer-probe'
    captures = output / (args.run_name+'-captures')
    captures.mkdir()
    manifest_path = project / 'Packages/manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    manifest['dependencies']['com.unity.modules.particlesystem'] = '1.0.0'
    manifest_path.write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    for source in SOURCE.glob('*.cs'):
        shutil.copyfile(source, project / 'Assets/Runtime' / source.name)
    (project / 'Assets/Editor/SRPTargetProjectionProbe.cs').write_text(HARNESS, encoding='utf-8')
    before = time.monotonic_ns()
    result = subprocess.run([str(UNITY), '-batchmode', '-force-d3d11', '-projectPath', str(project),
        '-executeMethod', 'SRPTargetProjectionProbe.Run', '-srpTargetCases', str(cases),
        '-srpTargetReport', str(report), '-srpTargetOutput', str(captures), '-logFile', str(log)],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    after = time.monotonic_ns()
    if report.exists():
        content = json.loads(report.read_text(encoding='utf-8'))
        clock = content.get('clock_ns', 0)
        content['python_process_bracket_ns'] = [before, after]
        content['native_clock_inside_python_bracket'] = before <= clock <= after
        content['stopwatch_inside_python_bracket'] = before <= content.get('stopwatch_ns', 0) <= after
        report.write_text(json.dumps(content, indent=2)+'\n', encoding='utf-8')
        print(json.dumps(content, ensure_ascii=False))
        if result.returncode == 0 and not content['native_clock_inside_python_bracket']:
            raise ValueError('Native QPC not in Python monotonic process bracket')
    else:
        print('NO_NATIVE_REPORT', log)
    raise SystemExit(result.returncode)


if __name__ == '__main__':
    main()
