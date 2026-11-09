"""Core-owned development plan clock; effective G and render receipts remain separate."""
from dataclasses import asdict, replace

from .bounded_control import (ControlContext, ControlObservation, DevelopmentControlParameters,
                              _validate_configuration, decide_breath_control)
from .errors import SessionCoreError


def validate_development_control_config(raw, breath_config, runtime_mode, arm):
    for module, ideal in breath_config.modules.items():
        params = DevelopmentControlParameters(**raw['modules'][module])
        if set(params.absolute_step_limits_seconds) != {s.step_id for s in ideal.steps}:
            raise SessionCoreError('BOUNDED_CONFIG_INVALID', module)
        _validate_configuration(ControlContext(runtime_mode, arm, ideal, 0, 'IDEAL_TRACKING',
            0, True, 0, 'advance', 0, 0, 0), params)


class DevelopmentBreathScheduler:
    def __init__(self, *, session_id, module_position, ideal, runtime_mode, arm, config, now_ns):
        self.module_id = ideal.module_id
        self.module_position = module_position
        self._prefix = f'{session_id}:breath:{module_position}'
        self._ideal = ideal
        self._runtime_mode = runtime_mode
        self._arm = arm
        self._config = config
        self._parameters = DevelopmentControlParameters(**config['modules'][ideal.module_id])
        self._mode = 'IDEAL_TRACKING' if arm == 'fixed_open_loop' else 'NEUTRAL'
        self._scale = 0
        self._cycle_index = -1
        self._cycle_id = None
        self._cycle_end_ns = None
        self._resume_until_ns = None
        self._buffer_start_ns = None
        self._buffer_deadline_ns = None
        self._buffer_completed_ns = 0
        self._evidence_floor_ns = now_ns
        self._last_adaptation_completed_ns = -1
        self._last_signature = None

    def tick(self, now_ns, remaining_ns, observation, *, operator_action='advance'):
        # No observation is a known unavailable input, never a fabricated X/G cycle.
        obs = observation or ControlObservation(now_ns, False, False, False, ())
        if self._arm != 'fixed_open_loop':
            obs = replace(obs, cycles=tuple(c for c in obs.cycles
                if c.completed_ns >= self._evidence_floor_ns))
            if obs.observed_ns < self._evidence_floor_ns:
                obs = replace(obs, quality_usable=False, recovery_window_ready=False,
                              alignment_ready=False, cycles=())
            if not any(self._last_adaptation_completed_ns < c.completed_ns <= now_ns
                       and c.available_ns <= now_ns for c in obs.cycles):
                obs = replace(obs, cycles=())
        if operator_action == 'resume' and self._mode not in {'STOPPED', 'ENDING'}:
            self._mode = 'RESUME_TRANSITION'
            self._resume_until_ns = now_ns + self._config['resume_transition_ns']
        resume_remaining = max(0, (self._resume_until_ns or now_ns) - now_ns)
        buffer_elapsed = (0 if self._buffer_start_ns is None else
            min(now_ns, self._buffer_deadline_ns) - self._buffer_start_ns)
        boundary = self._cycle_end_ns is None or now_ns >= self._cycle_end_ns
        if self._mode in {'NEUTRAL', 'PHASE_BUFFER', 'RESUME_TRANSITION'} and self._arm != 'fixed_open_loop':
            boundary = obs.alignment_ready
        context = ControlContext(self._runtime_mode, self._arm, self._ideal, now_ns,
            self._mode, self._scale, boundary, max(0, remaining_ns), operator_action,
            resume_remaining, buffer_elapsed, self._buffer_completed_ns + buffer_elapsed)
        decision = decide_breath_control(context, obs, self._parameters)
        if decision.action == 'KEEP_CURRENT_CYCLE':
            return None
        signature = (decision.rule, decision.mode, decision.action, decision.scale, decision.reason)
        if decision.action != 'START_NEW_CYCLE' and signature == self._last_signature:
            return None
        self._last_signature = signature
        interrupted = (self._cycle_id if self._cycle_end_ns is not None
                       and now_ns < self._cycle_end_ns and decision.action != 'START_NEW_CYCLE' else None)
        if decision.mode != 'PHASE_BUFFER' and self._buffer_start_ns is not None:
            self._buffer_completed_ns += buffer_elapsed
            self._buffer_start_ns = self._buffer_deadline_ns = None
        if decision.action == 'WAIT_NATURAL' and self._buffer_start_ns is None:
            self._buffer_start_ns = now_ns
            self._buffer_deadline_ns = now_ns + decision.buffer_remaining_ns
        if interrupted is not None or decision.action == 'WITHDRAW' and decision.mode in {'PAUSED', 'STOPPED'}:
            self._evidence_floor_ns = now_ns
        if decision.used_cycle_ids:
            self._last_adaptation_completed_ns = max(c.completed_ns for c in obs.cycles
                if c.cycle_id in decision.used_cycle_ids)
        self._mode, self._scale = decision.mode, decision.scale
        steps = []
        start = end = None
        if decision.action == 'START_NEW_CYCLE':
            self._cycle_index += 1
            self._cycle_id = f'{self._prefix}:{self._cycle_index:06d}'
            start = end = now_ns
            for step in decision.steps:
                duration = round(step.duration_seconds * 1_000_000_000)
                steps.append(dict(step_id=step.step_id, phase=step.phase, duration_ns=duration,
                                  planned_start_ns=end, planned_end_ns=end + duration))
                end += duration
            self._cycle_end_ns = end
        else:
            self._cycle_id = self._cycle_end_ns = None
        payload = asdict(decision)
        payload.update(candidate_id=self._config['candidate_id'], module_id=self.module_id,
            module_position=self.module_position, used_cycle_ids=list(decision.used_cycle_ids),
            cycle_instance_id=self._cycle_id,
            cycle_index=self._cycle_index if self._cycle_id is not None else None,
            planned_start_ns=start, planned_end_ns=end, steps=steps,
            interrupted_cycle_instance_id=interrupted, remaining_exposure_ns=max(0, remaining_ns),
            buffer_elapsed_ns=buffer_elapsed,
            buffer_total_used_ns=self._buffer_completed_ns +
                (buffer_elapsed if self._buffer_start_ns is not None else 0),
            resume_transition_remaining_ns=resume_remaining)
        return payload
