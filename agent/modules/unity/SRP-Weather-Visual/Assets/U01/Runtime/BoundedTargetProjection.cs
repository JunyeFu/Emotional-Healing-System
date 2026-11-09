namespace SRP.U01
{
    public readonly struct BoundedTargetFrame
    {
        public readonly bool Visible;
        public readonly string EventId, CycleId, StepId, Phase;
        public readonly double Progress, Radius;
        public BoundedTargetFrame(ControlEventDto control, BoundedStepDto step, double progress, double radius)
        {
            Visible = true; EventId = control.event_id; CycleId = control.payload.cycle_instance_id;
            StepId = step.step_id; Phase = step.phase; Progress = progress; Radius = radius;
        }
    }

    public static class BoundedTargetProjection
    {
        // A target only. B's native weather, X and cumulative outputs have separate owners.
        public static BoundedTargetFrame Sample(SessionMirror mirror, long pythonMonotonicNs)
        {
            var control = mirror.BoundedControl;
            if (mirror.SchemaVersion != "2.5" || mirror.AssignmentArm != "fixed_open_loop" ||
                mirror.Status != MirrorStatus.Running || mirror.Segment != "closed_loop" ||
                control == null || control.payload.action != "START_NEW_CYCLE") return default;
            var plan = control.payload;
            if (pythonMonotonicNs < plan.planned_start_ns || pythonMonotonicNs >= plan.planned_end_ns) return default;
            long inhaleTotal = 0, inhaleBefore = 0;
            foreach (var step in plan.steps) if (step.phase == "inhale") inhaleTotal += step.duration_ns;
            double radius = .55;
            foreach (var step in plan.steps)
            {
                if (pythonMonotonicNs >= step.planned_start_ns && pythonMonotonicNs < step.planned_end_ns)
                {
                    var progress = (double)(pythonMonotonicNs - step.planned_start_ns) / step.duration_ns;
                    if (step.phase == "inhale") radius = .55 + .45 * (inhaleBefore + step.duration_ns * progress) / inhaleTotal;
                    else if (step.phase == "exhale") radius = 1 - .45 * progress;
                    return new BoundedTargetFrame(control, step, progress, radius);
                }
                if (step.phase == "inhale") { inhaleBefore += step.duration_ns; radius = .55 + .45 * inhaleBefore / inhaleTotal; }
                else if (step.phase == "exhale") radius = .55;
            }
            return default;
        }
    }
}
