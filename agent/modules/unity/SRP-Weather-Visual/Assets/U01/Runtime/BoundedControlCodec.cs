using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text.RegularExpressions;

namespace SRP.U01
{
    public static partial class ProtocolCodec
    {
        private static readonly string[] BoundedFields =
        {
            "candidate_id", "candidate_only", "evidence_scope", "module_id", "module_position",
            "parameter_set_id", "rule", "mode", "action", "scale", "reason", "requested_scale",
            "actual_feedback_mode", "used_cycle_ids", "cycle_index", "cycle_instance_id",
            "planned_start_ns", "planned_end_ns", "steps", "interrupted_cycle_instance_id",
            "remaining_exposure_ns", "buffer_elapsed_ns", "buffer_total_used_ns", "buffer_remaining_ns",
            "resume_transition_remaining_ns"
        };
        private static readonly string[] BoundedParameterFields =
        {
            "parameter_set_id", "slowdown_limit", "single_change_limit", "return_rate", "rate_window_cycles",
            "stability_window_cycles", "phase_window_cycles", "rate_tolerance", "phase_offset_min_ns",
            "phase_span_limit_ns", "phase_alignment_tolerance_ns", "freshness_limit_ns",
            "buffer_single_limit_ns", "buffer_total_limit_ns", "absolute_step_limits_seconds"
        };
        private static string[] ExpectedSteps(string module) => module switch
        {
            "storm" => new[] { "inhale_1", "hold_1", "exhale_1", "hold_2" },
            "fade" => new[] { "inhale_1", "inhale_2", "exhale_1" },
            _ => new[] { "inhale_1", "exhale_1" }
        };
        private static bool StrictInteger(string json, string key, long maximum = long.MaxValue)
        {
            return TryGetTopLevelRawValue(json, key, out var raw) && Regex.IsMatch(raw, @"^(?:0|[1-9][0-9]*)$") &&
                   long.TryParse(raw, NumberStyles.None, CultureInfo.InvariantCulture, out var value) && value <= maximum;
        }
        private static bool ValidBoundedManifest(string json, ControlEventDto control)
        {
            if (!TryGetTopLevelRawValue(json, "payload", out var body) ||
                !TryGetTopLevelRawValue(body, "manifest", out var manifest) ||
                !TryGetTopLevelRawValue(manifest, "bounded_control_config", out var config) ||
                !HasFields(config, new[] { "candidate_id", "candidate_only", "resume_transition_ns", "modules" }) ||
                !HasOnlyFields(config, new[] { "candidate_id", "candidate_only", "resume_transition_ns", "modules" }) ||
                !HasJsonString(config, "candidate_id") || !HasJsonBoolean(config, "candidate_only") ||
                !StrictInteger(config, "resume_transition_ns") ||
                !TryGetTopLevelRawValue(config, "modules", out var modules) ||
                !HasFields(modules, Modules) || !HasOnlyFields(modules, new[] { "storm", "heat", "snow", "fade" })) return false;
            var dto = control.payload.manifest.bounded_control_config;
            if (dto == null || !dto.candidate_only || string.IsNullOrEmpty(dto.candidate_id) || dto.modules == null) return false;
            foreach (var module in Modules)
            {
                if (!TryGetTopLevelRawValue(modules, module, out var parameters) ||
                    !HasFields(parameters, BoundedParameterFields) || !HasOnlyFields(parameters, BoundedParameterFields) ||
                    !HasJsonString(parameters, "parameter_set_id") || dto.modules.For(module) == null ||
                    string.IsNullOrEmpty(dto.modules.For(module).parameter_set_id)) return false;
                foreach (var key in BoundedParameterFields)
                {
                    if (key == "parameter_set_id" || key == "absolute_step_limits_seconds") continue;
                    if (!HasNumberInRange(parameters, key, 0, double.MaxValue)) return false;
                    if ((key.EndsWith("_ns") || key.EndsWith("_cycles")) && !StrictInteger(parameters, key)) return false;
                    if ((key.EndsWith("_cycles") || key == "freshness_limit_ns") && IsJsonNumberZero(parameters, key)) return false;
                }
                if (!TryGetTopLevelRawValue(parameters, "absolute_step_limits_seconds", out var limits) ||
                    !HasFields(limits, ExpectedSteps(module)) || !HasOnlyFields(limits, ExpectedSteps(module))) return false;
                foreach (var step in ExpectedSteps(module))
                    if (!HasNumberInRange(limits, step, double.Epsilon, double.MaxValue)) return false;
            }
            return true;
        }
        private static bool ValidBoundedPayload(string json, ControlEventDto control)
        {
            if (!TryGetTopLevelRawValue(json, "payload", out var raw) || !HasFields(raw, BoundedFields) ||
                !HasOnlyFields(raw, BoundedFields)) return false;
            var p = control.payload;
            if (!p.candidate_only || !HasJsonBoolean(raw, "candidate_only") ||
                p.evidence_scope != "DEVELOPMENT_PLAN_NOT_APPLIED_OR_RENDERED" || !Modules.Contains(p.module_id) ||
                !StrictInteger(raw, "module_position", 3) || !HasNumberInRange(raw, "scale", 0, double.MaxValue) ||
                !Regex.IsMatch(p.rule ?? "", @"^R(?:0[1-9]|10)$") ||
                !new HashSet<string> { "IDEAL_TRACKING", "SLOWDOWN", "RETURN", "PHASE_BUFFER", "NEUTRAL", "PAUSED",
                    "RESUME_TRANSITION", "ENDING", "STOPPED" }.Contains(p.mode) ||
                !new HashSet<string> { "NOT_PRESENTED", "PERSONAL_RESPONSE", "UNAVAILABLE", "NEUTRAL",
                    "NEUTRAL_RELIABLE_RESPONSE" }.Contains(p.actual_feedback_mode)) return false;
            foreach (var key in new[] { "candidate_id", "module_id", "parameter_set_id", "rule", "mode", "action",
                                       "actual_feedback_mode", "evidence_scope" })
                if (!HasJsonString(raw, key)) return false;
            if (string.IsNullOrEmpty(p.candidate_id) || string.IsNullOrEmpty(p.parameter_set_id)) return false;
            foreach (var key in new[] { "remaining_exposure_ns", "buffer_elapsed_ns", "buffer_total_used_ns",
                                       "buffer_remaining_ns", "resume_transition_remaining_ns" })
                if (!StrictInteger(raw, key)) return false;
            foreach (var key in new[] { "reason", "interrupted_cycle_instance_id" })
                if (!IsTopLevelNull(raw, key) && !HasJsonString(raw, key)) return false;
            if (!IsTopLevelNull(raw, "requested_scale") && !HasNumberInRange(raw, "requested_scale", 0, double.MaxValue)) return false;
            if (p.used_cycle_ids == null || p.steps == null) return false;
            foreach (var id in p.used_cycle_ids) if (string.IsNullOrEmpty(id)) return false;
            if (p.action == "WITHDRAW" || p.action == "WAIT_NATURAL")
                return p.steps.Length == 0 && IsTopLevelNull(raw, "cycle_index") && IsTopLevelNull(raw, "cycle_instance_id") &&
                       IsTopLevelNull(raw, "planned_start_ns") && IsTopLevelNull(raw, "planned_end_ns");
            if (p.action != "START_NEW_CYCLE" || string.IsNullOrEmpty(p.cycle_instance_id) ||
                !HasJsonString(raw, "cycle_instance_id") || !StrictInteger(raw, "cycle_index", int.MaxValue) ||
                !StrictInteger(raw, "planned_start_ns") || !StrictInteger(raw, "planned_end_ns") ||
                p.planned_start_ns != control.effective_monotonic_ns || p.planned_end_ns < p.planned_start_ns ||
                p.planned_end_ns - p.planned_start_ns > p.remaining_exposure_ns ||
                !TryGetTopLevelRawValue(raw, "steps", out var array) || !StepObjects(array, out var objects)) return false;
            var expected = ExpectedSteps(p.module_id);
            if (objects.Count != expected.Length || p.steps.Length != expected.Length) return false;
            var cursor = p.planned_start_ns;
            for (var i = 0; i < p.steps.Length; i++)
            {
                var step = p.steps[i]; var item = objects[i];
                var keys = new[] { "step_id", "phase", "duration_ns", "planned_start_ns", "planned_end_ns" };
                if (step == null || !HasFields(item, keys) || !HasOnlyFields(item, keys) ||
                    !HasJsonString(item, "step_id") || !HasJsonString(item, "phase") ||
                    !StrictInteger(item, "duration_ns") || !StrictInteger(item, "planned_start_ns") ||
                    !StrictInteger(item, "planned_end_ns") || step.duration_ns <= 0 || step.step_id != expected[i] ||
                    step.phase != Steps[p.module_id][expected[i]] || step.planned_start_ns != cursor ||
                    step.planned_end_ns < cursor || step.planned_end_ns - cursor != step.duration_ns) return false;
                cursor = step.planned_end_ns;
            }
            return cursor == p.planned_end_ns;
        }
        private static bool StepObjects(string array, out List<string> values)
        {
            values = new List<string>();
            array = array.Trim();
            if (!array.StartsWith("[") || !array.EndsWith("]")) return false;
            var content = array.Substring(1, array.Length - 2) + ",";
            if (string.IsNullOrWhiteSpace(content.TrimEnd(','))) return true;
            var index = 0;
            while (index < content.Length)
            {
                SkipWhitespace(content, ref index);
                if (index >= content.Length || content[index] != '{') return false;
                var start = index;
                if (!SkipJsonValue(content, ref index)) return false;
                values.Add(content.Substring(start, index - start).Trim());
                if (index >= content.Length || content[index++] != ',') return false;
                SkipWhitespace(content, ref index);
            }
            return true;
        }
        public static string ToJson(BreathReceiptDto r)
        {
            return "{\"schema_version\":\"2.5\",\"message_type\":\"breath_receipt\",\"receipt_id\":" + NullableString(r.receipt_id) +
                ",\"session_id\":" + NullableString(r.session_id) + ",\"event_id\":" + NullableString(r.event_id) +
                ",\"cycle_instance_id\":" + NullableString(r.cycle_instance_id) + ",\"step_id\":" + NullableString(r.step_id) +
                ",\"kind\":" + NullableString(r.kind) + ",\"client_instance_id\":" + NullableString(r.client_instance_id) +
                ",\"clock_domain_id\":" + NullableString(r.clock_domain_id) + ",\"unity_frame\":" + r.unity_frame +
                ",\"rendered_monotonic_ns\":" + r.rendered_monotonic_ns + ",\"evidence_mode\":" + NullableString(r.evidence_mode) +
                ",\"presentation_scope\":" + NullableString(r.presentation_scope) + "}";
        }
    }
}
