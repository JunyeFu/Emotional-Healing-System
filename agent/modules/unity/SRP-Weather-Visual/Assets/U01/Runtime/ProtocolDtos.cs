using System;

namespace SRP.U01
{
    [Serializable]
    public sealed class ManifestDto
    {
        public string schema_version;
        public string message_type;
        public string session_id;
        public string study_stage;
        public string runtime_mode;
        public string cue_mode;
        public string assignment_arm;
        public string randomization_version;
        public string strategy_version;
        public string source_policy;
        public string breath_protocol_config_version;
        public string breath_protocol_config_hash;
        public string pre_measurement_receipt_id;
        public string[] weather_sequence;
        public BoundedControlConfigDto bounded_control_config;
    }

    [Serializable]
    public sealed class ControlPayloadDto
    {
        public ManifestDto manifest;
        public string module_id;
        public int module_position;
        public string segment;
        public string action;
        public string material_version;
        public string assignment_arm;
        public int block_index;
        public string block_id;
        public string heading;
        public string body;
        public int duration_seconds;
        public bool candidate_only;
        public string presentation_scope;
        public string candidate_id;
        public string evidence_scope;
        public string parameter_set_id;
        public string rule;
        public string mode;
        public double scale;
        public string reason;
        public double requested_scale;
        public string actual_feedback_mode;
        public string[] used_cycle_ids;
        public int cycle_index;
        public string cycle_instance_id;
        public long planned_start_ns;
        public long planned_end_ns;
        public BoundedStepDto[] steps;
        public string interrupted_cycle_instance_id;
        public long remaining_exposure_ns;
        public long buffer_elapsed_ns;
        public long buffer_total_used_ns;
        public long buffer_remaining_ns;
        public long resume_transition_remaining_ns;
    }

    [Serializable] public sealed class BoundedStepDto
    { public string step_id; public string phase; public long duration_ns; public long planned_start_ns; public long planned_end_ns; }
    [Serializable] public sealed class BoundedControlConfigDto
    { public string candidate_id; public bool candidate_only; public long resume_transition_ns; public BoundedModulesDto modules; }
    [Serializable] public sealed class BoundedModulesDto
    {
        public BoundedParametersDto storm, heat, snow, fade;
        public BoundedParametersDto For(string module) => module switch
        { "storm" => storm, "heat" => heat, "snow" => snow, "fade" => fade, _ => null };
    }
    [Serializable] public sealed class BoundedParametersDto
    { public string parameter_set_id; public double slowdown_limit; public StepLimitsDto absolute_step_limits_seconds; }
    [Serializable] public sealed class StepLimitsDto
    {
        public double inhale_1, inhale_2, exhale_1, hold_1, hold_2;
        public double For(string step) => step switch
        { "inhale_1" => inhale_1, "inhale_2" => inhale_2, "exhale_1" => exhale_1,
          "hold_1" => hold_1, "hold_2" => hold_2, _ => 0 };
    }

    [Serializable]
    public sealed class ControlEventDto
    {
        public string schema_version;
        public string message_type;
        public string session_id;
        public string event_id;
        public long control_seq;
        public string event_type;
        public long issued_monotonic_ns;
        public long effective_monotonic_ns;
        public string clock_domain_id;
        public ControlPayloadDto payload;
    }

    [Serializable]
    public sealed class SignalQualityDto
    {
        public float resp;
        public float ecg;
    }

    [Serializable]
    public sealed class TelemetryFrameDto
    {
        public string schema_version;
        public string message_type;
        public string session_id;
        public long frame_seq;
        public string clock_domain_id;
        public long source_monotonic_ns;
        public long received_monotonic_ns;
        public long sent_monotonic_ns;
        public double clock_offset_ns;
        public double clock_drift_ppm;
        public double sync_uncertainty_ns;
        public string module_id;
        public int module_position;
        public string segment;
        public string target_phase;
        public float target_progress;
        public string actual_phase;
        public float actual_progress;
        public float actual_confidence;
        public float recovery_value;
        public bool recovery_locked;
        public SignalQualityDto signal_quality;
        public string fallback_state;
        public string fallback_reason;
        public string resp_device_state;
        public string ecg_device_state;
        public string cue_mode;
        public string runtime_mode;
        public string policy_decision_id;
        public int target_cycle_index;
        public string target_step_id;
        public int actual_cycle_index;
        public string actual_step_id;

        [NonSerialized] public bool target_cycle_index_is_null;
        [NonSerialized] public bool actual_cycle_index_is_null;

        public int? TargetCycleIndex => target_cycle_index_is_null ? null : target_cycle_index;
        public int? ActualCycleIndex => actual_cycle_index_is_null ? null : actual_cycle_index;
    }

    [Serializable]
    public sealed class AckDto
    {
        public string schema_version;
        public string message_type = "ack";
        public string session_id;
        public string event_id;
        public long received_monotonic_ns;
        public long applied_monotonic_ns;
        public int unity_frame;
        public string result;
        public string error_code;
    }

    [Serializable]
    public sealed class RenderReceiptDto
    {
        public string schema_version;
        public string message_type = "render_receipt";
        public string receipt_id;
        public string session_id;
        public string event_id;
        public long frame_seq;
        public int unity_frame;
        public long rendered_monotonic_ns;
        public string module_id;
        public string segment;
        public string result;
        public string error_code;
    }

    [Serializable]
    public sealed class WelcomeDto
    {
        public string transport_type;
        public string transport_version;
        public string schema_version;
        public string role;
        public string client_instance_id;
        public bool accepted;
        public string error_code;
    }

    [Serializable]
    public sealed class TrainingReceiptDto
    {
        public string schema_version = "2.4";
        public string message_type = "training_receipt";
        public string receipt_id;
        public string session_id;
        public string event_id;
        public string material_version;
        public int block_index;
        public string kind;
        public int unity_frame;
        public long rendered_monotonic_ns;
        public string evidence_mode = "rendered";
    }

    [Serializable] public sealed class BreathReceiptDto
    {
        public string schema_version = "2.5";
        public string message_type = "breath_receipt";
        public string receipt_id, session_id, event_id, cycle_instance_id, step_id, kind;
        public string client_instance_id, clock_domain_id;
        public int unity_frame;
        public long rendered_monotonic_ns;
        public string evidence_mode = "rendered";
        public string presentation_scope = "development_bounded_control";
    }

    public readonly struct ApplyResult
    {
        public ApplyResult(string result, string errorCode = null)
        {
            Result = result;
            ErrorCode = errorCode;
        }

        public string Result { get; }
        public string ErrorCode { get; }
        public bool Accepted => Result == "applied" || Result == "duplicate_ignored";
    }
}
