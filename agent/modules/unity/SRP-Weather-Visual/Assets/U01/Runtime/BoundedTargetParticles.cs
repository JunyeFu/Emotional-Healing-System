using System;
using UnityEngine;

namespace SRP.U01
{
    // Development target layer. No X, quality score, weather, audio or rewards are read here.
    public sealed class BoundedTargetParticles : MonoBehaviour
    {
        private ParticleSystem particles;
        private Material material;
        private readonly ParticleSystem.Particle[] ring = new ParticleSystem.Particle[192];
        private U01RuntimeBridge bridge;
        private Camera targetCamera;
        private BoundedTargetFrame drawn;
        private int drawnFrame = -1;
        public BoundedTargetFrame Current { get; private set; }
        public string LastConfirmedKey { get; private set; }

        public void Bind(U01RuntimeBridge runtimeBridge, Camera camera)
        {
            if (!runtimeBridge.HasVerifiedSameHostClock || camera == null)
                throw new InvalidOperationException("Explicit same-host 2.5 development clock and camera required");
            bridge = runtimeBridge; targetCamera = camera;
        }

        private void OnEnable() { Camera.onPreCull += BeforeCamera; Camera.onPostRender += AfterCamera; }
        private void OnDisable()
        {
            Camera.onPreCull -= BeforeCamera; Camera.onPostRender -= AfterCamera;
            particles?.Clear(); Current = default; drawnFrame = -1;
        }
        private void OnDestroy() { if (material != null) DestroyImmediate(material); }

        public void RenderAt(SessionMirror mirror, long pythonMonotonicNs)
        {
            Current = BoundedTargetProjection.Sample(mirror, pythonMonotonicNs);
            if (!Current.Visible) { particles?.Clear(); return; }
            if (particles == null)
            {
                particles = gameObject.AddComponent<ParticleSystem>();
                particles.Stop(true, ParticleSystemStopBehavior.StopEmittingAndClear);
                var main = particles.main;
                main.playOnAwake = false; main.loop = false; main.maxParticles = ring.Length;
                main.simulationSpace = ParticleSystemSimulationSpace.Local; main.simulationSpeed = 0;
                var emission = particles.emission; emission.enabled = false;
                var shape = particles.shape; shape.enabled = false;
                material = new Material(Shader.Find("Sprites/Default"));
                particles.GetComponent<ParticleSystemRenderer>().sharedMaterial = material;
                particles.Play();
            }
            for (var index = 0; index < ring.Length; index++)
            {
                var angle = index * (2 * Mathf.PI / ring.Length);
                ring[index] = new ParticleSystem.Particle {
                    position = new Vector3(Mathf.Cos(angle), Mathf.Sin(angle), 0) * (float)(Current.Radius * 1.8),
                    startColor = new Color(.3f, .88f, .92f, 1), startSize = .028f,
                    startLifetime = 1000, remainingLifetime = 1000 };
            }
            particles.SetParticles(ring, ring.Length);
        }

        private void BeforeCamera(Camera camera)
        {
            if (bridge == null || camera != targetCamera) return;
            RenderAt(bridge.Mirror, WindowsQpcClock.NowNs());
            drawn = Current; drawnFrame = Time.frameCount;
        }
        private void AfterCamera(Camera camera)
        {
            if (bridge == null || camera != targetCamera || drawnFrame != Time.frameCount) return;
            if ((camera.cullingMask & (1 << gameObject.layer)) == 0) return;
            var current = bridge.Mirror.BoundedControl;
            if (current == null || bridge.Mirror.AssignmentArm != "fixed_open_loop") return;
            string step = drawn.Visible && drawn.EventId == current.event_id ? drawn.StepId : null;
            if (step != null && (!particles.GetComponent<ParticleSystemRenderer>().isVisible ||
                !GeometryUtility.TestPlanesAABB(GeometryUtility.CalculateFrustumPlanes(camera),
                    particles.GetComponent<ParticleSystemRenderer>().bounds))) return;
            if (step == null && current.payload.action == "START_NEW_CYCLE") return;
            var key = current.event_id + ":" + (step ?? "withdrawn");
            if (key != LastConfirmedKey && bridge.ConfirmBreathRendered(current.event_id, step)) LastConfirmedKey = key;
        }
    }
}
