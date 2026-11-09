"""Development rule decisions only; no wire publication, G application or rendering."""
from dataclasses import dataclass, field
import math
from statistics import median
from typing import Mapping

from .config import BreathStep, ModuleBreathProtocol
from .errors import SessionCoreError


@dataclass(frozen=True)
class DevelopmentControlParameters:
    parameter_set_id: str
    slowdown_limit: float
    single_change_limit: float
    return_rate: float
    rate_window_cycles: int
    stability_window_cycles: int
    phase_window_cycles: int
    rate_tolerance: float
    phase_offset_min_ns: int
    phase_span_limit_ns: int
    phase_alignment_tolerance_ns: int
    freshness_limit_ns: int
    buffer_single_limit_ns: int
    buffer_total_limit_ns: int
    absolute_step_limits_seconds: Mapping[str, float]


@dataclass(frozen=True)
class CycleEvidence:
    cycle_id: str
    completed_ns: int
    available_ns: int
    actual_durations_ns: Mapping[str, int]
    guidance_durations_ns: Mapping[str, int]
    correspondence_valid: bool
    phase_offset_ns: int | None


@dataclass(frozen=True)
class ControlObservation:
    observed_ns: int
    quality_usable: bool
    recovery_window_ready: bool
    alignment_ready: bool
    cycles: tuple[CycleEvidence, ...]


@dataclass(frozen=True)
class ControlContext:
    runtime_mode: str
    assignment_arm: str
    ideal: ModuleBreathProtocol
    now_ns: int
    current_mode: str
    current_scale: float
    at_cycle_boundary: bool
    remaining_ns: int
    operator_action: str
    resume_transition_remaining_ns: int
    buffer_elapsed_ns: int
    buffer_total_used_ns: int


@dataclass(frozen=True)
class ControlDecision:
    parameter_set_id: str
    rule: str
    mode: str
    action: str
    scale: float
    steps: tuple[BreathStep, ...]
    actual_feedback_mode: str
    used_cycle_ids: tuple[str, ...]
    reason: str | None = None
    buffer_remaining_ns: int = 0
    requested_scale: float | None = None
    candidate_only: bool = field(default=True, init=False)
    evidence_scope: str = field(default='DEVELOPMENT_PLAN_NOT_APPLIED_OR_RENDERED', init=False)


def _validate_configuration(context, parameters):
    if context.runtime_mode not in {'dev_mock', 'dev_replay'}:
        raise SessionCoreError('BOUNDED_FORMAL_FORBIDDEN')
    if context.assignment_arm not in {'fixed_open_loop', 'native_bounded_adaptive'}:
        raise SessionCoreError('BOUNDED_ARM_INVALID')
    counts = (parameters.rate_window_cycles, parameters.stability_window_cycles,
              parameters.phase_window_cycles)
    values = (parameters.slowdown_limit, parameters.single_change_limit,
              parameters.return_rate, parameters.rate_tolerance,
              parameters.freshness_limit_ns,
              parameters.phase_offset_min_ns, parameters.phase_span_limit_ns,
              parameters.phase_alignment_tolerance_ns, parameters.buffer_single_limit_ns,
              parameters.buffer_total_limit_ns)
    if (not parameters.parameter_set_id
            or any(type(n) is not int or n < 1 for n in counts)
            or any(not math.isfinite(x) or x < 0 for x in values)
            or parameters.freshness_limit_ns <= 0
            or parameters.single_change_limit > parameters.slowdown_limit
            or parameters.return_rate > parameters.slowdown_limit
            or parameters.phase_alignment_tolerance_ns >= parameters.phase_offset_min_ns
            or not 0 <= context.current_scale <= parameters.slowdown_limit):
        raise SessionCoreError('BOUNDED_CONFIG_INVALID')
    for step in context.ideal.steps:
        limit = parameters.absolute_step_limits_seconds[step.step_id]
        if not math.isfinite(limit) or limit < step.duration_seconds:
            raise SessionCoreError('BOUNDED_CONFIG_INVALID', step.step_id)


def _scaled_steps(ideal, scale):
    return tuple(BreathStep(step.step_id, step.phase,
                           step.duration_seconds * (1 if step.phase == 'hold' else 1 + scale))
                 for step in ideal.steps)


def _eligible_cycles(context, observation, parameters):
    required = {step.step_id for step in context.ideal.steps}
    seen = set()
    eligible = []
    for cycle in observation.cycles:
        if cycle.cycle_id in seen:
            raise SessionCoreError('BOUNDED_DUPLICATE_CYCLE', cycle.cycle_id)
        seen.add(cycle.cycle_id)
        if (cycle.completed_ns > context.now_ns or cycle.available_ns > context.now_ns
                or context.now_ns - cycle.completed_ns > parameters.freshness_limit_ns):
            continue
        if (not cycle.correspondence_valid
                or set(cycle.actual_durations_ns) != required
                or set(cycle.guidance_durations_ns) != required):
            continue
        durations = (*cycle.actual_durations_ns.values(), *cycle.guidance_durations_ns.values())
        if any(type(n) is not int or n <= 0 for n in durations):
            raise SessionCoreError('BOUNDED_CYCLE_DATA_INVALID', cycle.cycle_id)
        eligible.append(cycle)
    return sorted(eligible, key=lambda c: (c.completed_ns, c.cycle_id))


def decide_breath_control(context: ControlContext, observation: ControlObservation,
                          parameters: DevelopmentControlParameters) -> ControlDecision:
    """Apply current design predicates to a P-01-owned context and prior X evidence."""
    _validate_configuration(context, parameters)
    current_steps = _scaled_steps(context.ideal, context.current_scale)

    def result(rule, mode, action, *, scale=None, steps=None, feedback='PERSONAL_RESPONSE',
               used=(), reason=None, buffer_remaining_ns=0, requested_scale=None):
        return ControlDecision(parameters.parameter_set_id, rule, mode, action,
                               context.current_scale if scale is None else scale,
                               current_steps if steps is None else steps,
                               feedback, tuple(c.cycle_id for c in used), reason,
                               buffer_remaining_ns, requested_scale)

    def start_cycle(rule, mode, scale, *, used=()):
        steps = _scaled_steps(context.ideal, scale)
        if any(s.duration_seconds > parameters.absolute_step_limits_seconds[s.step_id]
               for s in steps):
            return result(rule, 'NEUTRAL', 'WITHDRAW', steps=(), feedback='NEUTRAL',
                          used=used, reason='ABSOLUTE_STEP_LIMIT', requested_scale=scale)
        if sum(round(s.duration_seconds * 1_000_000_000) for s in steps) > context.remaining_ns:
            return result('R02', 'ENDING', 'WITHDRAW', steps=(), feedback='NOT_PRESENTED',
                          reason='NEXT_WHOLE_CYCLE_DOES_NOT_FIT', requested_scale=scale)
        return result(rule, mode, 'START_NEW_CYCLE', scale=scale, steps=steps, used=used,
                      feedback=('NOT_PRESENTED' if context.assignment_arm == 'fixed_open_loop'
                                else 'PERSONAL_RESPONSE'))

    def natural_buffer(*, used=(), continuing=False):
        candidate = start_cycle('R08', 'SLOWDOWN' if context.current_scale else 'IDEAL_TRACKING',
                                context.current_scale)
        if candidate.action != 'START_NEW_CYCLE':
            return candidate
        elapsed = context.buffer_elapsed_ns if continuing else 0
        remaining = min(parameters.buffer_single_limit_ns - elapsed,
                        parameters.buffer_total_limit_ns - context.buffer_total_used_ns)
        if remaining <= 0:
            return result('R08', 'NEUTRAL', 'WITHDRAW', steps=(), feedback='NEUTRAL',
                          used=used, reason='NATURAL_BUFFER_LIMIT')
        if (continuing and observation.alignment_ready and observation.recovery_window_ready
                and context.at_cycle_boundary):
            return candidate
        cycle_ns = sum(round(s.duration_seconds * 1_000_000_000) for s in candidate.steps)
        reserve = context.remaining_ns - cycle_ns
        if reserve <= 0:
            return result('R02', 'ENDING', 'WITHDRAW', steps=(), feedback='NOT_PRESENTED',
                          reason='NO_BUFFER_WITH_WHOLE_CYCLE_RESERVE')
        return result('R08', 'PHASE_BUFFER', 'WAIT_NATURAL', steps=(),
                      feedback='NEUTRAL_RELIABLE_RESPONSE', used=used,
                      buffer_remaining_ns=min(remaining, reserve))

    if context.operator_action in {'stop', 'discomfort'} or context.current_mode == 'STOPPED':
        return result('R01', 'STOPPED', 'WITHDRAW', steps=(), feedback='NOT_PRESENTED')
    minimum_cycle_ns = sum(round(s.duration_seconds * 1_000_000_000)
                           for s in context.ideal.steps)
    if (context.current_mode == 'ENDING' or context.remaining_ns <= 0
            or context.at_cycle_boundary and context.remaining_ns < minimum_cycle_ns):
        return result('R02', 'ENDING', 'WITHDRAW', steps=(), feedback='NOT_PRESENTED',
                      reason='EXPOSURE_BUDGET')
    if (context.operator_action == 'pause'
            or context.current_mode == 'PAUSED' and context.operator_action != 'resume'):
        return result('R03', 'PAUSED', 'WITHDRAW', steps=(), feedback='NOT_PRESENTED')
    resuming = (context.current_mode == 'RESUME_TRANSITION'
                or context.current_mode == 'PAUSED' and context.operator_action == 'resume')
    if resuming and context.resume_transition_remaining_ns > 0:
        return result('R03', 'RESUME_TRANSITION', 'WITHDRAW', steps=(), feedback='NOT_PRESENTED')

    # A's cadence must not depend on X, Q, window availability or phase alignment.
    if context.assignment_arm == 'fixed_open_loop':
        if not context.at_cycle_boundary:
            return result('R06', 'IDEAL_TRACKING', 'KEEP_CURRENT_CYCLE', scale=0,
                          steps=context.ideal.steps, feedback='NOT_PRESENTED')
        return start_cycle('R10', 'IDEAL_TRACKING', 0)

    if (not observation.quality_usable or observation.observed_ns > context.now_ns
            or context.now_ns - observation.observed_ns > parameters.freshness_limit_ns):
        return result('R04', 'NEUTRAL', 'WITHDRAW', steps=(), feedback='UNAVAILABLE',
                      reason='QUALITY_UNUSABLE_OR_NOT_CURRENT')
    if context.current_mode == 'NEUTRAL' or resuming:
        if not observation.recovery_window_ready or not context.at_cycle_boundary:
            return result('R05', 'NEUTRAL', 'WITHDRAW', steps=(), feedback='NEUTRAL',
                          reason='RECOVERY_WINDOW_OR_BOUNDARY_PENDING')
        mode = 'SLOWDOWN' if context.current_scale else 'IDEAL_TRACKING'
        return start_cycle('R05', mode, context.current_scale)
    if context.current_mode == 'PHASE_BUFFER':
        return natural_buffer(continuing=True)
    if not context.at_cycle_boundary:
        return result('R06', context.current_mode, 'KEEP_CURRENT_CYCLE')
    cycles = _eligible_cycles(context, observation, parameters)
    if len(cycles) >= parameters.rate_window_cycles:
        window = cycles[-parameters.rate_window_cycles:]
        adjustable = [s for s in context.ideal.steps if s.phase != 'hold']
        slow = max(median(c.actual_durations_ns[s.step_id] /
                          c.guidance_durations_ns[s.step_id] for c in window)
                   for s in adjustable) > 1 + parameters.rate_tolerance
        if slow:
            if context.current_scale >= parameters.slowdown_limit:
                return result('R07', 'NEUTRAL', 'WITHDRAW', steps=(), feedback='NEUTRAL',
                              used=window, reason='SLOWDOWN_LIMIT_REACHED')
            required = max(0, max(median(c.actual_durations_ns[s.step_id] /
                                        (s.duration_seconds * 1_000_000_000)
                                        for c in window) for s in adjustable) - 1)
            scale = min(parameters.slowdown_limit,
                        context.current_scale + min(parameters.single_change_limit,
                                                    max(0, required - context.current_scale)))
            return start_cycle('R07', 'SLOWDOWN', scale, used=window)

    def durations_compatible(window):
        return all(abs(c.actual_durations_ns[s.step_id] / c.guidance_durations_ns[s.step_id] - 1)
                   <= parameters.rate_tolerance for c in window for s in context.ideal.steps)

    if len(cycles) >= parameters.phase_window_cycles:
        window = cycles[-parameters.phase_window_cycles:]
        offsets = [c.phase_offset_ns for c in window]
        if (all(o is not None and abs(o) >= parameters.phase_offset_min_ns for o in offsets)
                and (all(o > 0 for o in offsets) or all(o < 0 for o in offsets))
                and max(offsets) - min(offsets) <= parameters.phase_span_limit_ns
                and durations_compatible(window)):
            return natural_buffer(used=window)
    if len(cycles) >= parameters.stability_window_cycles:
        window = cycles[-parameters.stability_window_cycles:]
        if (durations_compatible(window)
                and all(c.phase_offset_ns is not None
                        and abs(c.phase_offset_ns) <= parameters.phase_alignment_tolerance_ns
                        for c in window)):
            scale = max(0, context.current_scale - parameters.return_rate)
            return start_cycle('R09', 'RETURN' if scale else 'IDEAL_TRACKING', scale, used=window)
    return start_cycle('R10', context.current_mode, context.current_scale)
